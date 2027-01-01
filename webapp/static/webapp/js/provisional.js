/* The months whose views, shares and reactions were read too early to compare (stats.series.provisional_months):
   a shaded band on the home page's charts of those counts with a line of text under them, and the advice beside
   Refresh message stats on the Operations page. The export's Activity page draws its own (map/js/activity.js). */
(function(global) {
    "use strict";

    // "2024-11, 2025-01 to 2025-03": runs of consecutive months, in order.
    function monthRanges(months) {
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

    function percent(share) {
        return Math.round(100 * share) + "%";
    }

    // One band per month, half a category on each side of it.
    function bands(labels, months, color) {
        var annotations = {};
        months.forEach(function(month) {
            var index = labels.indexOf(month);
            if (index === -1) return;
            annotations["provisional_" + month.replace("-", "_")] = {
                type: "box",
                xMin: index - 0.5,
                xMax: index + 0.5,
                backgroundColor: color,
                borderWidth: 0,
                drawTime: "beforeDatasetsDraw"
            };
        });
        return annotations;
    }

    function mark(wrap, provisional) {
        if (!wrap || !provisional || !provisional.months.length) return;
        var color = getComputedStyle(document.documentElement).getPropertyValue("--chart-provisional").trim();
        var drawn = [];
        wrap.querySelectorAll("canvas").forEach(function(canvas) {
            var chart = Chart.getChart(canvas);
            if (!chart) return;
            drawn = provisional.months.filter(function(month) { return chart.data.labels.indexOf(month) !== -1; });
            var plugin = chart.config.options.plugins.annotation;
            plugin.annotations = Object.assign({}, plugin.annotations, bands(chart.data.labels, drawn, color));
            chart.update("none");
        });
        if (!drawn.length) return;
        var note = document.createElement("p");
        note.className = "chart-provisional-note";
        note.textContent = "Provisional (shaded): " + monthRanges(drawn) + ". More than " + percent(provisional.share) +
            " of the posts had their counts read less than " + provisional.days + " days after they were published.";
        wrap.insertAdjacentElement("afterend", note);
    }

    // What to refresh, in a sentence or two; "" when every month has settled.
    function advice(provisional) {
        if (!provisional || !provisional.months.length) return "";
        var text = "Views, shares and reactions read too early: " + monthRanges(provisional.months) + " (more than " +
            percent(provisional.share) + " of the posts read less than " + provisional.days + " days after publication).";
        if (provisional.refresh_to) {
            text += " Refresh from " + provisional.refresh_from + " to " + provisional.refresh_to + " to settle them.";
        }
        if (provisional.settled_on) {
            text += (provisional.refresh_to ? " Later posts are" : " Their last posts are") +
                " old enough from " + provisional.settled_on + ".";
        }
        return text;
    }

    global.PulpitProvisional = { mark: mark, advice: advice, monthRanges: monthRanges };
})(window);
