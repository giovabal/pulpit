/* Pulpit accessibility helpers — live Django UI.
   Mirror lives at webapp_engine/map/js/a11y.js. Keep the public API in sync. */
(function(global) {
    "use strict";

    var POLITE_ID = "a11y-live-polite";
    var ASSERTIVE_ID = "a11y-live-assertive";

    function ensureRegion(id, politeness) {
        var el = document.getElementById(id);
        if (el) return el;
        el = document.createElement("div");
        el.id = id;
        el.className = "sr-only";
        el.setAttribute("aria-live", politeness);
        el.setAttribute("aria-atomic", "true");
        document.body.appendChild(el);
        return el;
    }

    function announce(text, politeness) {
        if (!text) return;
        var id = politeness === "assertive" ? ASSERTIVE_ID : POLITE_ID;
        var region = ensureRegion(id, politeness === "assertive" ? "assertive" : "polite");
        // Clear first so duplicate announcements still re-fire.
        region.textContent = "";
        setTimeout(function() {
            region.textContent = String(text);
        }, 50);
    }

    // Whether the reader's system asks for less motion: transitions and chart animations are then cut.
    function prefersReducedMotion() {
        return !!(global.matchMedia && global.matchMedia("(prefers-reduced-motion: reduce)").matches);
    }

    // Chart.js, when the page loaded it before this script: charts are drawn in place, not animated in.
    if (global.Chart && global.Chart.defaults && prefersReducedMotion()) global.Chart.defaults.animation = false;

    function accessibleChart(canvas, opts) {
        if (!canvas) return;
        opts = opts || {};
        var label = opts.label || "Chart";
        var summary = opts.summary ? label + ". " + opts.summary : label;
        canvas.setAttribute("role", "img");
        canvas.setAttribute("aria-label", summary);
    }

    function enhanceSortableHeaders(table, opts) {
        if (!table) return;
        opts = opts || {};
        var headers = table.querySelectorAll("thead th[data-sortable], thead th.sortable, thead th[data-sort-key]");
        Array.prototype.forEach.call(headers, function(th) {
            if (th.dataset.a11yEnhanced === "1") return;
            th.dataset.a11yEnhanced = "1";
            var existing = th.querySelector("a, button.th-sort-btn");
            var labelText = (existing ? existing.textContent : th.textContent).trim();
            th.textContent = "";
            var btn = document.createElement("button");
            btn.type = "button";
            btn.className = "th-sort-btn";
            btn.textContent = labelText;
            th.appendChild(btn);
            if (!th.hasAttribute("aria-sort")) th.setAttribute("aria-sort", "none");
            btn.addEventListener("click", function() {
                // Direction is updated by the caller; announce the final state after a microtask.
                setTimeout(function() {
                    var dir = th.getAttribute("aria-sort") || "none";
                    if (dir === "none") return;
                    var name = opts.colName ? opts.colName(th, labelText) : labelText;
                    announce("Sorted by " + name + ", " + dir);
                }, 0);
            });
        });
    }

    // A matrix draws one focusable cell per pair of channels: thousands of Tab stops between the top of the
    // page and its end. rovingGrid leaves one (the first cell, then the last one visited) and moves between
    // cells with the arrow keys, Home and End (the first and the last cell of the row). `group` holds the
    // cells (role="gridcell" with a tabindex, placed by x/y or cx/cy); `step` is the distance between two
    // cells. A grid with gaps is fine: an arrow goes to the next cell there is in that direction.
    function rovingGrid(group, step) {
        var cells = group.querySelectorAll('[role="gridcell"][tabindex]');
        if (!cells.length) return;
        var current = cells[0];
        for (var i = 1; i < cells.length; i++) cells[i].setAttribute("tabindex", "-1");

        function at(cell, axis) {
            return parseFloat(cell.getAttribute(axis) || cell.getAttribute("c" + axis)) || 0;
        }
        var x0 = at(current, "x"),
            y0 = at(current, "y");
        // Built at the first key: the cells of each row and of each column, in order.
        var rows = null,
            cols = null,
            places = null;

        function index() {
            rows = {};
            cols = {};
            places = new Map();
            Array.prototype.forEach.call(cells, function(cell) {
                var place = { row: Math.round((at(cell, "y") - y0) / step), col: Math.round((at(cell, "x") - x0) / step) };
                places.set(cell, place);
                (rows[place.row] = rows[place.row] || []).push(cell);
                (cols[place.col] = cols[place.col] || []).push(cell);
            });
            Object.keys(rows).forEach(function(k) { rows[k].sort(function(a, b) { return places.get(a).col - places.get(b).col; }); });
            Object.keys(cols).forEach(function(k) { cols[k].sort(function(a, b) { return places.get(a).row - places.get(b).row; }); });
        }

        function isCell(node) {
            return !!node && !!node.getAttribute && node.getAttribute("role") === "gridcell" && node.hasAttribute("tabindex");
        }

        function hold(cell) {
            if (cell === current) return;
            current.setAttribute("tabindex", "-1");
            current = cell;
            cell.setAttribute("tabindex", "0");
        }
        // A cell reached with the mouse becomes the Tab stop.
        group.addEventListener("focusin", function(event) { if (isCell(event.target)) hold(event.target); });
        group.addEventListener("keydown", function(event) {
            var cell = event.target;
            if (event.ctrlKey || event.altKey || event.metaKey || !isCell(cell)) return;
            if (!rows) index();
            var place = places.get(cell);
            if (!place) return;
            var row = rows[place.row],
                col = cols[place.col],
                next;
            switch (event.key) {
                case "ArrowLeft":
                    next = row[row.indexOf(cell) - 1];
                    break;
                case "ArrowRight":
                    next = row[row.indexOf(cell) + 1];
                    break;
                case "ArrowUp":
                    next = col[col.indexOf(cell) - 1];
                    break;
                case "ArrowDown":
                    next = col[col.indexOf(cell) + 1];
                    break;
                case "Home":
                    next = row[0];
                    break;
                case "End":
                    next = row[row.length - 1];
                    break;
                default:
                    return;
            }
            event.preventDefault();
            if (next && next !== cell) {
                hold(next);
                next.focus();
            }
        });
    }

    global.PulpitA11y = {
        announce: announce,
        prefersReducedMotion: prefersReducedMotion,
        accessibleChart: accessibleChart,
        enhanceSortableHeaders: enhanceSortableHeaders,
        rovingGrid: rovingGrid,
    };
})(window);
