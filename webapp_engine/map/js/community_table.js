import { build_year_nav } from './year_nav.js';
import { communityName, fetchJson, fetchJsonOrNull, isCompareDataDir, loadFailed, loadRecovered, periodDataDir, readTimeline, scopeLine, webUrl } from './utils.js';
import { strategy_label as _strat_label, canonical_strategy_key } from './labels.js';
import { build_community_alluvial, build_strategy_intersection_sankey } from './community_alluvial.js';
import { render_partition_comparison } from './partition_comparison.js';

// Mirrors network.community.UNDIRECTED_BASIS_STRATEGIES — strategies optimised on the undirected
// W+Wᵀ projection, whose modularity (and per-community contributions) community_stats.py computes
// with the undirected null model rather than the directed Leicht & Newman one.
var UNDIRECTED_BASIS_STRATEGIES = ['leiden', 'leiden_cpm', 'leiden_temporal', 'louvain', 'kcore',
    'sbm_assortative', 'consensus',
    // labelpropagation was removed in v0.27; kept so pre-0.27 exports rebuilt with fresh
    // map assets still report their modularity against the projection it was computed on.
    'labelpropagation'
];

// ── Hungarian matching (column ordering for cross-tabs) ─────────────────────────
function _hungarianMaxAssign(mat) {
    var nR = mat.length;
    if (!nR) return [];
    var nC = mat[0] ? mat[0].length : 0;
    if (!nC) return new Array(nR).fill(-1);
    var n = Math.max(nR, nC);
    var INF = 1e15;
    var u = new Array(n + 1).fill(0);
    var v = new Array(n + 1).fill(0);
    var p = new Array(n + 1).fill(0);
    var way = new Array(n + 1).fill(0);

    function getCost(i, j) {
        return (i < nR && j < nC && mat[i][j] != null) ? -mat[i][j] : 0;
    }
    for (var row = 1; row <= n; row++) {
        p[0] = row;
        var j0 = 0;
        var minVal = new Array(n + 1).fill(INF);
        var used = new Array(n + 1).fill(false);
        do {
            used[j0] = true;
            var i0 = p[j0],
                delta = INF,
                j1 = 0;
            for (var j = 1; j <= n; j++) {
                if (!used[j]) {
                    var cur = getCost(i0 - 1, j - 1) - u[i0] - v[j];
                    if (cur < minVal[j]) {
                        minVal[j] = cur;
                        way[j] = j0;
                    }
                    if (minVal[j] < delta) {
                        delta = minVal[j];
                        j1 = j;
                    }
                }
            }
            for (var jj = 0; jj <= n; jj++) {
                if (used[jj]) {
                    u[p[jj]] += delta;
                    v[jj] -= delta;
                } else { minVal[jj] -= delta; }
            }
            j0 = j1;
        } while (p[j0] !== 0);
        do {
            var jPrev = way[j0];
            p[j0] = p[jPrev];
            j0 = jPrev;
        } while (j0);
    }
    var ans = new Array(nR).fill(-1);
    for (var k = 1; k <= n; k++) {
        if (p[k] >= 1 && p[k] <= nR && k <= nC) ans[p[k] - 1] = k - 1;
    }
    return ans;
}

function _hungarianColPerm(matrix, nCols) {
    var assign = _hungarianMaxAssign(matrix);
    var used = new Array(nCols).fill(false);
    var perm = [];
    assign.forEach(function(j) {
        if (j >= 0 && j < nCols && !used[j]) {
            perm.push(j);
            used[j] = true;
        }
    });
    for (var j = 0; j < nCols; j++) { if (!used[j]) perm.push(j); }
    return perm;
}

// ── Module-level state ─────────────────────────────────────────────────────────
var _dd = window.DATA_DIR || "data/";
var _current_year = "all";
// A compare page (data_2/) shows the full range only: it carries no timeline of its own.
var _base_dd = _dd;
var _no_timeline = isCompareDataDir(_dd);
var _tl_events = [];
var _tl_overlapping = false;
var _ty = [];
var _cache = {};
var _loading = false;
// All timeline years' communities.json, [{year, data}] ascending — backs the per-strategy
// community-flow alluvials, which need every year at once (the per-year/All views load one year).
var _yearComms = null;
var _yearCommsLoading = false;
// Alluvial sections currently mounted (strategyKey -> element), so a window resize can re-fit them to
// the new page width without rebuilding the whole table (which would reset sorting and expanded panels).
var _alluvialEls = {};
var _resizeTimer = null;
// Redraw closure for the standalone strategy-intersection Sankey at the foot of the page (set once it
// is built), so a window resize can re-fit it to the new page width.
var _redrawStrategySankey = null;
// Per-year network_metrics.json cache (backs the Partition comparison matrices, which live in that
// file alongside the whole-network stats).
var _nmCache = {};
// Full-range channels.json nodes keyed by id (the union of every year's channels), loaded once at
// init. Enriches the alluvial/Sankey click-to-list channel cards (avatar, org, message/fan counts,
// activity span). Empty until loaded; the cards fall back to the ribbon's own {label, url}.
var _nodeById = {};

// ── Data fetching ──────────────────────────────────────────────────────────────
function _fetch_year(year) {
    if (_cache[year]) return Promise.resolve(_cache[year]);
    var dd = (year === "all") ? _base_dd : periodDataDir("data/", year);
    return Promise.all([
        fetchJson(dd + "communities.json"),
        fetchJsonOrNull(dd + "meta.json"),
    ]).then(function(res) {
        var d = { data: res[0], meta: res[1] };
        _cache[year] = d;
        return d;
    });
}

// Load every timeline year's communities.json once, then (if the full-range view is showing) re-render
// so the alluvials appear. No-op without a ≥2-year timeline.
function _load_year_comms() {
    if (_yearComms || _yearCommsLoading || _ty.length < 2) return;
    _yearCommsLoading = true;
    // Timeline order (the server writes the periods chronologically); `year` carries the column label.
    Promise.all(_ty.map(function(p) {
        return fetchJson(periodDataDir("data/", p.key) + "communities.json")
            .then(function(d) { return { year: p.label, key: p.key, data: d }; })
            .catch(function() { return null; });
    })).then(function(list) {
        _yearComms = list.filter(Boolean);
        _yearCommsLoading = false;
        if (_current_year === "all" && _cache["all"]) _render(_cache["all"]);
    });
}

// Re-fit the mounted alluvials to the current page width (after a window resize). Only the SVGs are
// rebuilt — the tables, their sort order, and any expanded panels are left untouched.
function _refit_alluvials() {
    if (_current_year !== "all" || !_yearComms) return;
    var container = document.getElementById("community-tables");
    if (!container) return;
    Object.keys(_alluvialEls).forEach(function(sk) {
        var old = _alluvialEls[sk];
        if (!old || !old.parentNode) return;
        // Carry an open channel-list panel across the rebuild by re-selecting the same ribbon, so a
        // resize no longer silently closes it (honouring this function's "expanded panels untouched").
        var openKey = old.alluvialSelectedKey ? old.alluvialSelectedKey() : null;
        var fresh = build_community_alluvial(sk, _yearComms, container.clientWidth, _nodeById, openKey, _tl_overlapping);
        if (fresh) {
            old.replaceWith(fresh);
            _alluvialEls[sk] = fresh;
        }
    });
}

window.addEventListener("resize", function() {
    if (_resizeTimer) clearTimeout(_resizeTimer);
    _resizeTimer = setTimeout(function() {
        _refit_alluvials();
        if (_redrawStrategySankey) _redrawStrategySankey();
    }, 200);
});

// ── Partition comparison (ARI / AMI / NMI / VI matrices, with a year selector) ───
// Loads the partition_comparison block from network_metrics.json for the chosen year ("all" = the
// full-range partition). Each timeline year has its own network_metrics.json, so the selector simply
// swaps which one is rendered.
function _fetch_network_metrics(year) {
    if (year in _nmCache) return Promise.resolve(_nmCache[year]);
    var dd = (year === "all") ? _base_dd : periodDataDir("data/", year);
    return fetchJsonOrNull(dd + "network_metrics.json").then(function(d) { _nmCache[year] = d; return d; });
}

function _build_partition_comparison_section() {
    var section = document.getElementById("partition-comparison");
    if (!section) return;
    _fetch_network_metrics("all").then(function(nm) {
        var pc = nm && nm.partition_comparison;
        if (!pc || !pc.strategies || pc.strategies.length < 2) return; // nothing comparable → stay empty
        section.innerHTML = "";

        var h2 = document.createElement("h2");
        h2.textContent = "Partition comparison";
        section.appendChild(h2);
        var intro = document.createElement("p");
        intro.className = "text-muted small mb-3";
        intro.textContent = "Agreement between every pair of grouping methods and label groups, under four standard " +
            "indices for comparing partitions. Each pair is scored on the channels both partitions assign. Read a " +
            "label group's row against the algorithmic methods to see how closely the analyst's grouping matches the " +
            "structural communities.";
        section.appendChild(intro);

        var body = document.createElement("div");
        body.id = "partition-comparison-body";

        if (_ty.length) {
            var controls = document.createElement("div");
            controls.className = "d-flex flex-wrap align-items-end gap-3 mb-3";
            var wrap = document.createElement("div");
            var lbl = document.createElement("label");
            lbl.className = "form-label mb-1 d-block fw-semibold small";
            var selYear = document.createElement("select");
            selYear.className = "form-select form-select-sm";
            selYear.style.width = "auto";
            selYear.id = "partition-comparison-year";
            lbl.htmlFor = selYear.id;
            lbl.textContent = "Period";
            [{ value: "all", label: "All periods" }].concat(
                _ty.map(function(y) { return { value: y.key, label: y.label }; })
            ).forEach(function(o) { selYear.appendChild(new Option(o.label, o.value)); });
            wrap.appendChild(lbl);
            wrap.appendChild(selYear);
            controls.appendChild(wrap);
            section.appendChild(controls);
            selYear.addEventListener("change", function() {
                var year = selYear.value;
                _fetch_network_metrics(year).then(function(d) {
                    if (String(selYear.value) !== String(year)) return; // superseded by a newer selection
                    render_partition_comparison(body, d && d.partition_comparison);
                });
            });
        }

        section.appendChild(body);
        render_partition_comparison(body, pc); // initial view = all years (already fetched)
    });
}

// ── Strategy-intersection Sankey (standalone widget at the foot of the page) ─────
// Pick any two strategies and a year (or all years); ribbons show how many channels each pair of
// communities shares. It owns its controls and year selector — independent of the table year nav —
// and persists across table re-renders. Needs the strategy keys (any snapshot has the same set).
function _build_strategy_sankey_section(stratKeys) {
    var section = document.getElementById("strategy-sankey");
    if (!section || stratKeys.length < 2) return;
    section.innerHTML = "";

    var h2 = document.createElement("h2");
    h2.textContent = "Community intersection";
    section.appendChild(h2);
    var intro = document.createElement("p");
    intro.className = "text-muted small mb-3";
    intro.textContent = "Pick two strategies and a period to see how their communities overlap: each ribbon's " +
        "thickness is the number of channels shared by a community on the left and a community on the right. " +
        "Click a ribbon to list those channels beneath the diagram.";
    section.appendChild(intro);

    var controls = document.createElement("div");
    controls.className = "d-flex flex-wrap align-items-end gap-3 mb-3";

    function makeSelect(idSuffix, labelText, options, selectedValue) {
        var wrap = document.createElement("div");
        var lbl = document.createElement("label");
        lbl.className = "form-label mb-1 d-block fw-semibold small";
        var sel = document.createElement("select");
        sel.className = "form-select form-select-sm";
        sel.style.width = "auto";
        sel.id = "strategy-sankey-" + idSuffix;
        lbl.htmlFor = sel.id;
        lbl.textContent = labelText;
        options.forEach(function(o) { sel.appendChild(new Option(o.label, o.value)); });
        if (selectedValue != null) sel.value = selectedValue;
        wrap.appendChild(lbl);
        wrap.appendChild(sel);
        controls.appendChild(wrap);
        return sel;
    }

    var stratOptions = stratKeys.map(function(k) { return { value: k, label: _strat_label(k) }; });
    var yearOptions = [{ value: "all", label: "All periods" }].concat(
        _ty.map(function(y) { return { value: y.key, label: y.label }; })
    );
    var selA = makeSelect("a", "Strategy A", stratOptions, stratKeys[0]);
    var selB = makeSelect("b", "Strategy B", stratOptions, stratKeys[1]);
    var selYear = makeSelect("year", "Period", yearOptions, "all");
    section.appendChild(controls);

    var diagram = document.createElement("div");
    diagram.id = "strategy-sankey-diagram";
    section.appendChild(diagram);

    function setMessage(text) {
        diagram.innerHTML = "";
        var msg = document.createElement("p");
        msg.className = "text-muted";
        msg.textContent = text;
        diagram.appendChild(msg);
    }
    var _sankeyReq = 0;

    function redraw() {
        var a = selA.value,
            b = selB.value;
        var year = selYear.value;
        var myReq = ++_sankeyReq;
        _fetch_year(year).then(function(d) {
            if (myReq !== _sankeyReq) return; // a newer redraw (year/strategy change or resize) superseded this
            var fig = build_strategy_intersection_sankey(d.data, a, b, _strat_label(a), _strat_label(b), diagram.clientWidth, _nodeById);
            if (fig) {
                diagram.innerHTML = "";
                diagram.appendChild(fig);
            } else setMessage("One of the selected strategies assigned no channels for this selection.");
        }).catch(function() {
            if (myReq !== _sankeyReq) return;
            setMessage("Failed to load data for the selected period.");
        });
    }
    selA.addEventListener("change", redraw);
    selB.addEventListener("change", redraw);
    selYear.addEventListener("change", redraw);
    _redrawStrategySankey = redraw;
    redraw();
}

// What a method's groups are called: the stochastic block model's are blocks, channels that cite and are
// cited alike, which need not be cohesive (mirrors network.community.group_noun).
function _groupNoun(strategyKey, count) {
    var block = canonical_strategy_key(strategyKey) === "sbm";
    return count === 1 ? (block ? "block" : "community") : (block ? "blocks" : "communities");
}

// The group a detection method puts its channels without a tie in is not a community: it is named for what
// it is, and left out of the count.
function _groupName(row) {
    return row.single ? "Single channels" : (row.residual ? "Without ties" : communityName(row.label));
}

// The channels a detection method leaves alone, each attached to no group: a folded list under the table, with
// the ties that fell short. Under a density criterion such as CPM's these are mostly channels that are cited
// and cite nobody, whose ties weigh too little to qualify.
function _buildSingleChannels(singleRows) {
    var details = document.createElement("details");
    details.className = "community-channels mt-2 mb-4";
    var summary = document.createElement("summary");
    summary.className = "text-muted small";
    summary.textContent = "Single channels (" + fmtInt(singleRows.length) + ")";
    details.appendChild(summary);
    var note = document.createElement("p");
    note.className = "text-muted small mt-2 mb-2";
    note.textContent = "Channels the method leaves alone: it attaches them to no group, so they are not communities and are " +
        "not counted as such. Ties received: from how many channels each is cited; ties sent: how many it cites.";
    details.appendChild(note);
    var wrap = document.createElement("div");
    wrap.className = "table-responsive";
    var table = document.createElement("table");
    table.className = "table table-sm table-fit sortable";
    var thead = document.createElement("thead");
    var htr = document.createElement("tr");
    [
        ["Channel", ""],
        ["Ties received", "number"],
        ["Ties sent", "number"]
    ].forEach(function(col) {
        var th = document.createElement("th");
        th.scope = "col";
        if (col[1]) th.className = col[1];
        th.textContent = col[0];
        htr.appendChild(th);
    });
    thead.appendChild(htr);
    table.appendChild(thead);
    var tbody = document.createElement("tbody");
    singleRows.slice().sort(function(a, b) {
        return (b.metrics.ties_received || 0) - (a.metrics.ties_received || 0);
    }).forEach(function(row) {
        var ch = (row.channels || [])[0] || {};
        var tr = document.createElement("tr");
        var nameTd = document.createElement("td");
        if (webUrl(ch.url)) {
            var link = document.createElement("a");
            link.href = webUrl(ch.url);
            link.target = "_blank";
            link.rel = "noopener noreferrer";
            link.textContent = ch.label || "";
            nameTd.appendChild(link);
        } else {
            nameTd.textContent = ch.label || "";
        }
        tr.appendChild(nameTd);
        ["ties_received", "ties_sent"].forEach(function(key) {
            var td = document.createElement("td");
            td.className = "number";
            td.textContent = fmtInt(row.metrics[key]);
            tr.appendChild(td);
        });
        tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    wrap.appendChild(table);
    details.appendChild(wrap);
    return details;
}

// Who cites whom between the groups of a method, against chance (communities.json "flows": labels, observed
// ties, ties expected from the channels' degrees). Drawn for the block model, whose blocks are read this way.
function _buildFlowMatrix(flows, rowsByLabel) {
    var details = document.createElement("details");
    details.className = "community-channels mt-2 mb-4";
    var summary = document.createElement("summary");
    summary.className = "text-muted small";
    summary.textContent = "Who cites whom between blocks";
    details.appendChild(summary);
    var note = document.createElement("p");
    note.className = "text-muted small mt-2 mb-2";
    note.textContent = "Each cell: ties from the row's block to the column's, divided by the ties their channels' in- and " +
        "out-degrees give by chance. Above 1 the row cites the column more than chance, below 1 less; the diagonal is a " +
        "block's cohesion. A dot: no tie, and chance gives less than one. Hover for the counts. No test goes with " +
        "these figures: the blocks were found on the same ties.";
    details.appendChild(note);
    var wrap = document.createElement("div");
    wrap.className = "table-responsive";
    var table = document.createElement("table");
    table.className = "table table-sm table-fit";
    var thead = document.createElement("thead");
    var htr = document.createElement("tr");
    var corner = document.createElement("th");
    corner.scope = "col";
    corner.textContent = "From \\ to";
    htr.appendChild(corner);

    function swatched(el, label) {
        var row = rowsByLabel[label];
        if (row) {
            var swatch = document.createElement("span");
            swatch.className = "color-swatch color-swatch--sm";
            swatch.style.background = row.hex_color;
            swatch.setAttribute("aria-hidden", "true");
            el.appendChild(swatch);
        }
        el.appendChild(document.createTextNode(communityName(label)));
    }
    flows.labels.forEach(function(label) {
        var th = document.createElement("th");
        th.scope = "col";
        th.className = "number";
        swatched(th, label);
        htr.appendChild(th);
    });
    thead.appendChild(htr);
    table.appendChild(thead);
    var tbody = document.createElement("tbody");
    flows.labels.forEach(function(label, i) {
        var tr = document.createElement("tr");
        var th = document.createElement("th");
        th.scope = "row";
        th.className = "nowrap";
        swatched(th, label);
        tr.appendChild(th);
        flows.labels.forEach(function(other, j) {
            var observed = flows.observed[i][j],
                expected = flows.expected[i][j];
            var td = document.createElement("td");
            td.className = "number";
            td.title = "Block " + communityName(label) + " → block " + communityName(other) + ": " + fmtInt(observed) +
                (observed === 1 ? " tie" : " ties") + ", " + sigFig(expected, 3) + " by chance";
            if (!observed && expected < 1) {
                td.textContent = "·";
            } else {
                var ratio = expected > 0 ? observed / expected : null;
                td.textContent = isNil(ratio) ? MISSING : sigFig(ratio, 2);
                // Tinted on a log scale, eight times chance or an eighth of it and beyond at full strength.
                if (!isNil(ratio)) {
                    td.setAttribute("style", divergingHeatmapBg(Math.log2(Math.max(ratio, 0.125)), 0, -3, 3));
                }
            }
            tr.appendChild(td);
        });
        tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    wrap.appendChild(table);
    details.appendChild(wrap);
    return details;
}

// What the seeded fits of a method say about the partition it reports (communities.json "fit",
// the summary.json community_fits entry): how many channels the fits settle, and whether two halves
// of the fits would have reported the same partition.
function _fitNote(fit) {
    if (!fit || !fit.runs || isNil(fit.settled)) return "";
    var text = " Reported: the best of " + fmtInt(fit.runs) + " seeded fits; " + fmtInt(fit.settled) + " of " +
        fmtInt(fit.compared) + " channels with a tie are settled (at least " + fmtShare(fit.settled_at, 0) +
        " of the other fits put them in the same community).";
    if (!isNil(fit.split_half)) {
        text += " Two halves of the fits agree on the best partition at ARI " + fmtFixed(fit.split_half, 2) +
            (isNil(fit.split_half_settled) ? "" : " (" + fmtFixed(fit.split_half_settled, 2) + " over the settled channels)") + ".";
    }
    // A block model: the other fits the model does not rule out against the reported one.
    if (!isNil(fit.within_reach)) {
        text += " " + fmtInt(fit.within_reach) + " of the other fits come within " + fmtFixed(fit.reach_nats, 1) +
            " nats of the reported one" + (isNil(fit.stability_within_reach) ?
                ": it stands alone, and more fits could find a shorter description." :
                " and agree with it at ARI " + fmtFixed(fit.stability_within_reach, 2) +
                "; the fits that stopped further say where the search stops, not where the channels belong.");
    }
    if (fit.assortative === false) {
        text += " Not communities here: the groups hold fewer ties inside than their degrees give (modularity " +
            fmtFixed(fit.modularity_fitted, 3) + " on the graph fitted). The shortest description divides the channels that cite from those that are cited.";
    } else if (fit.groups_not_cohesive) {
        text += " " + fmtInt(fit.groups_not_cohesive) + " of its " + fmtInt(fit.groups_compared) +
            " groups of two channels or more hold no more ties inside than their degrees give, on the undirected ties of the graph fitted (the Cohesion column, read on directed ties, may differ): not communities.";
    }
    return text;
}

// ── Render ─────────────────────────────────────────────────────────────────────
function _render(d) {
    var data = d.data,
        meta = d.meta;
    var container = document.getElementById("community-tables");
    container.innerHTML = "";
    _alluvialEls = {};
    var strategies = Object.keys(data.strategies);

    // Preamble
    if (meta) {
        container.appendChild(scopeLine(meta, [meta.community_backbone_alpha ?
            "Community detection ran on the disparity-filter backbone (α = " + meta.community_backbone_alpha +
            "): modularity is reported against that backbone, every other figure describes the full network." : ""
        ]));
    }

    strategies.forEach(function(strategyKey) {
        var stratData = data.strategies[strategyKey];
        // A channel a detection method leaves alone in its group is attached to no group: such rows are listed
        // together under the table, and the table holds the communities.
        var singleRows = stratData.rows.filter(function(r) { return r.single; });
        var rows = stratData.rows.filter(function(r) { return !r.single; });

        rows.sort(function(a, b) { return (b.node_count || 0) - (a.node_count || 0); });

        rows.forEach(function(r) {
            var total = r.metrics.external_edges + 2 * r.metrics.internal_edges;
            r._ext_frac = total > 0 ? r.metrics.external_edges / total : 0;
        });

        var hmKeys = ["node_count", "internal_edges", "external_edges", "ei_index", "_ext_frac", "density",
            "reciprocity", "avg_clustering", "avg_path_length", "diameter", "modularity_contribution", "stability"
        ];
        var hmRanges = {};
        hmKeys.forEach(function(key) {
            var mn = Infinity,
                mx = -Infinity,
                hasVal = false;
            rows.forEach(function(r) {
                var v = key === "node_count" ? r.node_count : key === "_ext_frac" ? r._ext_frac : r.metrics[key];
                if (v !== null && v !== undefined) {
                    if (v < mn) mn = v;
                    if (v > mx) mx = v;
                    hasVal = true;
                }
            });
            if (hasVal) hmRanges[key] = [mn, mx];
        });

        var hasMod = rows.some(function(r) {
            return r.metrics && r.metrics.modularity_contribution !== null && r.metrics.modularity_contribution !== undefined;
        });

        var COL_DEFS = [
            { key: null, label: _groupNoun(strategyKey, 1) === "block" ? "Block" : "Community", cls: "", fmt: null, tip: "The group and its colour on the map" },
            { key: "node_count", label: "Channels", cls: "number", fmt: "int", tip: "Number of channels in this community" },
            { key: "internal_edges", label: "Internal ties", cls: "number", fmt: "int", tip: "Directed ties between channels of this community" },
            { key: "external_edges", label: "External ties", cls: "number", fmt: "int", tip: "Ties crossing the community's boundary, in either direction" },
            { key: "ei_index", label: "E-I index (−1 to 1)", cls: "number", fmt: "sig3", tip: "Krackhardt & Stern (1988): (external − internal) / (external + internal). −1 = no external ties; +1 = no internal ties" },
            { key: "_ext_frac", label: "External share", cls: "number", fmt: "share", tip: "Share of the community's ties that cross its boundary; 0% = closed, 100% = no internal tie" },
            { key: "cohesion", label: "Cohesion (× chance)", cls: "number", fmt: "sig3", tip: "Ties inside the group divided by the ties inside that its channels' in- and out-degrees give by chance. Above 1 = more tied within than chance makes it; at or below 1 = not a cohesive group, whatever the method calls it" },
            { key: "citation_balance", label: "Citation balance (−1 to 1)", cls: "number", fmt: "sig3", tip: "(Ties received from other groups − ties sent to them) / their sum. +1 = a group the others cite and that cites nobody outside; −1 = one that only cites others; 0 = the two balance. Hover a cell for the two counts" },
            { key: "density", label: "Internal density (0–1)", cls: "number", fmt: "sig3", tip: "Share of the possible directed ties inside the community that exist" },
            { key: "reciprocity", label: "Reciprocity (0–1)", cls: "number", fmt: "sig3", tip: "Share of the community's internal ties that are returned" },
            { key: "avg_clustering", label: "Mean clustering (0–1)", cls: "number", fmt: "sig3", tip: "Mean local clustering coefficient of the community's channels" },
            { key: "avg_path_length", label: "Mean path length", cls: "number", fmt: "sig3", tip: "Mean shortest path in the community's largest weakly connected component (undirected)" },
            { key: "diameter", label: "Diameter", cls: "number", fmt: "int", tip: "Longest shortest path in the community's largest weakly connected component (undirected)" },
        ];
        if (hasMod) {
            var modTip = UNDIRECTED_BASIS_STRATEGIES.indexOf(canonical_strategy_key(strategyKey)) !== -1 ?
                "Community's contribution to network modularity (undirected Newman formula, computed on the undirected network this method works on)" :
                "Community's contribution to network modularity (Leicht & Newman 2008 directed formula)";
            COL_DEFS.push({
                key: "modularity_contribution",
                label: "Modularity contribution",
                cls: "number",
                fmt: "sig3",
                tip: modTip,
            });
        }

        // Present for the methods that report the best of several seeded fits.
        var hasStability = rows.some(function(r) {
            return r.metrics && r.metrics.stability !== null && r.metrics.stability !== undefined;
        });
        if (hasStability) {
            COL_DEFS.push({
                key: "stability",
                label: "Stability (0–1)",
                cls: "number",
                fmt: "sig3",
                tip: "How far the method's other seeded fits reproduce this community: its mean Jaccard similarity with the most similar community of each fit. 1 = every fit found it whole; no value for the channels without a tie",
            });
        }

        var h2 = document.createElement("h2");
        h2.id = "strategy-" + strategyKey;
        h2.textContent = _strat_label(strategyKey);
        container.appendChild(h2);

        var stratNote = document.createElement("p");
        stratNote.className = "text-muted small mb-2";
        var residualRow = rows.filter(function(r) { return r.residual; })[0];
        var nComm = rows.length - (residualRow ? 1 : 0);
        var modStr = (stratData.modularity !== null && stratData.modularity !== undefined) ?
            " Network modularity Q = " + sigFig(stratData.modularity, 3) +
            ((stratData.modularity_z !== null && stratData.modularity_z !== undefined) ?
                " (" + (isNil(stratData.modularity_excess) ? "" : sigFig(stratData.modularity_excess, 3) +
                    " above random networks with the same degrees, reciprocity and weights: ") +
                "z = " + sigFig(stratData.modularity_z, 3) +
                (isNil(stratData.modularity_z_se) ? "" : " ± " + sigFig(stratData.modularity_z_se, 2)) +
                (isNil(stratData.modularity_p) ? "" : ", " + pText(stratData.modularity_p)) + ")" : "") + "." : "";
        var apart = [];
        if (singleRows.length) apart.push(fmtInt(singleRows.length) + (singleRows.length === 1 ? " single channel" : " single channels"));
        if (residualRow) apart.push(fmtInt(residualRow.node_count) + (residualRow.node_count === 1 ? " channel" : " channels") + " without a tie");
        stratNote.textContent = fmtInt(nComm) + " " + _groupNoun(strategyKey, nComm) +
            (apart.length ? ", and " + apart.join(" and ") + ", kept apart" : "") + "." +
            (_groupNoun(strategyKey, 2) === "blocks" ? " A block holds the channels that cite and are cited alike: it need not be a cohesive group. Its cohesion and its citation balance say what it is." : "") +
            modStr +
            _fitNote(stratData.fit) +
            " Mean path length and diameter are computed on each community's largest weakly connected component (undirected).";
        container.appendChild(stratNote);

        var tableDiv = document.createElement("div");
        tableDiv.className = "table-responsive";
        var table = document.createElement("table");
        table.className = "table table-hover table-sm sortable";
        table.setAttribute("aria-labelledby", "strategy-" + strategyKey);

        var thead = document.createElement("thead");
        var htr = document.createElement("tr");
        COL_DEFS.forEach(function(col) {
            var th = document.createElement("th");
            th.scope = "col";
            if (col.cls) th.className = col.cls;
            th.textContent = col.label;
            if (col.tip) th.title = col.tip;
            htr.appendChild(th);
        });
        thead.appendChild(htr);
        table.appendChild(thead);

        var tbody = document.createElement("tbody");
        var tbodyFrag = document.createDocumentFragment();
        rows.forEach(function(row) {
            var tr = document.createElement("tr");

            function getVal(col) {
                if (col.key === null) return null;
                if (col.key === "node_count") return row.node_count;
                if (col.key === "_ext_frac") return row._ext_frac;
                return row.metrics[col.key];
            }
            COL_DEFS.forEach(function(col) {
                if (col.key === null) {
                    var nameTd = document.createElement("td");
                    // Sorts on what is shown: the community's number, or the label's name.
                    nameTd.setAttribute("data-sort-value", _groupName(row));
                    var swatch = document.createElement("span");
                    swatch.className = "color-swatch color-swatch--lg";
                    swatch.style.background = row.hex_color;
                    swatch.setAttribute("aria-hidden", "true");
                    nameTd.appendChild(swatch);
                    nameTd.appendChild(document.createTextNode(_groupName(row)));
                    tr.appendChild(nameTd);
                    return;
                }
                var val = getVal(col);
                var td = document.createElement("td");
                td.className = "number";
                var range = hmRanges[col.key];
                if (col.key === "citation_balance") {
                    td.setAttribute("style", divergingHeatmapBg(val, 0, -1, 1));
                    if (!isNil(val)) {
                        td.title = "Cited by other groups: " + fmtInt(row.metrics.ties_received) + " ties; cites them: " +
                            fmtInt(row.metrics.ties_sent);
                    }
                } else if (range) td.setAttribute("style", heatmapBg(val, range[0], range[1]));
                var sv = numSortVal(val);
                if (sv) td.setAttribute("data-sort-value", sv);
                td.textContent = col.fmt === "int" ? fmtInt(val) : (col.fmt === "share" ? fmtShare(val) : sigFig(val, 3));
                tr.appendChild(td);
            });
            tbodyFrag.appendChild(tr);
        });
        tbody.appendChild(tbodyFrag);
        table.appendChild(tbody);
        tableDiv.appendChild(table);
        container.appendChild(tableDiv);

        // Community-flow alluvial across the timeline years (full-range view only — it summarises every
        // year at once). Needs all years' data, loaded lazily by _load_year_comms after the first paint.
        if (_current_year === "all" && _yearComms) {
            var alluvial = build_community_alluvial(strategyKey, _yearComms, container.clientWidth, _nodeById, undefined, _tl_overlapping);
            if (alluvial) {
                container.appendChild(alluvial);
                _alluvialEls[strategyKey] = alluvial;
            }
        }

        if (singleRows.length) container.appendChild(_buildSingleChannels(singleRows));

        if (stratData.flows && stratData.flows.labels && stratData.flows.labels.length > 1) {
            var rowsByLabel = {};
            rows.forEach(function(r) { rowsByLabel[r.label] = r; });
            container.appendChild(_buildFlowMatrix(stratData.flows, rowsByLabel));
        }

        // Channel list
        var details = document.createElement("details");
        details.className = "community-channels mt-2 mb-4";
        var summary = document.createElement("summary");
        summary.className = "text-muted small";
        summary.textContent = "Channel list";
        details.appendChild(summary);
        var listed = rows.slice();
        if (singleRows.length) {
            listed.push({
                single: true,
                hex_color: singleRows[0].hex_color,
                channels: singleRows.reduce(function(all, r) { return all.concat(r.channels || []); }, []),
            });
        }
        listed.forEach(function(row) {
            if (!row.channels || !row.channels.length) return;
            var group = document.createElement("div");
            group.className = "community-channels-group mt-2";
            var labelSpan = document.createElement("span");
            labelSpan.className = "community-channels-label";
            var labelSwatch = document.createElement("span");
            labelSwatch.className = "color-swatch color-swatch--sm";
            labelSwatch.style.background = row.hex_color;
            labelSwatch.setAttribute("aria-hidden", "true");
            labelSpan.appendChild(labelSwatch);
            labelSpan.appendChild(document.createTextNode(_groupName(row)));
            group.appendChild(labelSpan);
            var listSpan = document.createElement("span");
            listSpan.className = "community-channels-list";
            var chipsFrag = document.createDocumentFragment();
            row.channels.forEach(function(ch) {
                var chip;
                if (webUrl(ch.url)) {
                    chip = document.createElement("a");
                    chip.href = webUrl(ch.url);
                    chip.target = "_blank";
                    chip.rel = "noopener noreferrer";
                } else {
                    chip = document.createElement("span");
                }
                chip.className = "community-channel-chip";
                chip.textContent = ch.label;
                chipsFrag.appendChild(chip);
            });
            listSpan.appendChild(chipsFrag);
            group.appendChild(listSpan);
            details.appendChild(group);
        });
        container.appendChild(details);

        // Distribution cross-tabs shown under the strategy table: the primary label group first, then one per
        // label-group partition (Area, Nation, …). Each is precomputed server-side as
        // {label, label_lc, orgs (row labels), communities, comm_colors, pct_by_org, pct_by_community}.
        // Label-group strategy tables carry no cross_tabs (cross-tabbing a label partition is uninformative).
        (stratData.cross_tabs || []).forEach(function(ct) {
            if (!ct || !ct.orgs || ct.orgs.length < 2) return;
            var dimLabel = ct.label || "Label";
            var dimLabelLc = ct.label_lc || dimLabel;
            var crossDetails = document.createElement("details");
            crossDetails.className = "community-channels mt-2 mb-4";
            var crossSummary = document.createElement("summary");
            crossSummary.className = "text-muted small";
            crossSummary.textContent = dimLabel + " × community";
            crossDetails.appendChild(crossSummary);

            var crossWrapper = document.createElement("div");
            crossWrapper.style.cssText = "display:flex;flex-direction:column;gap:1.5rem;margin-top:.75rem;";

            var colPerm = _hungarianColPerm(ct.pct_by_org, ct.communities.length);
            var crossComm = colPerm.map(function(j) { return ct.communities[j]; });
            var crossColors = colPerm.map(function(j) { return ct.comm_colors[j]; });
            var reorderCols = function(matrix) {
                return matrix.map(function(row) { return colPerm.map(function(j) { return row[j]; }); });
            };
            var crossPctByOrg = reorderCols(ct.pct_by_org);
            var crossPctByCommunity = reorderCols(ct.pct_by_community);

            var buildCrossTable = function(matrix, tableTitle, tableTooltip) {
                var distThreshold = (meta && meta.community_distribution_threshold != null) ? meta.community_distribution_threshold : 10;
                var visCols = crossComm.reduce(function(acc, _, ci) {
                    if (matrix.some(function(row) { return row[ci] !== null && row[ci] !== undefined && row[ci] >= distThreshold; }))
                        acc.push(ci);
                    return acc;
                }, []);
                var hiddenCount = crossComm.length - visCols.length;
                var outerDiv = document.createElement("div");
                outerDiv.style.cssText = "overflow-x:auto;";
                var titleP = document.createElement("p");
                titleP.className = "small fw-semibold mb-0";
                titleP.textContent = tableTitle;
                outerDiv.appendChild(titleP);
                var noteP = document.createElement("p");
                noteP.className = "small text-muted mb-1";
                noteP.textContent = tableTooltip;
                outerDiv.appendChild(noteP);
                var tbl = document.createElement("table");
                tbl.className = "table table-sm table-hover";
                tbl.style.cssText = "font-size:.8rem;white-space:nowrap;";
                var thead = document.createElement("thead");
                var htr = document.createElement("tr");
                var th0 = document.createElement("th");
                th0.scope = "col";
                th0.textContent = dimLabel;
                htr.appendChild(th0);
                visCols.forEach(function(ci) {
                    var th = document.createElement("th");
                    th.scope = "col";
                    th.className = "number";
                    var sw = document.createElement("span");
                    sw.className = "color-swatch color-swatch--sm";
                    sw.style.background = crossColors[ci];
                    sw.setAttribute("aria-hidden", "true");
                    th.appendChild(sw);
                    th.appendChild(document.createTextNode(communityName(crossComm[ci])));
                    htr.appendChild(th);
                });
                thead.appendChild(htr);
                tbl.appendChild(thead);
                var tbody = document.createElement("tbody");
                var frag = document.createDocumentFragment();
                ct.orgs.forEach(function(org, oi) {
                    var tr = document.createElement("tr");
                    var tdOrg = document.createElement("td");
                    tdOrg.textContent = org;
                    tr.appendChild(tdOrg);
                    visCols.forEach(function(ci) {
                        var val = matrix[oi][ci];
                        var td = document.createElement("td");
                        td.className = "number";
                        if (val !== null && val !== undefined) {
                            if (val > 0) td.setAttribute("style", heatmapBg(val, 0, 100));
                            td.textContent = fmtFixed(val, 1) + "%";
                        } else { td.textContent = MISSING; }
                        tr.appendChild(td);
                    });
                    frag.appendChild(tr);
                });
                tbody.appendChild(frag);
                tbl.appendChild(tbody);
                outerDiv.appendChild(tbl);
                if (hiddenCount > 0) {
                    var hiddenNote = document.createElement("p");
                    hiddenNote.className = "small text-muted mt-1 mb-0";
                    hiddenNote.textContent = fmtInt(hiddenCount) + " communit" + (hiddenCount === 1 ? "y" : "ies") +
                        " not shown: every value under " + distThreshold + "%.";
                    outerDiv.appendChild(hiddenNote);
                }
                return outerDiv;
            };

            crossWrapper.appendChild(buildCrossTable(
                crossPctByOrg,
                "Where each " + dimLabelLc + "'s channels fall",
                "For each " + dimLabelLc + ", the share of its channels in each community. Rows add up to 100%."
            ));
            crossWrapper.appendChild(buildCrossTable(
                crossPctByCommunity,
                "What each community is made of",
                "For each community, the share of its channels from each " + dimLabelLc + ". Columns add up to 100%."
            ));

            crossDetails.appendChild(crossWrapper);
            container.appendChild(crossDetails);
        });
    });

    initSortableTables();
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
        _render(d);
        _loading = false;
    }).catch(function(err) {
        // Fetch failed: roll back to the year still on screen so the nav highlight matches the
        // displayed table and a re-click on the failed year (now != _current_year) can retry it.
        _current_year = prev;
        _loading = false;
        build_year_nav(_ty, _current_year, _switch_year, _tl_events);
        loadFailed(err, "the communities of " + year);
    });
}

// ── Initial load ───────────────────────────────────────────────────────────────
Promise.all([
    fetchJson(_dd + "communities.json"),
    fetchJsonOrNull(_dd + "meta.json"),
    fetchJsonOrNull(_base_dd + "timeline.json"),
    fetchJsonOrNull(_base_dd + "channels.json"),
]).then(function(results) {
    _cache[_current_year] = { data: results[0], meta: results[1] };
    var timeline = results[2];
    var _tl = readTimeline(_no_timeline ? null : timeline);
    _tl_events = _tl.events;
    _tl_overlapping = _tl.overlapping;
    _ty = _tl.periods.filter(function(y) { return y.has_community_html; });
    var nodes = results[3] && results[3].nodes;
    if (nodes) nodes.forEach(function(n) { _nodeById[String(n.id)] = n; });

    _render(_cache[_current_year]);
    if (_ty.length) build_year_nav(_ty, _current_year, _switch_year, _tl_events);
    _load_year_comms();
    _build_partition_comparison_section();
    _build_strategy_sankey_section(Object.keys(results[0].strategies || {}));
}).catch(function(err) {
    loadFailed(err);
});
