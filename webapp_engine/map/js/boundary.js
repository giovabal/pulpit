// Render the boundary page from data/boundary.json (network/boundary.py).
//
// Two blocks:
//   - the check: per score, how many hidden in-target channels it ranks first among the environment
//   - the candidates: one row per environment channel, in the order of the score that found most
import { escHtml, fetchJson, loadFailed, webUrl } from './utils.js';
import { header as _header, matches as _matches, numCell as _numCell, shareCell as _shareCell } from './table_cells.js';

var _dd = window.DATA_DIR || "data/";
var _payload = null;

var SCORE_TITLES = {
    share_low: "The share of its citations going to in-target channels, with the number of citations behind it counted: the lower end of the 95% Wilson interval of the share. One citation, of an in-target channel, is at least 21%; ninety of a hundred, at least 83%",
    share_to_target: "Its citations of in-target channels over all the citations it makes, of a channel of this analysis or not",
    seed_pagerank: "Personalised PageRank from the in-target channels: the share of a walk along the ties, in either direction, that keeps restarting on an in-target channel. Shown per thousand",
    mutual: "In-target channels that cite it and that it cites",
    cited_by: "In-target channels citing it: what the environment crawl found it by",
    cites: "In-target channels it cites",
};

var CHECK_COLUMNS = [
    { label: "Score", number: false, title: "The score the candidates are ranked by" },
    { label: "Found again", number: true, title: "Of the hidden in-target channels, the share the score ranks among the first k candidates, k being their number: the mean over the runs, with the lowest and the highest run" },
    { label: "Above an environment channel", number: true, title: "How often a hidden in-target channel has a higher score than an environment channel, a tie counting one half (the area under the ROC curve): 50% is chance" },
    { label: "Hidden in-target channels", number: true, title: "The score of a hidden in-target channel: the median, with the quartiles" },
    { label: "Environment channels", number: true, title: "The score of an environment channel in the same runs: the median, with the quartiles" },
];

// A score as its column writes it: shares as percentages, the walk's share per thousand, counts as integers.
function _scoreText(key, value) {
    if (isNil(value)) return MISSING;
    if (key === "share_low" || key === "share_to_target") return fmtShare(value);
    if (key === "seed_pagerank") return fmtFixed(1000 * value, 2);
    return fmtInt(value);
}

function _quartiles(key, q) {
    if (!q) return MISSING;
    return _scoreText(key, q[1]) + " <span class=\"text-muted small\">(" + _scoreText(key, q[0]) + "–" + _scoreText(key, q[2]) + ")</span>";
}

function _renderPreamble(data) {
    var target = document.getElementById("bd-preamble");
    target.innerHTML = "";
    var p = document.createElement("p");
    p.className = "table-preamble";
    var depths = (data.depths || []).map(function(d) {
        return fmtInt(d.channels) + " at " + d.depth + " citation hop" + (d.depth === 1 ? "" : "s");
    });
    var text = fmtInt(data.environment) + " environment channel" + (data.environment === 1 ? "" : "s") +
        (depths.length > 1 ? " (" + depths.join(", ") + ")" : "") + " around " + fmtInt(data.target) + " in-target channels.";
    if (data.share_basis === "graph_events") {
        text += " The shares are of each channel's citations inside this analysis (no count of all its citations is available).";
    }
    p.textContent = text;
    target.appendChild(p);
}

function _renderCheck(data) {
    var check = data.check || {};
    var note = document.getElementById("bd-check-note");
    var wrap = document.getElementById("bd-check-wrap");
    if (check.skipped) {
        wrap.hidden = true;
        note.textContent = check.skipped === "too_few" ?
            "Not measured: the analysis has " + fmtInt(check.target) + " in-target channels with a tie, and hiding a fifth of fewer than " +
            fmtInt(check.minimum) + " leaves too few to rank. The candidates are ordered by the lower bound of their share to target." :
            "Not measured: none of the in-target channels hidden was cited by the others, so none would have been reached. The candidates are ordered by the lower bound of their share to target.";
        return;
    }
    note.textContent = "In each of " + fmtInt(check.runs) + " runs, " + fmtInt(check.hidden) + " of the " + fmtInt(check.target) +
        " in-target channels with a tie were hidden. A crawl from the others would have reached " + fmtShare(check.reached) +
        " of them (" + fmtShare(check.reached_min) + " in the worst run), among " + fmtInt(Math.round(check.candidates)) +
        " candidates. The candidates below are ordered by the score that found most: " +
        ((data.scores.find(function(s) { return s.key === data.order_by; }) || {}).label || data.order_by) + ".";
    var table = document.getElementById("bd-check");
    _header(table, CHECK_COLUMNS);
    var rows = [];
    data.scores.forEach(function(score) {
        var f = (check.scores || {})[score.key];
        if (!f) return;
        rows.push("<tr" + (score.key === data.order_by ? " class=\"table-active\"" : "") + ">" +
            "<td data-sort-value=\"" + escHtml(score.label) + "\" title=\"" + escHtml(SCORE_TITLES[score.key] || "") + "\">" + escHtml(score.label) + "</td>" +
            _numCell(f.found, fmtShare(f.found) + " <span class=\"text-muted small\">(" + fmtShare(f.found_min) + "–" + fmtShare(f.found_max) + ")</span>", heatmapBg(f.found, 0, 1)) +
            _shareCell(f.auc) +
            _numCell(f.hidden_quartiles ? f.hidden_quartiles[1] : null, _quartiles(score.key, f.hidden_quartiles)) +
            _numCell(f.environment_quartiles ? f.environment_quartiles[1] : null, _quartiles(score.key, f.environment_quartiles)) +
            "</tr>");
    });
    table.querySelector("tbody").innerHTML = rows.join("");
    wrap.hidden = false;
}

function _columns(data) {
    var several = (data.depths || []).length > 1;
    var columns = [
        { label: "Rank", number: true, title: "Place in the order of the score that found most hidden in-target channels" },
        { label: "Channel", number: false, title: "The channel, linked to Telegram" },
    ];
    if (several) columns.push({ label: "Depth", number: true, title: "Citation hops from the in-target channels" });
    data.scores.forEach(function(score) {
        columns.push({ label: score.label, number: true, title: SCORE_TITLES[score.key] || "" });
    });
    columns.push({ label: "Citations to target", number: true, title: "Its citations of in-target channels" }, { label: "Citations made", number: true, title: "All the citations it makes, of a channel of this analysis or not: what the share is a share of" }, { label: "Citations from target", number: true, title: "Citations of it by in-target channels" }, { label: "Messages", number: true, title: "Its messages in the analysis" }, { label: "Subscribers", number: true, title: "Subscribers, as last read from Telegram" });
    return { columns: columns, several: several };
}

function _channelCell(channel) {
    var url = webUrl(channel.url);
    var name = escHtml(channel.label);
    return "<td data-sort-value=\"" + name + "\">" + (url ? "<a href=\"" + escHtml(url) + "\" target=\"_blank\" rel=\"noopener noreferrer\">" + name + "</a>" : name) + "</td>";
}

function _renderChannels() {
    if (!_payload) return;
    var data = _payload;
    var needle = (document.getElementById("bd-search").value || "").trim().toLowerCase();
    var minMade = parseInt(document.getElementById("bd-min-made").value, 10) || 0;
    var depth = document.getElementById("bd-depth").value;
    var limit = document.getElementById("bd-rows").value;
    var layout = _columns(data);
    var table = document.getElementById("bd-channels");
    _header(table, layout.columns);
    var maxRank = 0;
    (data.channels || []).forEach(function(c) { if (c.seed_pagerank > maxRank) maxRank = c.seed_pagerank; });
    var kept = (data.channels || []).filter(function(c) {
        if (depth !== "all" && String(c.depth) !== depth) return false;
        if ((c.citations_made || 0) < minMade) return false;
        return _matches(needle, [c.label, c.url]);
    });
    var shown = limit === "all" ? kept : kept.slice(0, parseInt(limit, 10));
    var rows = shown.map(function(c) {
        var cells = _numCell(c.rank, fmtInt(c.rank)) + _channelCell(c);
        if (layout.several) cells += _numCell(c.depth, fmtInt(c.depth));
        data.scores.forEach(function(score) {
            var v = c[score.key];
            if (score.key === "share_low" || score.key === "share_to_target") cells += _shareCell(v);
            else if (score.key === "seed_pagerank") cells += _numCell(v, _scoreText(score.key, v), isNil(v) || !maxRank ? "" : heatmapBg(v, 0, maxRank));
            else cells += _numCell(v, _scoreText(score.key, v));
        });
        cells += _numCell(c.citations_to, fmtInt(c.citations_to)) + _numCell(c.citations_made, fmtInt(c.citations_made)) +
            _numCell(c.citations_from, fmtInt(c.citations_from)) + _numCell(c.messages, isNil(c.messages) ? MISSING : fmtInt(c.messages)) +
            _numCell(c.subscribers, isNil(c.subscribers) ? MISSING : fmtInt(c.subscribers));
        return "<tr>" + cells + "</tr>";
    });
    table.querySelector("tbody").innerHTML = rows.join("");
    document.getElementById("bd-count").textContent = fmtInt(shown.length) + " of " + fmtInt((data.channels || []).length) +
        " environment channels shown" + (kept.length > shown.length ? " (" + fmtInt(kept.length) + " pass the filters)" : "") + ".";
    initSortableTables();
}

function _render(data) {
    _payload = data;
    _renderPreamble(data);
    _renderCheck(data);
    var depths = data.depths || [];
    if (depths.length > 1) {
        var sel = document.getElementById("bd-depth");
        depths.forEach(function(d) { sel.appendChild(new Option(d.depth + " hop" + (d.depth === 1 ? "" : "s"), String(d.depth))); });
        document.getElementById("bd-depth-wrap").hidden = false;
    }
    _renderChannels();
}

["bd-depth", "bd-min-made", "bd-rows", "bd-search"].forEach(function(id) {
    var el = document.getElementById(id);
    el.addEventListener("input", _renderChannels);
    el.addEventListener("change", _renderChannels);
});

fetchJson(_dd + "boundary.json").then(_render).catch(function(err) {
    loadFailed(err);
});
