"""Top-level orchestrator for the robustness battery.

:func:`run_robustness` ties the rest of the package together:

    1. Optionally apply the disparity-filter backbone (``alpha`` in ``(0, 1)``).
    2. Compute the baseline weighted global efficiency.
    3. For each enabled attack strategy: build the removal order, generate
       residual-size curves for WCC / SCC / REACH / STRENGTH, compute R and
       f_c.  ``random`` is averaged over ``n_random_runs`` independent orders.
    4. For each strategy: sample the weighted global efficiency along the
       removal order on a coarse grid (observed backbone only — an all-pairs
       Dijkstra per null draw would be prohibitive).
    5. For each strategy: optionally run ``n_null`` rewired-weight null
       simulations and report z-score + mean/std of R *and* of the S(f)
       curves so the HTML page can shade a null-model band.
    6. For each available partition: compute intra/inter community
       edge-survival curves alongside each attack strategy, plus the
       ban-wave scenarios (whole-block removal vs the equal-q random
       baseline).

The strategy set is fully user-driven via ``RobustnessConfig.strategies``:
any subset of :data:`~network.robustness.attacks.STRATEGY_SPECS` keys is
accepted.  Default is the list in
:data:`~network.robustness.attacks.DEFAULT_STRATEGIES`.

The output is a single JSON-serialisable dict whose shape is documented on
:func:`run_robustness`; the runner is the only module that knows it.

All stochastic operations share a single ``np.random.Generator`` derived from
``config.seed`` so the entire payload is reproducible from one integer.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from network.parameters import FixedParameter
from network.robustness.attacks import (
    ALL_STRATEGIES,
    DEFAULT_STRATEGIES,
    DYNAMIC_STRATEGIES,
    STATIC_STRATEGIES,
    STRATEGY_SPECS,
    parse_strategy,
    removal_order,
    strategy_label,
)
from network.robustness.disparity_filter import disparity_filter, has_uniform_weights
from network.robustness.metrics import (
    CRITICAL_DROP_TO,
    EFFICIENCY_GRID_POINTS,
    attack_curves,
    critical_threshold,
    efficiency_curve,
    r_index,
    reach_draws,
    weighted_global_efficiency,
)
from network.robustness.modular import modular_robustness_curves
from network.robustness.null_model import bh_adjust, empirical_p, null_distribution, z_score
from network.robustness.scenarios import BAN_WAVE_MIN_BLOCK_SIZE, ban_wave_rows

import networkx as nx
import numpy as np

_METRICS: tuple[str, ...] = ("wcc", "scc", "reach", "strength")
_METRIC_KEYS: dict[str, str] = {"wcc": "WCC", "scc": "SCC", "reach": "REACH", "strength": "STRENGTH"}
# Random-strategy efficiency curves are averaged over at most this many of its
# orders — each grid point costs an all-pairs Dijkstra, so the full
# n_random_runs averaging used for the (cheap) residual sizes is off the table.
_EFFICIENCY_ORDERS_CAP = 10
#: Removal orders whose curves make one computation handed to a worker process. It changes no figure: the
#: curves come back order by order and are averaged as in one process.
ORDERS_PER_TASK = 10

#: The values fixed in this module (``PARAMETERS.md``).  α, the strategies, the random-order runs,
#: the null graphs and model, the seed, the REACH sample and the α grid are run options
#: (``--robustness-*``), not listed here.
FIXED_PARAMETERS: tuple[FixedParameter, ...] = (
    FixedParameter(
        name="Random-strategy efficiency orders",
        value=_EFFICIENCY_ORDERS_CAP,
        scope="robustness",
        affects="The random strategy's weighted-efficiency curve is averaged over at most this many of its "
        "random orders (its residual-size curves use all --robustness-runs of them).",
        source="network/robustness/runner.py: _EFFICIENCY_ORDERS_CAP",
        note="Each efficiency grid point costs an all-pairs Dijkstra.",
    ),
)


@dataclass(frozen=True)
class RobustnessConfig:
    """Configuration for :func:`run_robustness`.

    ``alpha``           disparity-filter threshold; ``None`` or values outside
                        ``(0, 1)`` disable the filter and use the full graph
    ``strategies``      list of attack-strategy tokens (any of
                        :data:`~network.robustness.attacks.STRATEGY_SPECS` keys).
                        ``None`` uses
                        :data:`~network.robustness.attacks.DEFAULT_STRATEGIES`.
    ``n_random_runs``   independent random orders averaged into the
                        ``"random"`` strategy curve (≥ 1)
    ``n_null``          number of weight-rewiring null simulations per
                        strategy; ``0`` disables the null model
    ``null_model``      which null to rewire against: ``"configuration"``
                        (degrees and each node's own weights) or ``"reciprocal"``
                        (also reciprocity); neither refits the weights
    ``seed``            single seed driving every stochastic component
    ``reach_sample``    source-sample size for ``"REACH"`` curves on graphs
                        larger than this many nodes
    ``n_rewire_swaps``  per-null-simulation swap budget; ``None`` lets the
                        null model use its own default of ``10·|E|``
    ``alpha_grid``      optional list of disparity-filter α values for the
                        backbone-sensitivity sweep (R per strategy×metric at
                        each α, no null/efficiency/modular); ``0`` in the list
                        means the full graph.  ``None`` skips the sweep.
    """

    alpha: float | None = 0.05
    strategies: list[str] | None = None
    n_random_runs: int = 100
    n_null: int = 20
    null_model: str = "configuration"
    seed: int = 42
    reach_sample: int = 500
    n_rewire_swaps: int | None = field(default=None)
    alpha_grid: list[float] | None = None

    def __post_init__(self) -> None:
        if self.n_random_runs < 1:
            raise ValueError(f"n_random_runs must be >= 1; got {self.n_random_runs}")
        if self.n_null < 0:
            raise ValueError(f"n_null must be >= 0; got {self.n_null}")
        if self.null_model not in ("configuration", "reciprocal"):
            raise ValueError(f"null_model must be 'configuration' or 'reciprocal'; got {self.null_model!r}")
        if self.alpha is not None and not (0 <= self.alpha <= 1):
            raise ValueError(f"alpha must be in [0, 1] or None; got {self.alpha}")
        if self.reach_sample <= 0:
            raise ValueError(f"reach_sample must be positive; got {self.reach_sample}")
        if self.alpha_grid is not None:
            for a in self.alpha_grid:
                if not (0 <= a < 1):
                    raise ValueError(f"alpha_grid values must be in [0, 1); got {a}")
        if self.strategies is not None:
            if not self.strategies:
                raise ValueError("strategies must contain at least one entry; got an empty list")
            for token in self.strategies:
                parse_strategy(token)  # raises ValueError on unknown names


def run_robustness(
    G: nx.DiGraph,
    partitions: dict[str, dict[Any, Any]] | None = None,
    config: RobustnessConfig | None = None,
    *,
    progress: Callable[[str], None] | None = None,
    pool: Any = None,
) -> dict[str, Any]:
    """Run the full robustness battery on *G* and return a JSON-serialisable payload.

    *pool* (``network.workers.Workers``) spreads the attack curves — nearly all of the battery's cost — over
    worker processes. The figures are those of a run in one process, to the last digit: everything random
    (the removal orders, the null graphs, what a sampled REACH curve draws) is drawn here, from the one
    stream and in the same order, and a worker only computes the curves those draws determine
    (:class:`_StrategyCurves`).

    *partitions* maps a partition label (e.g. ``"leiden"``) to a
    ``{node_id: community_id}`` dict — usually a strategy result from
    :mod:`network.community`.  Pass ``None`` to skip modular curves.

    *progress* receives a short status label before each major step
    (``"disparity"``, ``"baseline-efficiency"``, ``"pagerank"``,
    ``"null/pagerank/3"``, ``"modular/leiden"``, …) so the CLI command can
    stream live log output.

    Payload shape::

        {
          "config":     {alpha, strategies, n_random_runs, n_null, null_model,
                         seed, reach_sample, n_rewire_swaps, alpha_grid},
          "graph":      {n, m, alpha, backbone_n, backbone_m,
                         filtered: bool,
                         filter_skipped: "uniform_weights" | None},
          "efficiency": {
            "baseline":  float,
            "fractions": [...],                      # coarse grid, shared by all curves
            "curves":    {<strategy_key>: [...], …}, # observed backbone only, no null
          },
          "strategies": {
            <strategy_key>: {
              "label":       human-readable name,
              "curve_wcc":   [...], "curve_scc": [...],
              "curve_reach": [...], "curve_strength": [...],
              "r_<metric>":  float,        # for each of wcc / scc / reach / strength
              "fc_<metric>": float|None,
              "null": {
                "model":               "configuration" | "reciprocal",
                "r_<metric>":          {"mean": float, "std": float, "z": float,
                                        "p": float,   # two-sided add-one empirical p
                                        "q": float},  # BH-adjusted across the grid
                "curve_<metric>_mean": [...],
                "curve_<metric>_std":  [...],
              } | None,
            }, ...
          },
          "modular": {
            <partition_label>: {
              <strategy_key>: {"intra": [...], "inter": [...], "ratio": [...]},
              ...
            }, ...
          } | None,
          "ban_waves": {
            <partition_label>: [
              {"community": str, "n": int, "fraction": float,
               "s_<metric>": float, "random_<metric>": float|None},
              ...                                    # sorted by block size desc
            ], ...                                   # the command adds an optional
                                                     # "community_label" per row for
                                                     # label-group partitions
          } | None,
          "alpha_sensitivity": {
            "strategies": [<strategy_key>, ...],
            "rows": [
              {"alpha": float, "backbone_n": int, "backbone_m": int,
               "r": {<strategy_key>: {"wcc": float, "scc": float,
                                      "reach": float, "strength": float}}},
              ...                                    # one row per α in the grid
            ],
          } | None,
        }

    ``<strategy_key>`` is the canonical strategy token (a bare lowercase name).

    ``graph.filter_skipped`` is ``"uniform_weights"`` when a backbone was requested
    but every edge carries the same weight (``--edge-weight-strategy NONE``): the
    disparity test is then uninformative, so the battery runs on the full graph
    (``filtered`` is ``False``) instead of a degenerate near-edgeless backbone.  The
    α-sensitivity rows fall back to the full graph for the same reason.
    """
    return Battery(G, config, pool=pool).finish(partitions, progress)


class Battery:
    """The robustness battery of one graph, begun and finished in two moves (:func:`run_robustness` makes
    both at once).

    With worker processes, making one prepares the backbone and hands every attack curve out at once — the
    strategies on the observed graph and on each null graph — after drawing, here and in order, everything
    they need that is random. :meth:`finish` then waits for the curves and computes the rest. ``behind`` hands
    the curves out behind everything else (``Workers.submit_behind``): an analysis begins its battery as soon
    as its graph exists, and the curves take the workers that nothing else needs. The curves do not read the
    communities; what does (the modular curves, the ban waves) is computed in :meth:`finish`, which is given
    them. Without worker processes everything happens in :meth:`finish`, in the order of the log.

    The random stream is one and runs in the same order either way: the observed graph's orders, the null
    graphs with theirs, then what :meth:`finish` draws (ban waves, the α grid).
    """

    def __init__(
        self, G: nx.DiGraph, config: RobustnessConfig | None = None, *, pool: Any = None, behind: bool = False
    ) -> None:
        self.G = G
        self.config = config or RobustnessConfig()
        self.pool = pool
        self.behind = behind
        self.spread = pool is not None and pool.spread
        self.rng = np.random.default_rng(self.config.seed)
        self._prepared: tuple[Any, ...] | None = None
        #: The steps made before anyone listened, told at the start of :meth:`finish`.
        self._early_steps: list[str] = []
        self._observed: dict[str, _StrategyCurves] | None = None
        self._nulls: list[tuple[str, str, _StrategyCurves]] | None = None
        if self.spread:
            self._prepare(self._early_steps.append)
            backbone, resolved = self._prepared[0], self._prepared[4]
            self._observed = {canonical: self._plan(canonical, backbone, canonical) for canonical in resolved}
            if self.config.n_null > 0:
                # Before anything is waited for, so that every curve is handed out at once. The stream is
                # drawn in the order of a run in one process: nothing between the two draws from it.
                self._nulls = self._plan_nulls()

    def _prepare(self, progress: Callable[[str], None]) -> None:
        """Steps 1 to 3: the backbone, its efficiency, the strategies."""
        G, config = self.G, self.config
        # 1. Optional disparity-filter backbone
        progress("disparity")
        filtered = False
        filter_skipped: str | None = None
        if config.alpha is not None and 0 < config.alpha < 1:
            backbone = disparity_filter(G, alpha=config.alpha)
            # On uniform weights the disparity test is uninformative and disparity_filter returns the
            # full graph (logging a warning) — record the skip rather than claim a backbone.
            if has_uniform_weights(G):
                filter_skipped = "uniform_weights"
            else:
                filtered = True
        else:
            backbone = G.copy()

        # 2. Baseline weighted global efficiency
        progress("baseline-efficiency")
        baseline_eff = weighted_global_efficiency(backbone)

        # 3. Resolve strategy list — apply defaults and parse each token to its
        # canonical lowercase name, which is the dict key used in the payload.
        raw_strategies = list(config.strategies) if config.strategies else list(DEFAULT_STRATEGIES)
        resolved: list[str] = []
        for token in raw_strategies:
            resolved.append(parse_strategy(token))
        # de-duplicate while preserving order
        seen: set[str] = set()
        resolved = [c for c in resolved if not (c in seen or seen.add(c))]

        self._prepared = (backbone, filtered, filter_skipped, baseline_eff, resolved)

    def _plan(
        self, label: str, g: nx.DiGraph, canonical: str, progress: Callable[[str], None] | None = None
    ) -> _StrategyCurves:
        """The curves of a strategy on a graph, planned: what is random is drawn, and with worker processes
        the curves are handed out. One process computes them here, so the step is announced here."""
        if not self.spread and progress is not None:
            progress(label)
        config = self.config
        return _StrategyCurves(
            g, canonical, config.n_random_runs, config.reach_sample, self.rng, self.pool, behind=self.behind
        )

    def _plan_nulls(self, progress: Callable[[str], None] | None = None) -> list[tuple[str, str, _StrategyCurves]]:
        backbone, resolved = self._prepared[0], self._prepared[4]
        config = self.config
        planned_nulls = []
        for k, null_g in enumerate(
            null_distribution(
                backbone,
                n_simulations=config.n_null,
                rng=self.rng,
                n_swaps=config.n_rewire_swaps,
                model=config.null_model,
            ),
            start=1,
        ):
            for canonical in resolved:
                label = f"null/{canonical}/{k}"
                planned_nulls.append((label, canonical, self._plan(label, null_g, canonical, progress)))
        return planned_nulls

    def finish(
        self,
        partitions: dict[str, dict[Any, Any]] | None = None,
        progress: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """Wait for the curves, compute what is left and return the payload (:func:`run_robustness`)."""
        progress = progress or (lambda _: None)
        if self._prepared is None:
            self._prepare(progress)
        else:
            for step in self._early_steps:
                progress(step)
        G, config, rng, pool, spread = self.G, self.config, self.rng, self.pool, self.spread
        backbone, filtered, filter_skipped, baseline_eff, resolved = self._prepared

        def plan(label: str, g: nx.DiGraph, canonical: str) -> _StrategyCurves:
            return self._plan(label, g, canonical, progress)

        def take(label: str, planned: _StrategyCurves) -> dict[str, list[float]]:
            # With workers a step is announced where its result is waited for.
            if spread:
                progress(label)
            return planned.mean_curves()

        # 4. Per-strategy curves on the (possibly filtered) backbone
        strategy_results: dict[str, dict[str, Any]] = {}
        strategy_orders: dict[str, list[list[Any]]] = {}
        observed = self._observed
        nulls = self._nulls
        if observed is None:
            observed = {canonical: plan(canonical, backbone, canonical) for canonical in resolved}
        for canonical in resolved:
            mean_curves = take(canonical, observed[canonical])
            strategy_orders[canonical] = observed[canonical].orders
            strategy_results[canonical] = {
                "label": strategy_label(canonical),
                **{f"curve_{m}": mean_curves[m] for m in _METRICS},
                **{f"r_{m}": r_index(mean_curves[m]) for m in _METRICS},
                **{f"fc_{m}": critical_threshold(mean_curves[m], drop_to=CRITICAL_DROP_TO) for m in _METRICS},
                "null": None,
            }

        # 5. Coarse weighted-efficiency curves — observed backbone only.  The null
        # re-runs every attack K times and each grid point costs an all-pairs
        # Dijkstra, so the null band covers the residual-size metrics instead.
        eff_fractions: list[float] = [0.0]
        eff_curves: dict[str, list[float]] = {}
        for canonical in resolved:
            progress(f"efficiency/{canonical}")
            per_order = [
                efficiency_curve(backbone, order, n_points=EFFICIENCY_GRID_POINTS)
                for order in strategy_orders[canonical][:_EFFICIENCY_ORDERS_CAP]
            ]
            eff_fractions = per_order[0][0]
            eff_curves[canonical] = _mean_curve([values for _, values in per_order])

        # 6. Null-model simulations
        if config.n_null > 0:
            null_rs: dict[str, dict[str, list[float]]] = {
                canonical: {m: [] for m in _METRICS} for canonical in resolved
            }
            null_curves: dict[str, dict[str, list[list[float]]]] = {
                canonical: {m: [] for m in _METRICS} for canonical in resolved
            }
            if nulls is None:
                nulls = self._plan_nulls(progress)
            for label, canonical, planned in nulls:
                mean_curves_null = take(label, planned)
                for m in _METRICS:
                    curve = mean_curves_null[m]
                    null_curves[canonical][m].append(curve)
                    null_rs[canonical][m].append(r_index(curve))
            nulls = []
            for canonical in resolved:
                null_data: dict[str, Any] = {"model": config.null_model}
                for m in _METRICS:
                    observed = strategy_results[canonical][f"r_{m}"]
                    z, mean, std = z_score(observed, null_rs[canonical][m])
                    # The add-one empirical p carries the same comparison without
                    # the z-score's normality assumption — and stays defined when
                    # the null variance collapses to zero (z = nan).
                    p = empirical_p(observed, null_rs[canonical][m])
                    null_data[f"r_{m}"] = {"mean": mean, "std": std, "z": z, "p": p}
                    mean_curve, std_curve = _mean_and_std_curve(null_curves[canonical][m])
                    null_data[f"curve_{m}_mean"] = mean_curve
                    null_data[f"curve_{m}_std"] = std_curve
                strategy_results[canonical]["null"] = null_data

            # Benjamini-Hochberg FDR correction across the whole (strategy × metric)
            # grid of empirical p-values — the runner tests |resolved|×4 hypotheses
            # at once, so a per-cell p overstates significance.  q is written
            # alongside p in each cell (nan p → nan q, e.g. degenerate nulls).
            _grid = [(canonical, m) for canonical in resolved for m in _METRICS]
            _ps = [strategy_results[c]["null"][f"r_{m}"]["p"] for c, m in _grid]
            for (canonical, m), q in zip(_grid, bh_adjust(_ps), strict=True):
                strategy_results[canonical]["null"][f"r_{m}"]["q"] = q

        # 7. Modular curves per partition × strategy
        modular_results: dict[str, dict[str, Any]] | None = None
        if partitions:
            modular_results = {}
            for partition_name, partition in partitions.items():
                progress(f"modular/{partition_name}")
                modular_results[partition_name] = {
                    canonical: modular_robustness_curves(backbone, strategy_orders[canonical][0], partition)
                    for canonical in resolved
                }

        # 8. Ban-wave scenarios per partition — whole-block removal vs the
        # equal-q random baseline.  Reuses the random strategy's mean curves when
        # it was selected; otherwise computes a dedicated set so the baseline
        # columns are always present.
        ban_waves: dict[str, list[dict[str, Any]]] | None = None
        if partitions:
            if "random" in strategy_results:
                random_curves = {m: strategy_results["random"][f"curve_{m}"] for m in _METRICS}
            else:
                baseline = plan("banwave/random-baseline", backbone, "random")
                random_curves = take("banwave/random-baseline", baseline)
            ban_waves = {}
            for partition_name, partition in partitions.items():
                progress(f"banwave/{partition_name}")
                rows = ban_wave_rows(
                    backbone,
                    partition,
                    random_curves,
                    reach_sample=config.reach_sample,
                    rng=rng,
                    min_block_size=BAN_WAVE_MIN_BLOCK_SIZE,
                )
                if rows:
                    ban_waves[partition_name] = rows
            ban_waves = ban_waves or None

        # 9. Backbone α-sensitivity sweep — R per strategy×metric at each α in the
        # grid, so a reviewer can see whether the R ranking is a backbone artefact.
        # No null / efficiency / modular pass here; it is a cheap robustness check.
        alpha_sensitivity: dict[str, Any] | None = None
        if config.alpha_grid:
            rows_by_alpha: list[dict[str, Any]] = []
            for a in config.alpha_grid:
                progress(f"alpha-grid/{a}")
                if 0 < a < 1:
                    bb = disparity_filter(G, alpha=a)
                else:
                    bb = G
                row: dict[str, Any] = {
                    "alpha": a,
                    "backbone_n": bb.number_of_nodes(),
                    "backbone_m": bb.number_of_edges(),
                    "r": {},
                }
                at_alpha = {
                    canonical: _StrategyCurves(bb, canonical, config.n_random_runs, config.reach_sample, rng, pool)
                    for canonical in resolved
                }
                for canonical in resolved:
                    mean_curves_a = at_alpha[canonical].mean_curves()
                    row["r"][canonical] = {m: r_index(mean_curves_a[m]) for m in _METRICS}
                rows_by_alpha.append(row)
            alpha_sensitivity = {"strategies": list(resolved), "rows": rows_by_alpha}

        return {
            "config": {
                "alpha": config.alpha,
                "strategies": list(resolved),
                "n_random_runs": config.n_random_runs,
                "n_null": config.n_null,
                "null_model": config.null_model,
                "seed": config.seed,
                "reach_sample": config.reach_sample,
                "n_rewire_swaps": config.n_rewire_swaps,
                "alpha_grid": list(config.alpha_grid) if config.alpha_grid else None,
            },
            "graph": {
                "n": G.number_of_nodes(),
                "m": G.number_of_edges(),
                "alpha": config.alpha,
                "backbone_n": backbone.number_of_nodes(),
                "backbone_m": backbone.number_of_edges(),
                "filtered": filtered,
                "filter_skipped": filter_skipped,
            },
            "efficiency": {"baseline": baseline_eff, "fractions": eff_fractions, "curves": eff_curves},
            "strategies": strategy_results,
            "modular": modular_results,
            "ban_waves": ban_waves,
            "alpha_sensitivity": alpha_sensitivity,
        }


def strategy_r_indices(
    g: nx.DiGraph,
    strategies: list[str],
    *,
    n_random_runs: int,
    reach_sample: int,
    rng: np.random.Generator,
) -> dict[str, dict[str, float]]:
    """``{strategy: {metric: R}}`` on *g*: the R-index of each attack's residual-size curves, computed as
    :func:`run_robustness` computes it on the data and on every random graph (no efficiency curve, no null).
    ``network.calibration`` reads it on graphs without structure and on their own random versions."""
    indices: dict[str, dict[str, float]] = {}
    for token in strategies:
        _, curves = _compute_strategy_curves(g, parse_strategy(token), n_random_runs, reach_sample, rng)
        indices[parse_strategy(token)] = {metric: r_index(curves[metric]) for metric in _METRICS}
    return indices


# ── private helpers ──────────────────────────────────────────────────────────


def _strategy_orders(
    g: nx.DiGraph, strategy_token: str, n_random_runs: int, rng: np.random.Generator
) -> list[list[Any]]:
    """The removal orders of *strategy_token* on *g*: ``n_random_runs`` independent orderings for
    ``"random"``, the one deterministic order of every other strategy."""
    if strategy_token == "random":
        return [removal_order(g, "random", rng=rng) for _ in range(n_random_runs)]
    return [removal_order(g, strategy_token, rng=rng)]


def _reach_states(
    g: nx.DiGraph, orders: list[list[Any]], reach_sample: int | None, rng: np.random.Generator
) -> list[dict[str, Any] | None]:
    """The state of ``rng`` at the start of each order's REACH curve, with ``rng`` moved past what that curve
    draws (:func:`~network.robustness.metrics.reach_draws`); ``None`` for a curve that draws nothing, which is
    every curve of a graph no larger than the sample. The other metrics draw nothing."""
    states: list[dict[str, Any] | None] = []
    for order in orders:
        state = rng.bit_generator.state
        states.append(state if reach_draws(g, order, reach_sample, rng) else None)
    return states


def order_curves(
    g: nx.DiGraph, orders: list[list[Any]], reach_sample: int | None, states: list[dict[str, Any] | None]
) -> dict[str, list[list[float]]]:
    """The residual-size curve of every order, per metric: ``{metric: [curve of each order]}``.

    Everything random was drawn before (:func:`_strategy_orders`, :func:`_reach_states`), so this computes the
    same curves wherever and whenever it runs: it is what a worker process is handed
    (``network.workers``). A REACH curve that samples resumes the generator from its noted state.
    """
    curves: dict[str, list[list[float]]] = {m: [] for m in _METRICS}
    for order, state in zip(orders, states, strict=True):
        rng = np.random.default_rng()
        if state is not None:
            rng.bit_generator.state = state
        found = attack_curves(g, order, reach_sample=reach_sample, rng=rng)
        for m in _METRICS:
            curves[m].append(found[_METRIC_KEYS[m]])
    return curves


class _StrategyCurves:
    """The curves of one strategy on one graph: its orders drawn, its curves computed here or by workers.

    Making one draws from ``rng`` exactly what computing the curves in place would draw, in the same order —
    the orders, then what each order's REACH curve samples — so the stream every strategy and every null
    graph shares runs as it does in one process, whoever computes the curves. With worker processes the orders
    are handed out :data:`ORDERS_PER_TASK` at a time (``behind``: behind everything else the workers are
    asked, ``Workers.submit_behind``); without, the curves are computed at once.
    """

    def __init__(
        self,
        g: nx.DiGraph,
        strategy_token: str,
        n_random_runs: int,
        reach_sample: int | None,
        rng: np.random.Generator,
        pool: Any = None,
        *,
        behind: bool = False,
    ) -> None:
        self.orders = _strategy_orders(g, strategy_token, n_random_runs, rng)
        states = _reach_states(g, self.orders, reach_sample, rng)
        self._tasks: list[Any] = []
        self._means: dict[str, list[float]] | None = None
        if pool is not None and pool.spread:
            hand_out = pool.submit_behind if behind else pool.submit
            for first in range(0, len(self.orders), ORDERS_PER_TASK):
                last = first + ORDERS_PER_TASK
                self._tasks.append(hand_out(order_curves, g, self.orders[first:last], reach_sample, states[first:last]))
        else:
            self._means = self._mean(order_curves(g, self.orders, reach_sample, states))

    @staticmethod
    def _mean(curves: dict[str, list[list[float]]]) -> dict[str, list[float]]:
        return {m: _mean_curve(curves[m]) for m in _METRICS}

    def mean_curves(self) -> dict[str, list[float]]:
        """``{metric: mean curve over the orders}``, waiting for the workers when they compute it."""
        if self._means is None:
            curves: dict[str, list[list[float]]] = {m: [] for m in _METRICS}
            for task in self._tasks:
                part = task.result()
                for m in _METRICS:
                    curves[m].extend(part[m])
            self._means = self._mean(curves)
            self._tasks = []
        return self._means


def _compute_strategy_curves(
    g: nx.DiGraph,
    strategy_token: str,
    n_random_runs: int,
    reach_sample: int,
    rng: np.random.Generator,
) -> tuple[list[list[Any]], dict[str, list[float]]]:
    """Return ``(orders, {metric: mean_curve})`` for *strategy_token* on *g*.

    For ``"random"`` the curves are means over ``n_random_runs`` independent
    orderings; for every other strategy the order is deterministic and the
    curve is a single trace.  The full *orders* list is returned so the
    modular pass can reuse the first order and the efficiency pass can
    average over (a capped number of) them without recomputing.
    """
    planned = _StrategyCurves(g, strategy_token, n_random_runs, reach_sample, rng)
    return planned.orders, planned.mean_curves()


def _mean_curve(curves: list[list[float]]) -> list[float]:
    """Element-wise mean across a list of equally-long curves."""
    if not curves:
        return []
    arr = np.asarray(curves, dtype=float)
    return arr.mean(axis=0).tolist()


def _mean_and_std_curve(
    curves: list[list[float]],
) -> tuple[list[float], list[float]]:
    """Element-wise mean and sample std (``ddof=1`` when ≥ 2 samples)."""
    if not curves:
        return [], []
    arr = np.asarray(curves, dtype=float)
    ddof = 1 if arr.shape[0] > 1 else 0
    return arr.mean(axis=0).tolist(), arr.std(axis=0, ddof=ddof).tolist()


__all__ = [
    "ALL_STRATEGIES",
    "DEFAULT_STRATEGIES",
    "DYNAMIC_STRATEGIES",
    "RobustnessConfig",
    "STATIC_STRATEGIES",
    "STRATEGY_SPECS",
    "run_robustness",
    "strategy_r_indices",
]
