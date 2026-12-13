from network.tokens import (
    TokenInstance,
    TokenParam,
    TokenSpec,
    base_keys_for,
    canonical_key,
    parse_tokens,
)

# Back-compat aliases: measures were the first user of the generic token machinery, so the
# ``Measure*`` names are kept as thin aliases of the shared ``Token*`` primitives.
MeasureParam = TokenParam
MeasureSpec = TokenSpec

VALID_MEASURES: frozenset[str] = frozenset(
    {
        "PAGERANK",
        "HITSHUB",
        "HITSAUTH",
        "INDEGCENTRALITY",
        "OUTDEGCENTRALITY",
        "BURTCONSTRAINT",
        "RECIPROCITY",
        "INDEPENDENTAMPLIFIERS",
        "HDEGREE",
        "AMPLIFICATION",
        "CONTENTORIGINALITY",
        "VISUALORIGINALITY",
        "DIFFUSIONLAG",
        "UPTAKELAG",
        "LOCALCLUSTERING",
        "MODULEROLE",
    }
)

ALL_MEASURES: list[str] = sorted(VALID_MEASURES)

# Node-attribute keys that are genuine centrality indices — the only measures for
# which a centralisation (score concentration around the max) is
# meaningful. Excludes audience/activity attributes (fans, messages_count), local
# coefficients (burt_constraint, local_clustering, reciprocity), the within-module
# role scores (within_module_z, participation — no star-based maximum), and
# behavioural metrics (amplification_factor, content_originality, visual_originality, diffusion_lag, uptake_lag). The
# weighted in/out
# *strength* columns (in_deg, out_deg) are also excluded: strength has no
# star-based theoretical maximum. The unweighted, normalised
# in_degree_centrality / out_degree_centrality, whose maximum is a star's, get
# Freeman's index; PageRank and HITS are read against the top score observed
# (community_stats._centralization).
CENTRALITY_MEASURE_KEYS: frozenset[str] = frozenset(
    {
        "pagerank",
        "hits_hub",
        "hits_authority",
        "in_degree_centrality",
        "out_degree_centrality",
    }
)

# Node-attribute keys that describe how a channel *behaves* (originate vs amplify,
# fast vs slow, narrow vs wide) plus its audience/activity volume — the feature set
# for the behavioural-equivalence matrix. Each is included only when actually computed. The uptake lag is not
# one of them: it times what the other channels do with a channel's posts, not what the channel does.
BEHAVIOURAL_MEASURE_KEYS: frozenset[str] = frozenset(
    {
        "amplification_factor",
        "content_originality",
        "visual_originality",
        "diffusion_lag",
        "fans",
        "messages_count",
    }
)

# The measures that say what a channel does, and the column each writes: the features of the behavioural
# equivalence matrix besides the two volumes (fans, messages_count), which every run computes. The matrix
# needs one of them at least (:func:`behavioural_matrix_error`).
BEHAVIOUR_MEASURES: dict[str, str] = {
    "AMPLIFICATION": "amplification_factor",
    "CONTENTORIGINALITY": "content_originality",
    "VISUALORIGINALITY": "visual_originality",
    "DIFFUSIONLAG": "diffusion_lag",
}


def behavioural_matrix_error(measure_names: "set[str] | frozenset[str]") -> str:
    """Why no behavioural equivalence matrix can be made of a run's measures (their tokens' names), or ``""``.

    Followers and message count are computed whatever the measures, so the matrix could always be filled: with
    none of :data:`BEHAVIOUR_MEASURES` beside them it would compare how large two channels are, under the name
    of how they behave. Asked for that way it is refused before anything is computed.
    """
    if measure_names & set(BEHAVIOUR_MEASURES):
        return ""
    return (
        f"it needs at least one measure of what a channel does ({', '.join(BEHAVIOUR_MEASURES)}): followers and "
        "message count alone would compare the channels' sizes"
    )


VALID_NETWORK_STAT_GROUPS: frozenset[str] = frozenset(
    {
        "SIZE",
        "PATHS",
        "COHESION",
        "COMPONENTS",
        "DEGCORRELATION",
        "CENTRALIZATION",
        "CONTENT",
        "HOMOPHILY",
        "SIGNIFICANCE",
    }
)
# SIGNIFICANCE (random-graph z / p of the other groups' statistics, minutes on a large graph) is never implied
# by ALL — like LEIDEN_TEMPORAL for the community strategies, it has to be named.
ALL_NETWORK_STAT_GROUPS: list[str] = sorted(VALID_NETWORK_STAT_GROUPS - {"SIGNIFICANCE"})

# Static community-strategy names offered as a measure "basis" (MODULEROLE). Must mirror
# community.VALID_STRATEGIES — a guard test enforces it. Kept here (rather than imported
# from network.community) so importing measures stays free of the heavy igraph/leidenalg deps.
# The dynamic ``LABELGROUP<id>`` metadata partitions are also valid bases but, being DB-keyed,
# are not enumerated here — the ``basis`` param is free-form (``str``) and validated against the
# actually-selected --community-strategies at compute time.
ALL_STRATEGIES: list[str] = [
    "LEIDEN",
    "LEIDEN_DIRECTED",
    "LEIDEN_CPM",
    "LEIDEN_TEMPORAL",
    "LOUVAIN",
    "KCORE",
    "SBM",
    "SBM_ASSORTATIVE",
    "CONSENSUS",
]

# Dispatch table: (settings key, progress label, apply function name)
# HITS and MODULEROLE (Guimerà-Amaral within-module role) are handled separately: the
# partition-based MODULEROLE needs a community basis, and both have non-standard signatures.
MEASURE_STEPS: list[tuple[str, str, str]] = [
    ("PAGERANK", "pagerank", "apply_pagerank"),
    ("INDEGCENTRALITY", "in-degree centrality", "apply_in_degree_centrality"),
    ("OUTDEGCENTRALITY", "out-degree centrality", "apply_out_degree_centrality"),
    ("BURTCONSTRAINT", "Burt's constraint", "apply_burt_constraint"),
    ("LOCALCLUSTERING", "local clustering", "apply_local_clustering"),
    ("RECIPROCITY", "reciprocity", "apply_reciprocity"),
    ("INDEPENDENTAMPLIFIERS", "independent amplifiers", "apply_independent_amplifiers"),
    ("HDEGREE", "h-degree", "apply_h_degree"),
]


# ── Parameterised measures & measure instances ────────────────────────────────
#
# A handful of measures take tunable parameters and may therefore be requested *more than once*
# with different settings (e.g. DIFFUSIONLAG(window=30) alongside DIFFUSIONLAG(window=90)). The
# rest are drop-once. The generic machinery in ``network.tokens`` turns the comma-separated
# ``--measures`` value into an ordered list of MeasureInstance objects, each carrying its own
# resolved parameters; every instance maps to a distinct, parameter-suffixed set of
# node-attribute keys so two instances of the same measure never overwrite each other's column.


def _basis_param(default: str) -> MeasureParam:
    return MeasureParam(
        "basis",
        "str",
        default,
        # UI hint only (str is not enum-validated); LABELGROUP<id> also valid. KCORE is no module basis: its
        # k-shells are nested connectivity layers (the command rejects it).
        choices=tuple(s for s in ALL_STRATEGIES if s != "KCORE"),
        label="Community basis",
        help="Community partition the measure is read against (a strategy name or LABELGROUP<id>); "
        "must also be in --community-strategies. Auto picks the first cohesive partition (LEIDEN_DIRECTED, "
        "LEIDEN, LOUVAIN, SBM_ASSORTATIVE, CONSENSUS, LEIDEN_CPM, LEIDEN_TEMPORAL), then a label group.",
    )


# The parameterised measures, in canonical display order. Everything else is drop-once.
PARAMETERISED_MEASURES: dict[str, MeasureSpec] = {
    "DIFFUSIONLAG": MeasureSpec(
        "DIFFUSIONLAG",
        "Diffusion Lag",
        params=(
            MeasureParam(
                "window",
                "int",
                30,
                minimum=0,
                label="Window (days)",
                help="Reaction window in days; 0 disables the window.",
            ),
        ),
        primary_keys=("diffusion_lag",),
    ),
    "UPTAKELAG": MeasureSpec(
        "UPTAKELAG",
        "Uptake Lag",
        params=(
            MeasureParam(
                "window",
                "int",
                30,
                minimum=0,
                label="Window (days)",
                help="Days a post is followed for; 0 follows every post without limit.",
            ),
        ),
        primary_keys=("uptake_lag", "uptake_forwards"),
    ),
    "MODULEROLE": MeasureSpec(
        "MODULEROLE",
        "Module Role",
        params=(_basis_param(""),),
        primary_keys=(
            "within_module_z",
            "participation",
            "participation_weighted",
            "inside_share",
            "inside_share_expected",
            "inside_share_q",
            "role_stability",
            "role_leave_one_out",
        ),
        aux_keys=("module_role",),
    ),
}

# Base node-attribute keys owned by a parameterised measure (primary + aux), longest first so
# canonical_measure_key strips the most specific base before a shorter prefix can match.
_PARAM_BASE_KEYS: tuple[str, ...] = base_keys_for(PARAMETERISED_MEASURES)


class MeasureInstance(TokenInstance):
    """One requested measure with its resolved parameters.

    Thin :class:`~network.tokens.TokenInstance` subclass that keeps the ``measure`` accessor used
    throughout the pipeline and resolves its :class:`MeasureSpec` from ``PARAMETERISED_MEASURES``.
    """

    @property
    def measure(self) -> str:
        return self.name

    @property
    def spec(self) -> "MeasureSpec | None":
        return PARAMETERISED_MEASURES.get(self.name)


KNOWN_MEASURE_TOKENS: frozenset[str] = VALID_MEASURES


def parse_measures(
    tokens: list[str],
    *,
    defaults: dict[str, dict[str, object]] | None = None,
) -> list[MeasureInstance]:
    """Parse ``--measures`` tokens into an ordered, de-duplicated list of MeasureInstance.

    ``ALL`` expands to every measure with default parameters. ``defaults`` supplies per-measure
    parameter overrides for omitted values (the command passes the global ``--diffusion-window``
    so a bare ``DIFFUSIONLAG`` or ``UPTAKELAG`` uses it).

    Raises ``ValueError`` on an unknown measure, an unknown/ill-typed/out-of-range parameter,
    parameters on a drop-once measure, a repeated drop-once measure, or two instances of the same
    measure with identical parameters.
    """
    return parse_tokens(
        tokens,
        registry=PARAMETERISED_MEASURES,
        known_tokens=KNOWN_MEASURE_TOKENS,
        all_tokens=ALL_MEASURES,
        instance_cls=MeasureInstance,
        defaults=defaults,
        noun="measure",
    )


def canonical_measure_key(key: str) -> str:
    """Strip a parameter suffix back to the base measure key (``within_module_z_basis_leiden``
    → ``within_module_z``). Non-parameterised keys are returned unchanged."""
    return canonical_key(key, _PARAM_BASE_KEYS)


def role_companions(primary_key: str) -> "dict | None":
    """Categorical companion columns for a role-measure's numeric key (suffix-aware).

    Given ``within_module_z[...suffix]``, return the matching ``module_role`` key carrying the
    *same* suffix, so each instance's companion is disambiguated alongside its numeric column.
    Returns ``None`` for any other key.
    """
    base = canonical_measure_key(primary_key)
    suffix = primary_key[len(base) :]
    if base == "within_module_z":
        return {"role_key": "module_role" + suffix, "role_label": "Module role", "count_keys": [], "count_labels": []}
    return None
