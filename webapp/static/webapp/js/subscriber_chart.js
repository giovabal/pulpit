/* The subscriber counts in a channel's History block (webapp/history.py, subscriber_history): one line over the
   dates of the crawls, which are not evenly apart, so the axis is time and not one step per crawl. The segments are
   straight: between two crawls nothing is known but the two counts. Drawn when the block is first opened, since a
   canvas in a closed <details> has no size. */
(function(global) {
    "use strict";

    var MOST_TICKS = 10;
    var MOST_POINTS_DRAWN = 60;
    // Days, then months, between two ticks.
    var DAY_STEPS = [1, 2, 4, 7, 14];
    var MONTH_STEPS = [1, 2, 3, 6, 12, 24, 60];

    function ticksOf(min, max, next, start) {
        var ticks = [];
        for (var day = start; day.getTime() <= max && ticks.length <= MOST_TICKS; day = next(day)) {
            if (day.getTime() >= min) ticks.push({ value: day.getTime() });
        }
        return ticks;
    }

    // Midnights in the reader's own time, at the shortest step that leaves room for the dates.
    function dateTicks(min, max) {
        var first = new Date(min);
        var ticks = [];
        DAY_STEPS.some(function(step) {
            ticks = ticksOf(min, max, function(day) {
                return new Date(day.getFullYear(), day.getMonth(), day.getDate() + step);
            }, new Date(first.getFullYear(), first.getMonth(), first.getDate()));
            return ticks.length <= MOST_TICKS;
        }) || MONTH_STEPS.some(function(step) {
            ticks = ticksOf(min, max, function(day) {
                return new Date(day.getFullYear(), day.getMonth() + step, 1);
            }, new Date(first.getFullYear(), first.getMonth(), 1));
            return ticks.length <= MOST_TICKS;
        });
        return ticks.length > 1 ? ticks : [{ value: min }, { value: max }];
    }

    function date(value, withTime) {
        var options = { year: "numeric", month: "short", day: "numeric" };
        if (withTime) Object.assign(options, { hour: "2-digit", minute: "2-digit" });
        return new Date(value).toLocaleString(undefined, options);
    }

    function draw(canvas, points) {
        var css = getComputedStyle(document.documentElement);
        var line = css.getPropertyValue("--chart-line").trim();
        var text = css.getPropertyValue("--chart-label").trim();
        var font = { size: 11 };
        var first = points[0];
        var last = points[points.length - 1];
        if (global.PulpitA11y) {
            var counts = points.map(function(point) { return point.y; });
            PulpitA11y.accessibleChart(canvas, {
                label: "Subscribers at each crawl",
                summary: "From " + global.pulpitChartValue(first.y) + " on " + date(first.x) + " to " +
                    global.pulpitChartValue(last.y) + " on " + date(last.x) + "; lowest " +
                    global.pulpitChartValue(Math.min.apply(null, counts)) + ", highest " +
                    global.pulpitChartValue(Math.max.apply(null, counts))
            });
        }
        return new Chart(canvas, {
            type: "line",
            data: {
                datasets: [{
                    label: "subscribers",
                    data: points,
                    borderColor: line,
                    backgroundColor: line,
                    borderWidth: 2,
                    pointRadius: points.length > MOST_POINTS_DRAWN ? 0 : 3,
                    pointHoverRadius: 5,
                    clip: 6, // the first and the last point sit on the edges
                    fill: false,
                    tension: 0
                }]
            },
            options: {
                animation: false,
                parsing: false,
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: "nearest", axis: "x", intersect: false },
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        displayColors: false,
                        callbacks: {
                            title: function(items) { return items.length ? date(items[0].raw.x, true) : ""; },
                            label: function(ctx) { return global.pulpitChartValue(ctx.raw.y) + " subscribers"; }
                        }
                    }
                },
                scales: {
                    x: {
                        type: "linear",
                        min: first.x,
                        max: last.x,
                        grid: { display: false },
                        afterBuildTicks: function(axis) { axis.ticks = dateTicks(axis.min, axis.max); },
                        ticks: { font: font, color: text, maxRotation: 0, callback: function(value) { return date(value); } }
                    },
                    y: {
                        grace: "5%",
                        title: { display: true, text: "subscribers", font: font, color: text },
                        grid: { color: css.getPropertyValue("--chart-grid").trim() },
                        ticks: {
                            font: font,
                            color: text,
                            precision: 0,
                            callback: function(value) { return global.pulpitChartValue(value); }
                        }
                    }
                }
            }
        });
    }

    var canvas = document.getElementById("ch-subscriber-chart");
    var data = document.getElementById("ch-subscriber-points");
    var block = canvas && canvas.closest("details");
    if (!block || !data) return;

    function open() {
        if (!block.open) return;
        block.removeEventListener("toggle", open);
        draw(canvas, JSON.parse(data.textContent));
    }
    block.addEventListener("toggle", open);
    open();
})(window);
