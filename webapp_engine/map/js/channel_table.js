import { build_year_nav } from './year_nav.js';
import { mini_hist } from './charts.js';
import { canonical_strategy_key, strategy_label } from './labels.js';
import { communityName, fetchJson, fetchJsonOrNull, isCompareDataDir, loadFailed, loadRecovered, periodDataDir, readTimeline, scopeLine, webUrl } from './utils.js';

// ── Column definitions ─────────────────────────────────────────────────────────
var BASE_KEYS = ["fans", "messages_count", "in_deg", "out_deg"];
var INFLUENCE_KEYS = { "pagerank": 1, "hits_hub": 1, "hits_authority": 1, "in_degree_centrality": 1, "out_degree_centrality": 1, "independent_amplifiers": 1, "effective_amplifiers": 1, "h_degree": 1 };
var STRUCTURAL_KEYS = { "burt_constraint": 1, "within_module_z": 1, "participation": 1, "participation_weighted": 1, "inside_share": 1, "inside_share_expected": 1, "inside_share_q": 1, "role_stability": 1, "role_leave_one_out": 1, "reciprocity": 1, "david_score": 1, "springrank": 1 };
var CONTENT_KEYS = { "content_originality": 1, "visual_originality": 1, "amplification_factor": 1, "diffusion_lag": 1, "uptake_lag": 1, "uptake_forwards": 1 };
var LINK_KEYS = { "link_share": 1, "distinct_sites": 1, "platform_diversity": 1, "monetisation_share": 1, "mainstream_share": 1, "alternative_share": 1 };
// Columns named as shares: written as percentages, like every share of the export pages.
var SHARE_KEYS = { "link_share": 1, "monetisation_share": 1, "mainstream_share": 1, "alternative_share": 1, "inside_share": 1, "inside_share_expected": 1 };
// Columns holding a q-value: written like every p and q of the export pages.
var P_KEYS = { "inside_share_q": 1 };
var POSITION_ORDER = ["in_deg", "out_deg", "fans", "messages_count"];
var POSITION_LABELS = { "in_deg": "In-strength", "out_deg": "Out-strength", "fans": "Subscribers", "messages_count": "Messages" };
var COL_TOOLTIPS = {
    "in_deg": "In-strength: summed raw weights of incoming ties (forwards + mentions received); higher → more heavily cited",
    "out_deg": "Out-strength: summed raw weights of outgoing ties (forwards + mentions made); higher → cites more heavily",
    "fans": "Number of subscribers when the channel was last collected",
    "messages_count": "Number of messages collected in the period analysed",
    "pagerank": "PageRank: steady-state visit probability in a random walk; higher → more central",
    "hits_hub": "HITS hub score: propensity to link to authoritative channels; high → important aggregator",
    "hits_authority": "HITS authority score: propensity to be cited by hub channels; high → important source",
    "in_degree_centrality": "Normalised in-degree centrality: the number of channels citing it, divided by n − 1",
    "out_degree_centrality": "Normalised out-degree centrality: the number of channels it cites, divided by n − 1",
    "independent_amplifiers": "Independent amplifiers: effective number of the channels citing it, counting as one any two that cite each other (Leinster & Cobbold 2012); from 1 → one milieu that reads itself, up to the effective amplifiers → nobody citing it reads another; no value for a channel nobody cites",
    "effective_amplifiers": "Effective amplifiers: effective number of the channels citing it, by their shares of its in-strength (inverse Simpson); one channel carrying nearly all the weight → about 1, ten citing alike → 10; no value for a channel nobody cites",
    "h_degree": "h-degree: largest h such that h channels each cited it at least h times (Zhao, Rousseau & Ye 2011); one heavy fan or many one-off mentions both give little",
    "burt_constraint": "Burt’s constraint: near 0 → structural-hole broker, 1 or more → embedded in a closed clique (a small closed neighbourhood can pass 1)",
    "within_module_z": "Within-module degree z-score (Guimerà & Amaral 2005): how much of a hub the channel is inside its own community; read it with the Module role column",
    "participation": "Participation coefficient (0–1, Guimerà & Amaral 2005): how evenly the channel's neighbours spread across communities, each neighbour counted once; 0 → all inside one community, → 1 → a cross-community bridge. The continuous score behind the connector roles of the Module role column",
    "participation_weighted": "Weighted participation coefficient (0–1): as Participation, but each neighbour counts its tie weight (both directions summed), so it follows the way ties are weighted — how evenly the channel's citation volume spreads across communities. It does not decide the Module role",
    "inside_share": "Inside share: share of the channel's neighbours that are in its own group (those holding no group left out). The plain figure the role names speak of; the participation coefficient is 0 whenever all the neighbours sit in one group, its own or another",
    "inside_share_expected": "Expected inside share: the share of the other labelled channels that hold the channel's label — what its inside share would be if it chose its neighbours without regard to the label. Only for a label group",
    "inside_share_q": "Inside share q: Benjamini–Hochberg q-value of the difference between the inside share and the expected one (labels permuted, the graph fixed; exact, two-sided). Low and above the expected → the channel cites its own label more than the composition gives; high → the two cannot be told apart, which for a channel with few neighbours is the rule",
    "role_stability": "Role stability (0–1): share of the method's other seeded fits under whose partition the channel has the role reported for it; below 0.75 → the role depends on which of the near-equal fits is reported. No value for a label group",
    "role_leave_one_out": "Role kept, one neighbour less (0–1): share of the channel's neighbours without which its role would be the same; 1 → the role survives the loss of any one tie, 0 → a channel with a single neighbour",
    "springrank": "SpringRank (dominance): the channel's position in the single order that best explains who depends on whom — each pair of channels with enough citations sets its two channels one step apart, the one the other depends on above (De Bacco et al. 2018); higher → its partners rely on it more than it relies on them; no value for channels with no pair of enough citations. From the Dominance analysis",
    "david_score": "David's score (dominance): sum of the channel's dyadic dominance proportions over its citation partners — each pair's citations split in proportion to the dependence each side places on the other, corrected for sparse dyads (de Vries et al. 2006); positive → its partners rely on it more than it relies on them, negative → dependent; no value for channels with no pair of enough citations. From the Dominance analysis",
    "reciprocity": "Reciprocity (0–1): share of the channel's ties that are returned, a mutual partner counting for two ties; 1 → every partner is a two-way alliance, 0 → purely one-way ties; no value for channels with no tie",
    "content_originality": "Content originality (0–1): share of messages that are not forwards",
    "visual_originality": "Visual originality (0–1): share of picture posts whose images are not copies of another channel's earlier post",
    "amplification_factor": "Amplification factor: forwards received from the studied channels per own post — the stored messages, deleted ones included, and the posts known only from the forwards made of them; empty when under half of the known posts are stored",
    "link_share": "Linking posts share: share of the channel's messages carrying at least one outbound web link (links to Telegram excluded). From the Outbound links analysis",
    "distinct_sites": "Distinct sites: number of different web sites the channel links to in the period",
    "platform_diversity": "Platform diversity: effective number of equally used link categories (Hill number of order 2 over the categorised links; 1 → all in one category). No value when no link is categorised",
    "monetisation_share": "Monetisation link share: share of the channel's links pointing to donation and shop sites; a lower bound while sites stay uncategorised",
    "mainstream_share": "Mainstream link share: share of the channel's links pointing to mainstream platforms — its exposure to mainstream moderation; a lower bound while sites stay uncategorised",
    "alternative_share": "Alternative link share: share of the channel's links pointing to alternative platforms; a lower bound while sites stay uncategorised",
    "diffusion_lag": "Diffusion lag (median hours): typical delay between original post and this channel's forward — median, not mean, because forwarding lags are heavy-tailed. Low → early adopter, high → late amplifier; no value for channels with no dated forwards.",
    "uptake_lag": "Uptake lag (median hours): typical delay between a post of this channel and the other channels' forwards of it — median, not mean, because the lags are heavy-tailed. Low → its posts are taken up at once; without a window, high → its old posts keep circulating. Each post is followed for the window in the column's name; no value for a channel none of whose posts was forwarded.",
    "uptake_forwards": "Forwards timed: how many forwards the uptake lag of the same window is the median of. Under about ten, read the lag as one or two observations, not as a habit of the channel's readers.",
    "sbm_confidence": "Assignment confidence (0–1): share of the block model's sampled fits that put the channel in the reported block; low → the channel's structural role is ambiguous",
    "assignment_stability": "Assignment stability (0–1): share of the method's other seeded fits that put the channel in the community reported for it; 1 → every fit agrees, below 0.75 → the method does not settle where the channel belongs. No value for a channel without a tie",
    "environment_depth": "Environment depth: citation steps from the studied channels — 0 for a studied channel, k for a channel of their environment reached k steps out, 1 for a channel that is only cited",
};

// Parameterised measures may be requested more than once, each producing a parameter-suffixed
// column key (e.g. "diffusion_lag_window_60", "within_module_z_basis_leiden_directed").
// canonicalKey strips that suffix back to the base so column grouping and tooltips still match;
// it mirrors network.measures._registry.canonical_measure_key. (Longest-first so the most specific
// base wins; these are the numeric measure keys that can carry a suffix. "sbm_confidence" and
// "assignment_stability" are not measures — they are companion columns of a community column — but
// their suffixed keys canonicalise the same way for tooltip lookup.)
var PARAM_BASE_KEYS = ["within_module_z", "participation_weighted", "participation", "inside_share_expected", "inside_share_q", "inside_share", "role_stability", "role_leave_one_out", "diffusion_lag", "uptake_lag", "uptake_forwards", "sbm_confidence", "assignment_stability"]
    .sort(function(a, b) { return b.length - a.length; });

function canonicalKey(key) {
    for (var i = 0; i < PARAM_BASE_KEYS.length; i++) {
        var base = PARAM_BASE_KEYS[i];
        if (key === base || key.indexOf(base + "_") === 0) return base;
    }
    return key;
}
// Trailing " (param=value)" of a measure label, for annotating the categorical role column that
// rides alongside a within_module_z* numeric column.
function labelAnnotation(label) {
    var i = label.indexOf(" (");
    return i !== -1 ? label.slice(i) : "";
}
// Categorical companion (the suffixed module_role node attribute) of a numeric role-measure
// column key; mirrors network.measures._registry.role_companions.
function roleCompanion(numericKey) {
    var base = canonicalKey(numericKey);
    var suffix = numericKey.slice(base.length);
    if (base === "within_module_z")
        return {
            roleKey: "module_role" + suffix,
            roleLabel: "Module role",
            tip: "Role of the channel within and across communities (Guimerà & Amaral 2005), read from its within-module z and its participation coefficient"
        };
    return null;
}

// ── Module-level state ─────────────────────────────────────────────────────────
var _dd = window.DATA_DIR || "data/";
var _current_year = "all";
// A compare page (data_2/) shows the full range only: it carries no timeline of its own.
var _base_dd = _dd;
var _no_timeline = isCompareDataDir(_dd);
var _tl_events = [];
var _ty = [];
var _all_years = []; // ordered year numbers, derived from _ty
var _cache = {};
var _loading = false;

// ── Per-channel timeline data (lazy, loaded on first expand) ───────────────────
var _yr_channels = {}; // year (int or "all") → { nodeId: nodeObj }
var _yr_channels_promise = null;

function _load_year_channels() {
    if (_yr_channels_promise) return _yr_channels_promise;
    // Seed "all" from the already-loaded full-range cache (free, no extra fetch).
    if (!_yr_channels["all"] && _cache["all"] && _cache["all"].channels) {
        var m = {};
        (_cache["all"].channels.nodes || []).forEach(function(n) { m[n.id] = n; });
        _yr_channels["all"] = m;
    }
    if (!_all_years.length) { _yr_channels_promise = Promise.resolve(); return _yr_channels_promise; }
    _yr_channels_promise = Promise.all(_all_years.map(function(yr) {
        if (_yr_channels[yr]) return Promise.resolve();
        return fetchJson(periodDataDir("data/", yr) + "channels.json")
            .then(function(d) {
                var m = {};
                (d.nodes || []).forEach(function(n) { m[n.id] = n; });
                _yr_channels[yr] = m;
            })
            .catch(function() { _yr_channels[yr] = {}; });
    }));
    return _yr_channels_promise;
}

// Columns that have no meaningful per-year data and are excluded from sparklines.
var _SPARK_SKIP = { fans: true };
// IDs of channels whose sparkline row is currently expanded (survives year switches).
var _open_nodes = {};
// The expansions started while the rows of the last render were drawn.
var _reexpand = [];
// Whether the columns of a windowed table have been widened for an expanded row since the last render: the
// expanded cells of every row are as wide as each other.
var _widened = false;

function _expand_row(btn, tr, node) {
    return _load_year_channels().then(function() {
        tr.querySelectorAll("td[data-col-key]").forEach(function(td) {
            var key = td.dataset.colKey;
            var all_node = _yr_channels["all"] && _yr_channels["all"][node.id];
            var all_val = all_node ? all_node[key] : null;
            var yr_vals = _all_years.map(function(yr) {
                var yn = _yr_channels[yr] && _yr_channels[yr][node.id];
                var v = yn ? yn[key] : null;
                return { year: yr, value: v != null ? String(v) : null };
            });
            var svg = mini_hist(all_val != null ? String(all_val) : null, yr_vals, _current_year, _all_years);
            td.innerHTML = "";
            var inner = document.createElement("span");
            inner.className = "spark-cell";
            if (svg) inner.appendChild(svg);
            var vspan = document.createElement("span");
            vspan.className = "spark-val";
            vspan.textContent = td.dataset.displayVal;
            inner.appendChild(vspan);
            td.appendChild(inner);
        });
        btn.classList.add("open");
        if (!_widened && tr.parentNode) {
            window.PulpitTables.keepWidths(tr);
            _widened = true;
        }
    });
}

function _toggle_row(btn, tr, node) {
    if (btn.classList.contains("open")) {
        tr.querySelectorAll("td[data-col-key]").forEach(function(td) {
            td.innerHTML = "";
            td.textContent = td.dataset.displayVal;
        });
        btn.classList.remove("open");
        delete _open_nodes[node.id];
        return;
    }
    _open_nodes[node.id] = true;
    _expand_row(btn, tr, node);
}

// ── Data fetching ──────────────────────────────────────────────────────────────
function _fetch_year(year) {
    if (_cache[year]) return Promise.resolve(_cache[year]);
    var dd = (year === "all") ? _base_dd : periodDataDir("data/", year);
    return Promise.all([
        fetchJson(dd + "channels.json"),
        fetchJson(dd + "communities.json"),
        fetchJsonOrNull(dd + "meta.json"),
    ]).then(function(res) {
        var d = { channels: res[0], communities: res[1], meta: res[2] };
        _cache[year] = d;
        return d;
    });
}

// ── Render ─────────────────────────────────────────────────────────────────────
function _render(d) {
    var channels = d.channels,
        communities = d.communities,
        meta = d.meta;
    var nodes = channels.nodes;
    var strategies = Object.keys(communities.strategies);
    // Categorical role columns (Module role), one per role-measure instance, derived from the
    // within_module_z* numeric columns so each carries its own community-basis annotation when a
    // role measure is requested more than once.
    var roleCols = [];
    (channels.measures || []).forEach(function(m) {
        var comp = roleCompanion(m[0]);
        if (comp) roleCols.push({ key: comp.roleKey, label: comp.roleLabel + labelAnnotation(m[1]), tip: comp.tip });
    });
    // SBM-family assignment-confidence companions (written by refine=MCMC on SBM or the
    // assortative SBM): one numeric column per instance whose nodes actually carry the suffixed
    // sbm_confidence_* attribute. Mirrors sbm_confidence_key / sbm_confidence_display_label in
    // network/community.py.
    // Assignment-stability companions: one numeric column per strategy whose nodes carry the
    // assignment_stability_<partition key> attribute (every best-of-N method). Mirrors
    // assignment_stability_key / assignment_stability_display_label in network/community.py.
    var stabilityCols = [];
    Object.keys(communities.strategies).forEach(function(s) {
        var key = "assignment_stability_" + s;
        if (!nodes.some(function(n) { return n[key] !== null && n[key] !== undefined; })) return;
        stabilityCols.push({ key: key, label: "Assignment stability: " + strategy_label(s) });
    });
    var confCols = [];
    Object.keys(communities.strategies).forEach(function(s) {
        var canon = canonical_strategy_key(s);
        if (canon !== "sbm" && canon !== "sbm_assortative") return;
        var key = "sbm_confidence" + s.slice(3);
        if (!nodes.some(function(n) { return n[key] !== null && n[key] !== undefined; })) return;
        var lbl = strategy_label(s);
        var i = lbl.indexOf(" (");
        var prefix = canon === "sbm_assortative" ? "Assortative SBM confidence" : "SBM confidence";
        confCols.push({ key: key, label: prefix + (i !== -1 ? lbl.slice(i) : "") });
    });

    // Preamble
    var preambleTarget = document.getElementById("channel-preamble");
    if (preambleTarget) {
        preambleTarget.innerHTML = "";
        if (meta) preambleTarget.appendChild(scopeLine(meta));
    }

    // Sort by in_deg descending
    nodes.sort(function(a, b) { return (b.in_deg || 0) - (a.in_deg || 0); });

    // Categorise extra measures
    var extraMeasures = (channels.measures || []).filter(function(m) { return BASE_KEYS.indexOf(m[0]) === -1; });
    var influenceCols = extraMeasures.filter(function(m) { return INFLUENCE_KEYS[canonicalKey(m[0])]; });
    var structuralCols = extraMeasures.filter(function(m) { return STRUCTURAL_KEYS[canonicalKey(m[0])]; });
    var contentCols = extraMeasures.filter(function(m) { return CONTENT_KEYS[canonicalKey(m[0])]; });
    var linkCols = extraMeasures.filter(function(m) { return LINK_KEYS[canonicalKey(m[0])]; });
    var otherCols = extraMeasures.filter(function(m) { var c = canonicalKey(m[0]); return !INFLUENCE_KEYS[c] && !STRUCTURAL_KEYS[c] && !CONTENT_KEYS[c] && !LINK_KEYS[c]; });

    var cols = [];
    POSITION_ORDER.forEach(function(key) { cols.push({ key: key, label: POSITION_LABELS[key], group: "network_position", isBase: true }); });
    influenceCols.forEach(function(m) { cols.push({ key: m[0], label: m[1], group: "influence", isBase: false }); });
    structuralCols.forEach(function(m) { cols.push({ key: m[0], label: m[1], group: "structural", isBase: false }); });
    contentCols.forEach(function(m) { cols.push({ key: m[0], label: m[1], group: "content", isBase: false }); });
    linkCols.forEach(function(m) { cols.push({ key: m[0], label: m[1], group: "links", isBase: false }); });
    otherCols.forEach(function(m) { cols.push({ key: m[0], label: m[1], group: "other", isBase: false }); });
    stabilityCols.forEach(function(c) { cols.push({ key: c.key, label: c.label, group: "assignment_stability", isBase: false }); });
    confCols.forEach(function(c) { cols.push({ key: c.key, label: c.label, group: "sbm_confidence", isBase: false }); });

    // Heatmap ranges
    var hmRanges = {};
    cols.forEach(function(col) {
        var mn = Infinity,
            mx = -Infinity,
            hasVal = false;
        nodes.forEach(function(n) {
            var v = n[col.key];
            if (v !== null && v !== undefined) {
                if (v < mn) mn = v;
                if (v > mx) mx = v;
                hasVal = true;
            }
        });
        if (hasVal) hmRanges[col.key] = [mn, mx];
    });

    // Mark first column of each group
    var seenGroups = {};
    cols.forEach(function(col) {
        if (!seenGroups[col.group]) {
            seenGroups[col.group] = true;
            col.groupStart = true;
        }
    });

    function colBg(col, val) {
        if (col.key === "burt_constraint") return divergingHeatmapBg(val, 0.5, 0, 1);
        var range = hmRanges[col.key];
        return range ? heatmapBg(val, range[0], range[1]) : "";
    }

    // One entry per column: its heading and, for a channel, the cell's text, what it sorts on and its tint.
    // The heading and the rows are both written from this list, and so is what the table is sorted and
    // filtered on when its rows are not all in the page (tables_sort.js).
    var has_spark = _all_years.length > 0;

    // Environment depth (0 = in target) is shown only when the export mixes depths — an
    // in-target-only export would carry a column of zeros.
    var has_env_depth = nodes.some(function(n) { return n.environment_depth !== null && n.environment_depth !== undefined && n.environment_depth !== 0; });

    var columns = [];

    function addColumn(label, thCls, tdCls, isGroupStart, tip, text, sort, more) {
        var column = { label: label, thCls: thCls, tdCls: tdCls, groupStart: isGroupStart, tip: tip, text: text, sort: sort };
        if (more) Object.keys(more).forEach(function(k) { column[k] = more[k]; });
        columns.push(column);
    }

    function noSort() { return ""; }
    addColumn("#", "number", "number", false, "Rank by in-strength", function(node, idx) { return String(idx + 1); }, function(node, idx) { return String(idx + 1); });
    addColumn("Channel", "", "", false, "", function(node) { return String(node.label || node.id); }, noSort, { name: true });
    if (has_env_depth) {
        var depthText = function(node) {
            var depth = node.environment_depth;
            return (depth === null || depth === undefined) ? "" : String(depth);
        };
        addColumn("Environment depth", "number", "number", false, COL_TOOLTIPS.environment_depth, function(node) { return depthText(node) || MISSING; }, depthText);
    }
    cols.forEach(function(col) {
        var canon = canonicalKey(col.key);
        addColumn(col.label, "number", "number", col.groupStart || false, COL_TOOLTIPS[canon] || "", function(node) {
            var val = node[col.key];
            return col.isBase ? fmtInt(val) : (SHARE_KEYS[canon] ? fmtShare(val) : (P_KEYS[canon] ? fmtP(val) : sigFig(val, 3)));
        }, function(node) {
            return numSortVal(node[col.key]);
        }, { bg: function(node) { return colBg(col, node[col.key]); }, sparkKey: has_spark && !_SPARK_SKIP[col.key] ? col.key : "" });
    });
    roleCols.forEach(function(rc, i) {
        addColumn(rc.label, "", "nowrap", i === 0, rc.tip, function(node) { return String(node[rc.key] || MISSING); }, function(node) { return String(node[rc.key] || ""); });
    });
    strategies.forEach(function(s, i) {
        addColumn(strategy_label(s), "", "nowrap", i === 0, "Community the channel falls in: " + strategy_label(s), function(node) {
            var comm = (node.communities || {})[s];
            return comm !== undefined && comm !== null ? String(communityName(comm)) : MISSING;
        }, noSort);
    });
    addColumn("Activity", "", "nowrap", true, "First and last month with collected messages", function(node) {
        var start = node.activity_start || "",
            end = node.activity_end || "";
        return start && end ? start + " – " + end : start || end || MISSING;
    }, function(node) { return String(node.activity_start || node.activity_end || ""); });

    // The text of every cell, one list per column, made when first asked for.
    var columnTexts = [];

    function textsOf(c) {
        if (!columnTexts[c]) columnTexts[c] = nodes.map(columns[c].text);
        return columnTexts[c];
    }

    // Clear and rebuild table
    var table = document.getElementById("channel-table");
    table.removeAttribute("data-sort-initialized");
    var thead = table.querySelector("thead");
    thead.innerHTML = "";
    var existingFoot = table.querySelector("tfoot");
    if (existingFoot) table.removeChild(existingFoot);

    // thead
    var htr = document.createElement("tr");
    columns.forEach(function(column) {
        var th = document.createElement("th");
        th.scope = "col";
        var c = column.thCls;
        if (column.groupStart) c = (c ? c + " " : "") + "col-group-start";
        if (c) th.className = c;
        th.textContent = column.label;
        if (column.tip) th.title = column.tip;
        htr.appendChild(th);
    });
    thead.appendChild(htr);

    // tbody: one row, built when the table asks for it — all of them at once for a table that is whole in
    // the page, the rows in view for a windowed one.
    _reexpand = [];
    _widened = false;

    function nameCell(tr, node) {
        var nameTd = document.createElement("td");
        var label = node.label || node.id;
        var link = null;
        if (webUrl(node.url)) {
            link = document.createElement("a");
            link.href = webUrl(node.url);
            link.target = "_blank";
            link.rel = "noopener noreferrer";
            link.textContent = label;
        }
        if (!has_spark) {
            if (link) nameTd.appendChild(link);
            else nameTd.textContent = label;
            return nameTd;
        }
        // Channel name cell — button inside when timeline is present
        nameTd.style.cssText = "white-space:nowrap";
        var nameWrap = document.createElement("span");
        nameWrap.className = "channel-name-wrap";
        nameWrap.appendChild(link || document.createTextNode(label));
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "channel-toggle";
        btn.title = "Charts by period";
        btn.setAttribute("aria-label", "Charts by period");
        btn.innerHTML = '<i class="bi bi-bar-chart-steps" aria-hidden="true"></i>';
        btn.addEventListener("click", function() { _toggle_row(btn, tr, node); });
        nameWrap.appendChild(btn);
        nameTd.appendChild(nameWrap);
        // A row that was open before this render (a period switch, or the row scrolled away and back).
        if (_open_nodes[node.id]) _reexpand.push(_expand_row(btn, tr, node));
        return nameTd;
    }

    function renderRow(idx) {
        var node = nodes[idx];
        var tr = document.createElement("tr");
        if (has_spark) tr.dataset.nodeId = node.id;
        columns.forEach(function(column, c) {
            if (column.name) {
                tr.appendChild(nameCell(tr, node));
                return;
            }
            var td = document.createElement("td");
            var cls = column.tdCls;
            if (column.groupStart) cls = (cls ? cls + " " : "") + "col-group-start";
            if (cls) td.className = cls;
            var display = textsOf(c)[idx];
            var sortVal = column.sort(node, idx);
            if (sortVal !== "") td.setAttribute("data-sort-value", sortVal);
            var bg = column.bg ? column.bg(node) : "";
            if (bg) td.setAttribute("style", bg);
            td.textContent = display;
            if (column.sparkKey) {
                td.dataset.colKey = column.sparkKey;
                td.dataset.displayVal = display;
            }
            tr.appendChild(td);
        });
        return tr;
    }

    window.PulpitTables.setRows(table, {
        count: nodes.length,
        renderRow: renderRow,
        cells: function(idx) { return columns.map(function(_column, c) { return textsOf(c)[idx]; }); },
        cellText: function(idx, c) { return textsOf(c)[idx]; },
        sortValue: function(idx, c) { return columns[c].sort(nodes[idx], idx); },
    });

    // tfoot — Mean ± SD per numeric column
    function colMeanSd(key) {
        var vals = nodes.map(function(n) { return n[key]; }).filter(function(v) { return v !== null && v !== undefined; });
        if (!vals.length) return MISSING;
        var mean = vals.reduce(function(a, b) { return a + b; }, 0) / vals.length;
        var sd = Math.sqrt(vals.reduce(function(a, b) { return a + (b - mean) * (b - mean); }, 0) / vals.length);
        if (P_KEYS[canonicalKey(key)]) return MISSING; // a mean of q-values says nothing
        if (SHARE_KEYS[canonicalKey(key)]) return fmtShare(mean) + " ± " + fmtShare(sd);
        return sigFig(mean, 3) + " ± " + sigFig(sd, 3);
    }
    var tfoot = document.createElement("tfoot");
    var ftr = document.createElement("tr");
    ftr.className = "tfoot-stats";

    function addFtd(display, cls, isGroupStart) {
        var td = document.createElement("td");
        var c = cls || "";
        if (isGroupStart) c = (c ? c + " " : "") + "col-group-start";
        if (c) td.className = c;
        td.textContent = display;
        ftr.appendChild(td);
    }
    addFtd("", "number", false);
    addFtd("Mean ± SD", "", false);
    if (has_env_depth) addFtd("", "number", false);
    cols.forEach(function(col) { addFtd(colMeanSd(col.key), "number", col.groupStart || false); });
    roleCols.forEach(function(rc, i) { addFtd("", "", i === 0); });
    var firstStratFoot = true;
    strategies.forEach(function() {
        addFtd("", "", firstStratFoot);
        firstStratFoot = false;
    });
    addFtd("", "", true);
    tfoot.appendChild(ftr);
    table.appendChild(tfoot);

    document.getElementById("channel-count").textContent =
        fmtInt(nodes.length) + " channel" + (nodes.length !== 1 ? "s" : "") + ".";
    initSortableTables();

    // The rows that were open before this render are expanded again as they are drawn (a period switch keeps
    // the sparklines alive): _switch_year waits for those of the rows drawn now before clearing _loading.
    return Promise.all(_reexpand);
}

// ── Year switching ─────────────────────────────────────────────────────────────
function _switch_year(year) {
    if (year === _current_year || _loading) return;
    var prev = _current_year;
    _current_year = year;
    _loading = true;
    build_year_nav(_ty, _current_year, _switch_year, _tl_events);
    _fetch_year(year).then(function(d) {
        loadRecovered();
        return _render(d);
    }).then(function() { _loading = false; }).catch(function(err) {
        // The table still shows the previous period: the selector goes back to it.
        _current_year = prev;
        _loading = false;
        build_year_nav(_ty, _current_year, _switch_year, _tl_events);
        loadFailed(err, "the channels of " + year);
    });
}

// ── Initial load ───────────────────────────────────────────────────────────────
Promise.all([
    fetchJson(_dd + "channels.json"),
    fetchJson(_dd + "communities.json"),
    fetchJsonOrNull(_dd + "meta.json"),
    fetchJsonOrNull(_base_dd + "timeline.json"),
]).then(function(results) {
    _cache[_current_year] = { channels: results[0], communities: results[1], meta: results[2] };
    var timeline = results[3];
    var _tl = readTimeline(_no_timeline ? null : timeline);
    _tl_events = _tl.events;
    _ty = _tl.periods.filter(function(y) { return y.has_channel_html; });
    _all_years = _ty.map(function(y) { return y.key; });
    _render(_cache[_current_year]);
    if (_ty.length) build_year_nav(_ty, _current_year, _switch_year, _tl_events);
}).catch(function(err) {
    loadFailed(err);
});
