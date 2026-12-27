// Shared renderer for the equivalence heatmaps (structural equivalence and
// behavioural equivalence). Both consume the same JSON schema
// `{ node_ids, node_labels, measures, note, cells_lower }` and differ only in the
// data file, the container id, and the method note carried in the JSON. Two keys are optional:
// `color_range` `[low, high]`, the similarities the colours run between (0 and 1 without it), and
// `measures_present`, per channel which of `measures` it has, where a pair is compared on the
// measures both channels have. A cell of `cells_lower` is null where a pair has none in common.
import { measure_label, strategy_label as _strat_label } from './labels.js';
import { addSvgZoomPan as _addSvgZoomPan, showTip as _showTip, moveTip as _moveTip, hideTip as _hideTip } from './_zoom_pan.js';
import { fetchJson, fetchJsonOrNull, loadFailed, plurality, scopeLine } from './utils.js';

var _dd = window.DATA_DIR || "data/";

// ── Colour scale: the surface (low) → the theme's tint (high), as in every heat map of the export ─
// A value beyond the range takes the colour of the end it is past.
function _simColor(v, range) {
    var t = (v - range[0]) / (range[1] - range[0]);
    return "color-mix(in srgb, var(--tint) " + Math.round(Math.max(0, Math.min(1, t)) * 70) + "%, var(--surface))";
}

// The colour of a cell, of the masked triangle and of a pair that has no similarity.
var _NO_VALUE_FILL = "color-mix(in srgb, var(--text) 5%, var(--surface))";

// The similarities the colours run between: the file's own range when it gives a valid one, else 0–1.
function _colorRange(simData) {
    var r = simData.color_range;
    return (Array.isArray(r) && r.length === 2 && isFinite(r[0]) && isFinite(r[1]) && r[1] > r[0]) ? r : null;
}

// On how many measures two channels are compared: null when the file does not say which each one has.
function _sharedMeasures(present, i, j) {
    if (!present || !present[i] || !present[j]) return null;
    var count = 0;
    for (var k = 0; k < present[i].length; k++) {
        if (present[i][k] && present[j][k]) count++;
    }
    return count;
}

// What a cell says of its pair: the similarity, and on how many measures when not on all of them.
function _pairText(simData, i, j, v) {
    if (v === null || v === undefined) return "no measure of behaviour in common";
    var shared = _sharedMeasures(simData.measures_present, i, j);
    var total = (simData.measures || []).length;
    return sigFig(v, 3) + (shared !== null && shared < total ? " (on " + shared + " of " + total + " measures)" : "");
}

// ── Similarity lookup from lower-triangle ─────────────────────────────────────
function _sim(cells_lower, i, j) {
    var a = Math.max(i, j),
        b = Math.min(i, j);
    return cells_lower[a][b];
}

// ── Plurality community for a node id ─────────────────────────────────────────
function _pluralityComm(node_id, nodeById, communities, stratKeys) {
    var nd = nodeById[node_id];
    if (!nd || !nd.communities) return "";
    return plurality(stratKeys.map(function(sk) { return nd.communities[sk]; }));
}

// ── Sorted index array ─────────────────────────────────────────────────────────
function _sorted_indices(simData, channelNodes, communities, sortMode, sortMeasureKey, stratKey) {
    var n = simData.node_ids.length;
    var order = Array.from({ length: n }, function(_, i) { return i; });

    if (sortMode === "community") {
        var stratKeys = stratKey ? [stratKey] :
            (communities ? Object.keys(communities.strategies || {}) : []);
        var nodeById = {};
        if (channelNodes) channelNodes.forEach(function(nd) { nodeById[nd.id] = nd; });
        var comm = {};
        for (var i = 0; i < n; i++) {
            comm[i] = _pluralityComm(simData.node_ids[i], nodeById, communities, stratKeys);
        }
        order.sort(function(a, b) {
            if (comm[a] !== comm[b]) return comm[a].localeCompare(comm[b]);
            return (simData.node_labels[a] || "").localeCompare(simData.node_labels[b] || "");
        });
    } else if (sortMode === "measure" && sortMeasureKey) {
        var nodeById2 = {};
        if (channelNodes) channelNodes.forEach(function(nd) { nodeById2[nd.id] = nd; });
        order.sort(function(a, b) {
            var va = (nodeById2[simData.node_ids[a]] || {})[sortMeasureKey] || 0;
            var vb = (nodeById2[simData.node_ids[b]] || {})[sortMeasureKey] || 0;
            return vb - va; // descending
        });
    }
    return order;
}

// ── Main render ────────────────────────────────────────────────────────────────
function _render(containerId, simData, channelData, communities, meta, sortMode, sortMeasureKey, stratKey) {
    var container = document.getElementById(containerId);
    container.innerHTML = "";

    if (!simData || !simData.node_ids || simData.node_ids.length < 2) {
        var msg = document.createElement("p");
        msg.className = "text-muted";
        msg.textContent = "Not enough data to build an equivalence matrix (requires at least 2 channels).";
        container.appendChild(msg);
        return;
    }

    var n = simData.node_ids.length;

    // ── Preamble ──────────────────────────────────────────────────────────────
    if (meta) container.appendChild(scopeLine(meta));

    var noteEl = document.createElement("p");
    noteEl.className = "text-muted small mb-2";
    noteEl.textContent = n + " × " + n + " channels. " + (simData.note || "Cosine similarity; range 0–1. Lower triangle; diagonal = 1 (self).");
    container.appendChild(noteEl);

    // ── Sort controls ─────────────────────────────────────────────────────────
    var stratKeys = communities ? Object.keys(communities.strategies || {}) : [];
    var controlsDiv = document.createElement("div");
    controlsDiv.className = "d-flex flex-wrap align-items-end gap-3 mb-3";
    controlsDiv.style.cssText = "max-width:min(100%,1340px);margin-left:auto;margin-right:auto;";

    // Sort-by select
    var sortWrap = document.createElement("div");
    var sortLbl = document.createElement("label");
    sortLbl.className = "form-label mb-1 d-block fw-semibold small";
    sortLbl.textContent = "Sort by";
    var sortSel = document.createElement("select");
    sortSel.className = "form-select form-select-sm";
    sortSel.style.width = "auto";
    sortSel.style.maxWidth = "100%";
    sortSel.id = containerId + "-sort";
    sortLbl.htmlFor = sortSel.id;
    sortSel.appendChild(new Option("Community", "community"));
    (simData.measures || []).forEach(function(m) { sortSel.appendChild(new Option(measure_label(m[0], m[1]), "measure:" + m[0])); });
    sortSel.value = (sortMode === "community") ? "community" : ("measure:" + sortMeasureKey);
    sortWrap.appendChild(sortLbl);
    sortWrap.appendChild(sortSel);
    controlsDiv.appendChild(sortWrap);

    // Community-strategy select (shown only when Sort = Community)
    var stratWrap = document.createElement("div");
    var stratLbl = document.createElement("label");
    stratLbl.className = "form-label mb-1 d-block fw-semibold small";
    stratLbl.textContent = "Strategy";
    var stratSel = document.createElement("select");
    stratSel.className = "form-select form-select-sm";
    stratSel.style.width = "auto";
    stratSel.style.maxWidth = "100%";
    stratSel.id = containerId + "-strategy";
    stratLbl.htmlFor = stratSel.id;
    stratSel.appendChild(new Option("All", ""));
    stratKeys.forEach(function(sk) { stratSel.appendChild(new Option(_strat_label(sk), sk)); });
    stratSel.value = stratKey || "";
    if (sortMode !== "community") stratWrap.style.display = "none";
    stratWrap.appendChild(stratLbl);
    stratWrap.appendChild(stratSel);
    controlsDiv.appendChild(stratWrap);

    container.appendChild(controlsDiv);

    // ── Color legend ──────────────────────────────────────────────────────────
    var legDiv = document.createElement("div");
    legDiv.className = "mb-3 d-flex align-items-center gap-2";
    legDiv.style.cssText = "max-width:min(100%,1340px);margin-left:auto;margin-right:auto;";
    legDiv.style.fontSize = "11px";
    legDiv.appendChild(document.createTextNode("Similarity → "));
    var gradBox = document.createElement("div");
    var ownRange = _colorRange(simData);
    var range = ownRange || [0, 1];
    gradBox.style.cssText = "width:120px;height:12px;background:linear-gradient(to right,var(--surface)," + _simColor(range[1], range) + ");border:1px solid var(--border);display:inline-block;vertical-align:middle;";
    legDiv.appendChild(gradBox);
    var legLbls = document.createElement("span");
    // A range of the file's own is narrower than the values: the cells beyond it take the end colours.
    legLbls.textContent = ownRange ? "≤ " + fmtFixed(range[0], 2) + " – ≥ " + fmtFixed(range[1], 2) : "0 – 1";
    legLbls.style.color = "var(--muted)";
    legDiv.appendChild(legLbls);
    container.appendChild(legDiv);

    // ── Build sorted order ────────────────────────────────────────────────────
    var channelNodes = (channelData && channelData.nodes) ? channelData.nodes : null;
    var order = _sorted_indices(simData, channelNodes, communities, sortMode, sortMeasureKey, stratKey);

    // ── SVG heatmap ───────────────────────────────────────────────────────────
    var NS = "http://www.w3.org/2000/svg";
    var cellSize = Math.max(4, Math.min(14, Math.floor(520 / n)));
    var labelW = 140,
        topPad = 4,
        bottomPad = 110;
    var fontSize = Math.max(7, Math.min(11, cellSize - 1));

    var scrollDiv = document.createElement("div");
    scrollDiv.style.cssText = "overflow-x:auto;";
    var svgW = labelW + n * cellSize,
        svgH = topPad + n * cellSize + bottomPad;
    var svg = document.createElementNS(NS, "svg");
    svg.setAttribute("width", svgW);
    svg.setAttribute("height", svgH);
    svg.style.cssText = "display:block;background:var(--surface);";
    svg.setAttribute("role", "grid");
    svg.setAttribute("aria-label", "Equivalence heatmap, " + n + " by " + n + " channels");

    // Grid lines
    var gridG = document.createElementNS(NS, "g");
    gridG.style.stroke = "var(--chart-grid)";
    gridG.setAttribute("stroke-width", "0.5");
    for (var gi = 0; gi <= n; gi++) {
        var hl = document.createElementNS(NS, "line");
        hl.setAttribute("x1", labelW);
        hl.setAttribute("y1", topPad + gi * cellSize);
        hl.setAttribute("x2", labelW + n * cellSize);
        hl.setAttribute("y2", topPad + gi * cellSize);
        gridG.appendChild(hl);
        var vl = document.createElementNS(NS, "line");
        vl.setAttribute("x1", labelW + gi * cellSize);
        vl.setAttribute("y1", topPad);
        vl.setAttribute("x2", labelW + gi * cellSize);
        vl.setAttribute("y2", topPad + n * cellSize);
        gridG.appendChild(vl);
    }
    svg.appendChild(gridG);

    // Upper-right triangle mask (same polygon as consensus_matrix.js)
    var triPts = [labelW + "," + topPad, (labelW + n * cellSize) + "," + topPad, (labelW + n * cellSize) + "," + (topPad + n * cellSize)];
    for (var si = n - 1; si >= 0; si--) {
        triPts.push((labelW + si * cellSize) + "," + (topPad + (si + 1) * cellSize));
        triPts.push((labelW + si * cellSize) + "," + (topPad + si * cellSize));
    }
    var triPoly = document.createElementNS(NS, "polygon");
    triPoly.setAttribute("points", triPts.join(" "));
    triPoly.style.fill = _NO_VALUE_FILL;
    svg.appendChild(triPoly);

    // Row labels (left). Coerce to string — node_ids may be numeric in the JSON.
    for (var li = 0; li < n; li++) {
        var lbl = String(simData.node_labels[order[li]] || simData.node_ids[order[li]] || "");
        var tx = document.createElementNS(NS, "text");
        tx.setAttribute("x", labelW - 4);
        tx.setAttribute("y", topPad + li * cellSize + cellSize / 2);
        tx.setAttribute("dy", "0.35em");
        tx.setAttribute("text-anchor", "end");
        tx.setAttribute("font-size", fontSize);
        tx.style.fill = "var(--text)";
        var trunc = lbl.length > 22 ? lbl.slice(0, 20) + "…" : lbl;
        tx.textContent = trunc;
        if (trunc !== lbl) {
            var ttl = document.createElementNS(NS, "title");
            ttl.textContent = lbl;
            tx.appendChild(ttl);
        }
        svg.appendChild(tx);
    }

    // Column labels (bottom, rotated)
    for (var lj = 0; lj < n; lj++) {
        var lbl2 = String(simData.node_labels[order[lj]] || simData.node_ids[order[lj]] || "");
        var cx = labelW + lj * cellSize + cellSize / 2,
            cy2 = topPad + n * cellSize + 4;
        var tx2 = document.createElementNS(NS, "text");
        tx2.setAttribute("x", cx);
        tx2.setAttribute("y", cy2);
        tx2.setAttribute("text-anchor", "end");
        tx2.setAttribute("font-size", fontSize);
        tx2.style.fill = "var(--text)";
        tx2.setAttribute("transform", "rotate(-45 " + cx + " " + cy2 + ")");
        var trunc2 = lbl2.length > 22 ? lbl2.slice(0, 20) + "…" : lbl2;
        tx2.textContent = trunc2;
        if (trunc2 !== lbl2) {
            var ttl2 = document.createElementNS(NS, "title");
            ttl2.textContent = lbl2;
            tx2.appendChild(ttl2);
        }
        svg.appendChild(tx2);
    }

    // Heatmap cells (lower triangle only: row > col). A grid's cells belong to rows (ARIA): one group per row.
    var rectG = document.createElementNS(NS, "g");
    rectG.setAttribute("role", "rowgroup");
    for (var ri = 0; ri < n; ri++) {
        var rowG = document.createElementNS(NS, "g");
        rowG.setAttribute("role", "row");
        rectG.appendChild(rowG);
        for (var rj = 0; rj < n; rj++) {
            if (ri < rj) continue; // upper triangle → masked
            var origI = order[ri],
                origJ = order[rj];
            var v = _sim(simData.cells_lower, origI, origJ);
            var rect = document.createElementNS(NS, "rect");
            rect.setAttribute("x", labelW + rj * cellSize);
            rect.setAttribute("y", topPad + ri * cellSize);
            rect.setAttribute("width", cellSize);
            rect.setAttribute("height", cellSize);
            var hasValue = v !== null && v !== undefined;
            rect.style.fill = ri === rj ? "var(--muted)" : (hasValue ? _simColor(v, range) : _NO_VALUE_FILL);
            rect.setAttribute("role", "gridcell");
            var labelA = String(simData.node_labels[origI] || origI);
            var labelB = String(simData.node_labels[origJ] || origJ);
            if (ri !== rj) {
                rect.setAttribute("tabindex", "0");
                var pairText = _pairText(simData, origI, origJ, v);
                rect.setAttribute("aria-label", labelA + " by " + labelB + ", " + (hasValue ? "similarity " : "") + pairText);
                (function(tip) {
                    rect.addEventListener("mouseenter", function(e) { _showTip(e, tip); });
                    rect.addEventListener("mousemove", _moveTip);
                    rect.addEventListener("focus", function(e) { _showTip(e, tip); });
                    rect.addEventListener("blur", _hideTip);
                })(labelA + " × " + labelB + ": " + pairText);
            } else {
                rect.setAttribute("aria-label", labelA + " diagonal");
            }
            rowG.appendChild(rect);
        }
    }
    rectG.addEventListener("mouseleave", _hideTip);
    svg.appendChild(rectG);
    // One Tab stop for the whole matrix, the arrow keys between its cells (js/a11y.js).
    if (window.PulpitA11y && window.PulpitA11y.rovingGrid) window.PulpitA11y.rovingGrid(rectG, cellSize);

    scrollDiv.appendChild(svg);
    container.appendChild(scrollDiv);
    _addSvgZoomPan(container, scrollDiv, svg);

    // ── Wire up controls ──────────────────────────────────────────────────────
    sortSel.addEventListener("change", function() {
        var val = sortSel.value;
        if (val === "community") {
            stratWrap.style.display = "";
            _render(containerId, simData, channelData, communities, meta, "community", null, stratSel.value || null);
        } else {
            stratWrap.style.display = "none";
            _render(containerId, simData, channelData, communities, meta, "measure", val.replace("measure:", ""), null);
        }
    });
    stratSel.addEventListener("change", function() {
        _render(containerId, simData, channelData, communities, meta, "community", null, stratSel.value || null);
    });
}

// ── Public entry point ──────────────────────────────────────────────────────────
export function initEquivalenceMatrix(opts) {
    var jsonName = opts.jsonName,
        containerId = opts.containerId,
        errorLabel = opts.errorLabel || jsonName;
    Promise.all([
        fetchJson(_dd + jsonName),
        fetchJsonOrNull(_dd + "channels.json"),
        fetchJsonOrNull(_dd + "communities.json"),
        fetchJsonOrNull(_dd + "meta.json"),
    ]).then(function(results) {
        _render(containerId, results[0], results[1], results[2], results[3], "community", null, null);
    }).catch(function(err) {
        console.error(errorLabel + ":", err);
        loadFailed(err);
    });
}
