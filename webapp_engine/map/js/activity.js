// Render the Activity page (activity.html) from data/activity.json (network/activity_layer.py).
//
// The web app's home page over the export's scope: its month-by-month charts (messages, active channels,
// forwards, views, views per post, reactions) and its totals, for the whole network or split by the labels
// of a group (the "Split by" selector). A panel draws its readings on one chart for the whole network and
// on one chart each when split, as the home page does; recorded events are marked on every chart.
//
// The whole range only: the series are already month by month, so there is no period switcher.
// The chosen split is kept in the address (?split=labelgroup5), so a split view can be linked.
import { escHtml, fetchJson, fetchJsonOrNull, isCompareDataDir, loadFailed, scopeLine } from './utils.js';

var _dd = window.DATA_DIR || "data/";
var _charts = [];
var _data = null;

// Point shapes repeat a label's identity for readers who cannot tell the colours apart.
var SHAPES = ["circle", "rectRot", "triangle", "rect", "star"];
var REACTIONS_PANEL = "reactions-history";

function _el(tag, className, text) {
    var el = document.createElement(tag);
    if (className) el.className = className;
    if (text != null) el.textContent = text;
    return el;
}

// One dashed vertical line per month holding an event; hovering it lists the month's events.
function _eventAnnotations(months, events) {
    var byMonth = {};
    (events || []).forEach(function(event) {
        var month = String(event.date).slice(0, 7);
        if (months.indexOf(month) === -1) return;
        (byMonth[month] = byMonth[month] || []).push(event);
    });
    var annotations = {};
    Object.keys(byMonth).forEach(function(month) {
        var lines = byMonth[month].map(function(event) {
            return event.date + "  —  " + event.action + ": " + event.subject;
        });
        annotations["event_" + month.replace("-", "_")] = {
            type: "line",
            xMin: month,
            xMax: month,
            borderColor: byMonth[month][0].color,
            borderWidth: 2,
            borderDash: [5, 4],
            label: {
                content: lines,
                display: false,
                backgroundColor: "rgba(30, 30, 30, 0.88)",
                color: "#fff",
                font: { size: 12 },
                padding: { x: 10, y: 8 },
                borderRadius: 4,
                position: "start",
            },
            enter: function(ctx) {
                ctx.element.label.options.display = true;
                ctx.chart.draw();
            },
            leave: function(ctx) {
                ctx.element.label.options.display = false;
                ctx.chart.draw();
            },
        };
    });
    return annotations;
}

// The panel's provisional months: those whose counts were read too early (activity.json, "provisional").
function _provisionalMonths(panel) {
    var provisional = _data.provisional;
    return panel.growing && provisional ? provisional.months : [];
}

// One shaded band per provisional month, half a category on each side of it, behind the lines.
function _provisionalBands(months, provisional, color) {
    var bands = {};
    provisional.forEach(function(month) {
        var index = months.indexOf(month);
        if (index === -1) return;
        bands["provisional_" + month.replace("-", "_")] = {
            type: "box",
            xMin: index - 0.5,
            xMax: index + 0.5,
            backgroundColor: color,
            borderWidth: 0,
            drawTime: "beforeDatasetsDraw",
        };
    });
    return bands;
}

// "2024-11, 2025-01 to 2025-03": runs of consecutive months, in order.
function _monthRanges(months) {
    var runs = [];
    months.forEach(function(month) {
        var number = Number(month.slice(0, 4)) * 12 + Number(month.slice(5, 7));
        var last = runs[runs.length - 1];
        if (last && number === last.number + 1) {
            last.to = month;
            last.number = number;
        } else {
            runs.push({ from: month, to: month, number: number });
        }
    });
    return runs.map(function(run) { return run.from === run.to ? run.from : run.from + " to " + run.to; }).join(", ");
}

// The same in words, under the panel's charts: what a shade alone would not tell.
function _provisionalNote(holder, months) {
    if (!months.length) return;
    var provisional = _data.provisional;
    holder.appendChild(_el("p", "activity-provisional",
        "Provisional (shaded): " + _monthRanges(months) + ". More than " + Math.round(100 * provisional.share) +
        "% of the posts had their counts read less than " + provisional.days + " days after they were published."));
}

function _line(label, values, color, extra) {
    var dataset = {
        label: label,
        data: values,
        borderColor: color,
        backgroundColor: color,
        borderWidth: 2,
        pointRadius: 2,
        pointHoverRadius: 5,
        fill: false,
        tension: 0.3,
        spanGaps: false,
    };
    Object.keys(extra || {}).forEach(function(key) { dataset[key] = extra[key]; });
    return dataset;
}

// The lines of a split, in the page's fixed order, so a label keeps its colour and shape on every chart.
function _splitDatasets(view, values, theme) {
    var labelIndex = 0;
    return view.lines.map(function(line, position) {
        var own = line.kind === "label";
        var index = own ? labelIndex++ : 0;
        return _line(line.label, values[position], own ? theme.series[index % theme.series.length] : theme.muted, {
            borderWidth: own ? 2 : 1.5,
            borderDash: line.kind === "none" ? [2, 3] : [],
            pointStyle: own ? SHAPES[index % SHAPES.length] : "circle",
            pointRadius: own ? 2.5 : 1.5,
        });
    });
}

function _draw(holder, title, config, summary) {
    var figure = _el("figure", "activity-figure");
    if (title) figure.appendChild(_el("figcaption", "activity-figure-title", title));
    var wrap = _el("div", "activity-chart");
    var canvas = document.createElement("canvas");
    wrap.appendChild(canvas);
    figure.appendChild(wrap);
    holder.appendChild(figure);
    if (window.PulpitA11y) PulpitA11y.accessibleChart(canvas, summary);
    _charts.push(new Chart(canvas, config));
}

// A fraction as a percentage, where the panel says its series are shares.
function _value(value, percent) {
    if (value == null) return MISSING;
    if (percent) return (100 * value).toLocaleString(undefined, { maximumFractionDigits: 1 }) + "%";
    return value.toLocaleString(undefined, { maximumFractionDigits: 1 });
}

function _config(type, months, datasets, yTitle, annotations, stacked, percent) {
    var theme = pulpitTheme();
    var ticks = { color: theme.text };
    if (percent) ticks.callback = function(value) { return _value(value, true); };
    return {
        type: type,
        data: { labels: months, datasets: datasets },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            animation: false,
            interaction: { mode: "index", intersect: false },
            plugins: {
                legend: {
                    display: datasets.length > 1,
                    position: "bottom",
                    labels: { color: theme.text, usePointStyle: type === "line", boxHeight: 7 },
                },
                tooltip: {
                    callbacks: {
                        label: function(ctx) { return ctx.dataset.label + ": " + _value(ctx.raw, percent); },
                    },
                },
                annotation: { annotations: annotations },
            },
            scales: {
                x: { stacked: !!stacked, ticks: { color: theme.text, maxTicksLimit: 12 }, grid: { color: theme.grid } },
                y: {
                    stacked: !!stacked,
                    beginAtZero: true,
                    max: stacked && percent ? 1 : undefined,
                    title: { display: true, text: yTitle, color: theme.text },
                    ticks: ticks,
                    grid: { color: theme.grid },
                },
            },
        },
    };
}

function _summary(panel, view, names) {
    return {
        label: panel.title + (view.key ? " by " + view.name : ""),
        summary: _data.months.length + " months: " + names.join(", "),
    };
}

function _panel(panel, view) {
    var holder = document.querySelector('.activity-charts[data-panel="' + panel.id + '"]');
    if (!holder) return;
    holder.innerHTML = "";
    var theme = pulpitTheme();
    var provisional = _provisionalMonths(panel);
    var annotations = Object.assign(_provisionalBands(_data.months, provisional, theme.band),
        _eventAnnotations(_data.months, _data.events));
    _drawPanel(holder, panel, view, theme, annotations);
    _provisionalNote(holder, provisional);
}

function _drawPanel(holder, panel, view, theme, annotations) {
    if (!view.key) {
        // The whole network: the panel's readings on one chart; the reactions as the most used emoji, stacked.
        if (panel.id === REACTIONS_PANEL && _data.emoji && _data.emoji.length) {
            var bars = _data.emoji.map(function(entry, index) {
                var color = theme.series[index % theme.series.length];
                return { label: entry.emoji, data: entry.values, backgroundColor: color, borderColor: color };
            });
            _draw(holder, "", _config("bar", _data.months, bars, panel.y_label, annotations, true),
                _summary(panel, view, _data.emoji.map(function(entry) { return entry.emoji; })));
            return;
        }
        var names = panel.series.map(function(one) { return one.label; });
        if (panel.stacked) {
            // The parts of a whole, stacked.
            var parts = panel.series.map(function(one, index) {
                var color = theme.series[index % theme.series.length];
                return { label: one.label, data: view.series[one.key][0], backgroundColor: color, borderColor: color };
            });
            _draw(holder, "", _config("bar", _data.months, parts, panel.y_label, annotations, true, panel.percent),
                _summary(panel, view, names));
            return;
        }
        var lines = panel.series.map(function(one, index) {
            return _line(one.label, view.series[one.key][0], theme.series[index % theme.series.length], {
                pointStyle: SHAPES[index % SHAPES.length],
            });
        });
        _draw(holder, "", _config("line", _data.months, lines, panel.y_label, annotations, false, panel.percent),
            _summary(panel, view, names));
        return;
    }
    // Split by label: one chart per reading, each with the split's lines.
    holder.classList.toggle("activity-charts--pair", panel.series.length > 1);
    panel.series.forEach(function(one) {
        _draw(holder, panel.series.length > 1 ? one.label : "",
            _config("line", _data.months, _splitDatasets(view, view.series[one.key], theme), panel.split_y_label,
                annotations, false, panel.percent),
            _summary(panel, view, view.lines.map(function(line) { return line.label; })));
    });
}

function _totals(view) {
    var target = document.getElementById("activity-totals");
    var columns = _data.total_columns;
    // The corner above the row headings names the split; with no split it is an empty cell, not an empty heading.
    var html = "<table class=\"table table-sm activity-totals\" aria-label=\"Totals\"><thead><tr>" +
        (view.key ? "<th scope=\"col\">" + escHtml(view.name) + "</th>" : "<td></td>") +
        columns.map(function(column) { return "<th scope=\"col\" class=\"number\">" + escHtml(column) + "</th>"; }).join("") +
        "</tr></thead><tbody>";
    view.totals.forEach(function(row, index) {
        html += "<tr><th scope=\"row\">" + escHtml(view.total_labels[index]) + "</th>" +
            row.map(function(value) {
                var text = typeof value === "number" ? fmtInt(value) : (value || MISSING);
                return "<td class=\"number\">" + escHtml(text) + "</td>";
            }).join("") + "</tr>";
    });
    target.innerHTML = html + "</tbody></table>";
}

function _render(viewIndex) {
    _charts.forEach(function(chart) { chart.destroy(); });
    _charts = [];
    var view = _data.views[viewIndex] || _data.views[0];
    var note = document.getElementById("activity-split-note");
    note.textContent = view.key ?
        "The " + _data.max_labels + " labels with the most active channels, the others together." : "";
    _totals(view);
    _data.panels.forEach(function(panel) { _panel(panel, view); });
}

function _init(loaded) {
    _data = loaded[0];
    var meta = loaded[1];
    var preamble = document.getElementById("activity-preamble");
    if (meta && preamble) preamble.appendChild(scopeLine(meta));
    var select = document.getElementById("activity-split");
    _data.views.forEach(function(view, index) {
        var option = _el("option", "", view.name);
        option.value = String(index);
        select.appendChild(option);
    });
    // The split is part of the address (?split=<group key>), as on the home page, so a view can be linked.
    var wanted = new URLSearchParams(window.location.search).get("split");
    var start = Math.max(0, _data.views.findIndex(function(view) { return view.key && view.key === wanted; }));
    select.value = String(start);
    select.addEventListener("change", function() {
        var index = Number(select.value);
        var url = new URL(window.location.href);
        if (_data.views[index].key) url.searchParams.set("split", _data.views[index].key);
        else url.searchParams.delete("split");
        window.history.replaceState(null, "", url);
        _render(index);
    });
    _render(start);
}

Promise.all([
    fetchJson(_dd + "activity.json"),
    isCompareDataDir(_dd) ? Promise.resolve(null) : fetchJsonOrNull(_dd + "meta.json"),
]).then(_init).catch(function(err) { loadFailed(err, "the activity data"); });
