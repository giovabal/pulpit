#!/usr/bin/env python3
"""Say what moved between two exports of the same network.

After a change of code, an upgrade, a new crawl or another set of options, the question is which results
changed and by how much. This reads the data files of two exports and lists the differences: the
whole-network statistics and their z-scores, the modularity tests, homophily and the label flows, the dyadic
regression, the robustness figures, the dominance counts and roles, every channel measure, the partitions
(Adjusted Rand Index between the two), the audience figures, the event tests, and the same for each period of
a timeline. A section with nothing to report says so.

    python compare_exports.py exports/OLD exports/NEW

`python manage.py compare_analysis` is another thing: it puts a second network beside the first on the pages
of one export. This compares the numbers of two runs and prints what differs. To make the second run with the
options of the first, see `rerun_export.py`.

It reads files only: no database, no Django.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
from scipy.stats import spearmanr
from sklearn.metrics import adjusted_rand_score

#: Two figures are the same when they differ by less than this share of the larger (or of 1).
RELATIVE_TOLERANCE = 5e-4
#: A z-score is reported when it moves by more than this, or crosses |z| = Z_NOTABLE.
Z_MOVE = 1.0
Z_NOTABLE = 2.0
ALPHA = 0.05
METRICS = ("wcc", "scc", "reach", "strength")


#: Options a summary records as the run resolved them since 0.34 only (``rerun_export.RESOLVED_SINCE_034``).
RESOLVED_SINCE_034 = frozenset({"channel_types", "edge_weight_strategy"})


def load(root: Path, name: str, folder: str = "data") -> Any:
    path = root / folder / name
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def number(value: Any) -> float | None:
    """A figure as the pages write it ("7,734", "12.5%", 0.31) as a number; ``None`` for anything else."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return None if isinstance(value, float) and math.isnan(value) else float(value)
    try:
        return float(str(value).replace(",", "").replace("%", "").strip())
    except ValueError:
        return None


def same(a: Any, b: Any) -> bool:
    x, y = number(a), number(b)
    if x is None or y is None:
        return a == b or (x is None and y is None and str(a) == str(b))
    return abs(x - y) <= RELATIVE_TOLERANCE * max(1.0, abs(x), abs(y))


def shown(value: Any, digits: int = 3) -> str:
    x = number(value)
    if x is None:
        return "—" if value in (None, "") else str(value)
    return f"{x:.{digits}f}"


def flagged(values: Any) -> int:
    """How many q-values of a list, or of a grid, are below :data:`ALPHA`."""
    flat = [v for line in values for v in line] if values and isinstance(values[0], list) else list(values or [])
    return sum(1 for v in flat if isinstance(v, (int, float)) and v < ALPHA)


def current_label(label: str) -> str:
    """A statistic's name in an export made before 0.32, as it is named now. The degree centralisations of
    those exports were another quantity (not Freeman's index): they keep their name and are listed apart."""
    if "degree centrality centralisation" in label.lower():
        return label
    return label.replace("centralisation (approx., 0–1)", "centralisation (against the top score, 0–1)")


class Report:
    """The lines of the comparison, by section."""

    def __init__(self) -> None:
        self.sections: list[tuple[str, list[str]]] = []

    def section(self, title: str) -> list[str]:
        lines: list[str] = []
        self.sections.append((title, lines))
        return lines

    @property
    def differences(self) -> int:
        return sum(len(lines) for _title, lines in self.sections)

    def text(self) -> str:
        out = []
        for title, lines in self.sections:
            out.append(f"\n== {title}")
            out.extend(f"  {line}" for line in lines or ["the same"])
        return "\n".join(out).lstrip("\n")


# ── the run ───────────────────────────────────────────────────────────────────────────────────────────────


def run(old: Path, new: Path, lines: list[str]) -> None:
    a, b = load(old, "summary.json", ""), load(new, "summary.json", "")
    if a is None or b is None:
        lines.append("summary.json is missing from one of the exports")
        return
    for key, name in (("pulpit_version", "version"), ("nodes", "channels"), ("edges", "ties")):
        if a.get(key) != b.get(key):
            lines.append(f"{name}: {a.get(key)} -> {b.get(key)}")

    def span(summary: Any) -> str:
        return f"{summary.get('first_message')} … {summary.get('last_message')}"

    def calibration(summary: Any) -> str:
        return (summary.get("calibration") or {}).get("name") or "Pulpit's own values"

    if span(a) != span(b):
        lines.append(f"messages: {span(a)} -> {span(b)}")
    if calibration(a) != calibration(b):
        lines.append(f"calibration: {calibration(a)} -> {calibration(b)}")
    options_a, options_b = a.get("options") or {}, b.get("options") or {}
    for key in sorted(set(options_a) | set(options_b)):
        if key != "calibration" and key in options_a and key in options_b and options_a[key] != options_b[key]:
            if key in RESOLVED_SINCE_034 and None in (options_a[key], options_b[key]):
                # Null is a flag left out before 0.34, not a value: that run took the configuration of its day,
                # which its summary does not hold. Nothing can be said, and nothing is.
                continue
            lines.append(f"option {key}: {options_a[key]!r} -> {options_b[key]!r}")


# ── whole-network statistics, modularity, homophily, dyadic regression ─────────────────────────────────────


def statistics(old: Any, new: Any, lines: list[str]) -> None:
    # Both sides are read under today's names, so that two exports made before a renaming compare as well.
    a = {current_label(row["label"]): row for row in old.get("summary_rows", [])}
    b = {current_label(row["label"]): row for row in new.get("summary_rows", [])}
    for label in sorted(set(a) | set(b)):
        before, after = a.get(label), b.get(label)
        if before is None or after is None:
            lines.append(
                f"only in the {'new' if before is None else 'old'} one: {label} = {(after or before)['value']}"
            )
            continue
        if not same(before["value"], after["value"]):
            lines.append(f"{label}: {before['value']} -> {after['value']}")
        tests_a, tests_b = before.get("significance") or {}, after.get("significance") or {}
        for baseline in sorted(set(tests_a) & set(tests_b)):
            za, zb = (tests_a[baseline] or {}).get("z"), (tests_b[baseline] or {}).get("z")
            if za is None or zb is None:
                continue
            if abs(za - zb) > Z_MOVE or (abs(za) > Z_NOTABLE) != (abs(zb) > Z_NOTABLE):
                pa, pb = tests_a[baseline].get("p"), tests_b[baseline].get("p")
                lines.append(f"{label}, against {baseline}: z {za:.2f} -> {zb:.2f} (p {shown(pa)} -> {shown(pb)})")
    before_rows = {row["strategy"]: row for row in old.get("modularity_rows", [])}
    for row in new.get("modularity_rows", []):
        was = before_rows.get(row["strategy"])
        if was is None:
            continue
        keys = ("modularity", "modularity_z", "modularity_p")
        if any(not same(was.get(key), row.get(key)) for key in keys):
            lines.append(
                f"modularity, {row['strategy']}: Q {was['modularity']} -> {row['modularity']}, "
                f"z {was['modularity_z']} -> {row['modularity_z']}, p {was['modularity_p']} -> {row['modularity_p']}"
            )


def homophily(old: Any, new: Any, lines: list[str]) -> None:
    if not old or not new:
        return
    before = {group["group"]: group for group in old.get("groups", [])}
    for group in new.get("groups", []):
        was = before.get(group["group"])
        if was is None:
            lines.append(f"{group['group']}: only in the new one")
            continue
        name = group["group"]
        for unit in ("ties", "citations"):
            x, y = was["assortativity"][unit], group["assortativity"][unit]
            # No p-value where the assortativity is undefined (every labelled tie inside one label).
            pa, pb = x["p"], y["p"]
            crossed = (pa is None) != (pb is None) or (pa is not None and (pa < ALPHA) != (pb < ALPHA))
            if not same(x["value"], y["value"]) or crossed:
                lines.append(
                    f"{name}: r ({unit}) {shown(x['value'])} p {shown(x['p'])} -> {shown(y['value'])} p {shown(y['p'])}"
                )
        za, zb = number(was.get("ties_inside_z")), number(group.get("ties_inside_z"))
        if za is not None and zb is not None and abs(za - zb) > Z_MOVE:
            lines.append(f"{name}: ties inside labels, z {za:.2f} -> {zb:.2f}")
        rows = {row["label"]: row for row in was["rows"]}
        counts = [0, 0]
        for row in group["rows"]:
            prior = rows.get(row["label"])
            if prior is None:
                continue
            for side in ("out", "in"):
                qa, qb = prior.get(f"ih_{side}_q"), row.get(f"ih_{side}_q")
                counts[0] += qa is not None and qa < ALPHA
                counts[1] += qb is not None and qb < ALPHA
                if (qa is None) != (qb is None) or (qa is not None and (qa < ALPHA) != (qb < ALPHA)):
                    lines.append(
                        f"{name}: inbreeding homophily of {row['label']} ({side}), q {shown(qa)} -> {shown(qb)}"
                    )
        if counts[0] != counts[1]:
            lines.append(f"{name}: label sides with q < {ALPHA}: {counts[0]} -> {counts[1]}")
        flows_a, flows_b = was.get("flows") or {}, group.get("flows") or {}
        for key, reading in (("q", "against the degrees"), ("q_leaving", "among the ties that leave a label")):
            if flows_a.get(key) and flows_b.get(key) and flagged(flows_a[key]) != flagged(flows_b[key]):
                lines.append(f"{name}: flows flagged {reading}: {flagged(flows_a[key])} -> {flagged(flows_b[key])}")


def regression(old: Any, new: Any, lines: list[str]) -> None:
    if not old or not new:
        return
    if (old.get("skipped"), new.get("skipped")) != (None, None):
        if old.get("skipped") != new.get("skipped"):
            lines.append(f"dyadic regression: {old.get('skipped') or 'fitted'} -> {new.get('skipped') or 'fitted'}")
        return
    for model_a, model_b in zip(old.get("models", []), new.get("models", []), strict=False):
        if not same(model_a.get("r2"), model_b.get("r2")):
            lines.append(
                f"dyadic regression, {model_a['dependent']}: R² {shown(model_a['r2'], 4)} -> {shown(model_b['r2'], 4)}"
            )
        for ca, cb in zip(model_a["coefficients"], model_b["coefficients"], strict=False):
            pa, pb = ca.get("p"), cb.get("p")
            crossed = pa is not None and pb is not None and (pa < ALPHA) != (pb < ALPHA)
            if not same(ca.get("coef"), cb.get("coef")) or crossed or (pa is None) != (pb is None):
                lines.append(
                    f"dyadic regression, {model_a['dependent']}, {ca['label']}: "
                    f"{shown(ca.get('coef'), 4)} (p {shown(pa)}) -> {shown(cb.get('coef'), 4)} (p {shown(pb)})"
                )


def network(old: Path, new: Path, lines: list[str], folder: str = "data") -> None:
    a, b = load(old, "network_metrics.json", folder), load(new, "network_metrics.json", folder)
    if a is None or b is None:
        return
    statistics(a, b, lines)
    homophily(a.get("label_mixing"), b.get("label_mixing"), lines)
    regression(a.get("mrqap"), b.get("mrqap"), lines)


# ── robustness, dominance ─────────────────────────────────────────────────────────────────────────────────


def robustness(old: Path, new: Path, lines: list[str], folder: str = "data") -> None:
    a, b = load(old, "robustness.json", folder), load(new, "robustness.json", folder)
    if a is None or b is None:
        return
    if a["graph"]["backbone_m"] != b["graph"]["backbone_m"]:
        lines.append(f"backbone: {a['graph']['backbone_m']} ties -> {b['graph']['backbone_m']}")
    worst, where, moved = 0.0, "", []
    significant = [0, 0]
    for strategy, after in b["strategies"].items():
        before = a["strategies"].get(strategy)
        if before is None:
            lines.append(f"attack {strategy}: only in the new one")
            continue
        for metric in METRICS:
            delta = abs(before[f"r_{metric}"] - after[f"r_{metric}"])
            if delta > worst:
                worst, where = delta, f"{strategy}, {metric.upper()}"
            null_a = (before.get("null") or {}).get(f"r_{metric}") or {}
            null_b = (after.get("null") or {}).get(f"r_{metric}") or {}
            za, zb = number(null_a.get("z")), number(null_b.get("z"))
            significant[0] += number(null_a.get("q")) is not None and null_a["q"] < ALPHA
            significant[1] += number(null_b.get("q")) is not None and null_b["q"] < ALPHA
            if za is not None and zb is not None and (abs(za - zb) > Z_MOVE or (za > 0) != (zb > 0)):
                moved.append(f"{strategy}, {metric.upper()}: z {za:.2f} -> {zb:.2f}")
    if worst > RELATIVE_TOLERANCE:
        lines.append(f"largest change of an R index: {worst:.4f} ({where})")
    lines.extend(moved)
    if significant[0] != significant[1]:
        lines.append(f"cells with q < {ALPHA}: {significant[0]} -> {significant[1]}")


def dominance(old: Path, new: Path, lines: list[str], folder: str = "data") -> None:
    a, b = load(old, "dominance.json", folder), load(new, "dominance.json", folder)
    if a is None or b is None:
        return
    meta_a, meta_b = a["meta"], b["meta"]
    for key, name in (("links", "links"), ("tested_links", "links tested"), ("validated_links", "links validated")):
        if meta_a.get(key) != meta_b.get(key):
            lines.append(f"{name}: {meta_a.get(key)} -> {meta_b.get(key)}")
    for key in ("relations", "roles"):
        if meta_a.get(key) != meta_b.get(key):
            lines.append(f"{key}: {meta_a.get(key)} -> {meta_b.get(key)}")
    tests_a, tests_b = meta_a.get("hierarchy") or {}, meta_b.get("hierarchy") or {}
    for key in ("springrank_energy", "springrank_p", "transitivity", "transitivity_p", "consistency", "consistency_p"):
        if not same(tests_a.get(key), tests_b.get(key)):
            lines.append(f"hierarchy, {key}: {shown(tests_a.get(key), 4)} -> {shown(tests_b.get(key), 4)}")
    before = {node["id"]: node for node in a["nodes"]}
    shared = [node for node in b["nodes"] if node["id"] in before]
    if len(shared) > 2:
        for key, name in (("springrank", "SpringRank"), ("david_score", "David's score")):
            if any(key not in node or key not in before[node["id"]] for node in shared):
                continue
            rho = float(spearmanr([before[n["id"]][key] for n in shared], [n[key] for n in shared]).statistic)
            if rho < 1 - 1e-9:
                lines.append(f"{name}: rank correlation {rho:.4f} over {len(shared)} channels")
    moves: dict[str, int] = {}
    for node in shared:
        if before[node["id"]]["role"] != node["role"]:
            key = f"{before[node['id']]['role']} -> {node['role']}"
            moves[key] = moves.get(key, 0) + 1
    if moves:
        lines.append(
            f"roles changed for {sum(moves.values())} channels: " + ", ".join(f"{k} ({v})" for k, v in moves.items())
        )


# ── channels ──────────────────────────────────────────────────────────────────────────────────────────────


def channels(old: Path, new: Path, lines: list[str], folder: str = "data") -> None:
    a, b = load(old, "channels.json", folder), load(new, "channels.json", folder)
    if a is None or b is None:
        return
    before = {node["id"]: node for node in a["nodes"]}
    shared = [node for node in b["nodes"] if node["id"] in before]
    if len(a["nodes"]) != len(b["nodes"]) or len(shared) != len(b["nodes"]):
        lines.append(f"channels: {len(a['nodes'])} -> {len(b['nodes'])} ({len(shared)} in both)")
    for entry in b.get("measures", []):
        key = entry[0] if isinstance(entry, (list, tuple)) else entry
        pairs = [(before[node["id"]].get(key), node.get(key)) for node in shared]
        both = [(x, y) for x, y in pairs if number(x) is not None and number(y) is not None]
        gained = sum(1 for x, y in pairs if x is None and y is not None)
        lost = sum(1 for x, y in pairs if x is not None and y is None)
        if not both:
            continue
        xs, ys = np.array([x for x, _ in both], dtype=float), np.array([y for _, y in both], dtype=float)
        delta = float(np.abs(xs - ys).max())
        if delta <= RELATIVE_TOLERANCE * max(1.0, float(np.abs(xs).max())) and not gained and not lost:
            continue
        rho = float(spearmanr(xs, ys).statistic) if len(both) > 2 and np.ptp(xs) and np.ptp(ys) else float("nan")
        note = f", {gained} channels gained a value and {lost} lost it" if gained or lost else ""
        lines.append(f"{key}: largest change {delta:.4g}, rank correlation {rho:.4f}{note}")
    for strategy in sorted({s for node in shared for s in (node.get("communities") or {})}):
        pairs = [
            ((before[node["id"]].get("communities") or {}).get(strategy), (node.get("communities") or {}).get(strategy))
            for node in shared
        ]
        pairs = [(x, y) for x, y in pairs if x is not None and y is not None]
        if not pairs:
            continue
        ari = adjusted_rand_score([str(x) for x, _ in pairs], [str(y) for _, y in pairs])
        if ari < 1 - 1e-9:
            groups = (len({x for x, _ in pairs}), len({y for _, y in pairs}))
            lines.append(
                f"partition {strategy}: Adjusted Rand Index {ari:.4f} between the two ({groups[0]} -> {groups[1]} groups)"
            )
    for key in sorted(k for k in (shared[0] if shared else {}) if k.startswith("module_role")):
        changed = sum(1 for node in shared if before[node["id"]].get(key) != node.get(key))
        if changed:
            lines.append(f"{key}: another role for {changed} of {len(shared)} channels")


# ── audience, events, vacancies ───────────────────────────────────────────────────────────────────────────


def audience(old: Path, new: Path, lines: list[str]) -> None:
    a, b = load(old, "audience.json"), load(new, "audience.json")
    if a is None or b is None:
        return
    overall_a, overall_b = a["participation"]["overall"], b["participation"]["overall"]
    for key in ("accounts", "replies", "gini", "top10_share", "one_time_share"):
        if not same(overall_a.get(key), overall_b.get(key)):
            lines.append(f"{key}: {shown(overall_a.get(key))} -> {shown(overall_b.get(key))}")
    hyper_a, hyper_b = overall_a.get("hyperactive") or {}, overall_b.get("hyperactive") or {}
    for key in ("accounts", "reply_share", "min_replies"):
        if not same(hyper_a.get(key), hyper_b.get(key)):
            lines.append(f"hyperactive accounts, {key}: {shown(hyper_a.get(key))} -> {shown(hyper_b.get(key))}")


def events(old: Path, new: Path, lines: list[str]) -> None:
    a, b = load(old, "event_impact.json"), load(new, "event_impact.json")
    if a is None or b is None:
        return
    if len(a["events"]) != len(b["events"]):
        lines.append(f"events: {len(a['events'])} -> {len(b['events'])}")
    before = {event["id"]: event for event in a["events"]}

    def effects(event: Any, was: list[Any], now: list[Any], against: str = "") -> None:
        metrics = {metric["key"]: metric for metric in was}
        for metric in now:
            prior = metrics.get(metric["key"]) or {}
            for effect in ("level", "slope"):
                x, y = prior.get(effect) or {}, metric.get(effect) or {}
                if not same(x.get("p_placebo"), y.get("p_placebo")) or not same(x.get("q"), y.get("q")):
                    cut = " (window cut by an edge of the data)" if metric.get("truncated") else ""
                    lines.append(
                        f"{event['subject'][:50]}, {metric['label']}{against}, {effect}: placebo p "
                        f"{shown(x.get('p_placebo'))} -> {shown(y.get('p_placebo'))}, q {shown(x.get('q'))} -> "
                        f"{shown(y.get('q'))}{cut}"
                    )

    for event in b["events"]:
        was = before.get(event["id"])
        if was is None:
            continue
        effects(event, was["metrics"], event["metrics"])
        # An event without a scope is tested a second time against the environment, in an analysis that has one.
        control_a, control_b = was.get("control"), event.get("control")
        if control_a and control_b:
            effects(event, control_a["metrics"], control_b["metrics"], ", against the environment")
        elif bool(control_a) != bool(control_b):
            lines.append(
                f"{event['subject'][:50]}: tested against the environment in the {'new' if control_b else 'old'} one only"
            )


def vacancies(old: Path, new: Path, lines: list[str]) -> None:
    a, b = load(old, "vacancy_analysis.json"), load(new, "vacancy_analysis.json")
    if a is None or b is None:
        return

    def analysed(payload: Any) -> dict[int, Any]:
        return {v["pk"]: v for v in payload.get("vacancies", []) if v.get("enough", True)}

    def stars(entry: Any) -> int:
        return sum(
            1
            for candidate in entry.get("candidates", [])
            for test in (candidate.get("significance") or {}).values()
            if test and test.get("q") is not None and test["q"] < ALPHA
        )

    def top(entry: Any) -> list[int]:
        return [candidate["pk"] for candidate in entry.get("candidates", [])[:5]]

    before, after = analysed(a), analysed(b)
    if len(before) != len(after):
        lines.append(f"vacancies analysed: {len(before)} -> {len(after)}")
    for pk, vacancy in after.items():
        was = before.get(pk)
        if was is None:
            continue
        if stars(was) != stars(vacancy):
            lines.append(f"{vacancy['title']}: overlaps with q < {ALPHA}: {stars(was)} -> {stars(vacancy)}")
        if top(was) != top(vacancy):
            lines.append(f"{vacancy['title']}: the first five candidates are not the same")


# ── all of it ─────────────────────────────────────────────────────────────────────────────────────────────


def periods_of(root: Path) -> list[str]:
    return sorted(
        folder.name[5:]
        for folder in root.iterdir()
        if folder.is_dir() and folder.name.startswith("data_") and not folder.name.startswith("data_coordination")
    )


def compare(old: Path, new: Path) -> Report:
    """Everything that differs between the exports in the folders ``old`` and ``new``."""
    report = Report()
    run(old, new, report.section("The two runs"))
    network(old, new, report.section("Whole-network statistics, modularity, homophily, dyadic regression"))
    robustness(old, new, report.section("Robustness"))
    dominance(old, new, report.section("Dominance"))
    channels(old, new, report.section("Channel measures and communities"))
    audience(old, new, report.section("Audience"))
    events(old, new, report.section("Event impact"))
    vacancies(old, new, report.section("Vacancy analysis"))
    periods = periods_of(new)
    missing = [period for period in periods_of(old) if period not in periods]
    for period in periods:
        folder = f"data_{period}"
        if not (old / folder).is_dir():
            report.section(f"Period {period}").append("only in the new one")
            continue
        lines = report.section(f"Period {period}")
        network(old, new, lines, folder)
        robustness(old, new, lines, folder)
        dominance(old, new, lines, folder)
        channels(old, new, lines, folder)
    for period in missing:
        report.section(f"Period {period}").append("only in the old one")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("old", type=Path, help="the folder of the earlier export, e.g. exports/20260101-120000")
    parser.add_argument("new", type=Path, help="the folder of the later export")
    args = parser.parse_args(argv)
    for root in (args.old, args.new):
        if not (root / "summary.json").is_file():
            parser.error(f"{root} is not an export: it has no summary.json")
    report = compare(args.old, args.new)
    print(report.text())
    print(f"\n{report.differences} difference{'s' if report.differences != 1 else ''}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
