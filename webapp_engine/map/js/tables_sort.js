/* exported numSortVal, initSortableTables */
// Sortable tables: every table.sortable gets a button in each column heading. The number formatters and cell
// tints this file used to hold live in format.js, loaded before it.
//
// A cell sorts on its data-sort-value, else on its text; a number written for reading ("1,234", "12.5%",
// "< 0.001", "0.012 **") still sorts as a number. Cells with no value ("—", empty) stay at the bottom whichever
// way the column is sorted. The order a reader chose is kept on the table by column label, so a page that
// rebuilds the heading and the rows of the same table (a filter, another period) shows them in that order again.
//
// A sort orders the rows' keys, then puts the rows back in one pass. Up to WINDOW_ROWS rows a table is whole in
// the page, as it always was. Above, only the rows its scrolling wrapper shows (a *window*) are in the page: the
// others are kept aside and come in as the reader scrolls, so a sort or a filter lays out some fifty rows, not
// all of them. This needs nothing from the page that built the table: its rows are taken over when it calls
// initSortableTables(). A page that would rather not build the rows at all hands PulpitTables.setRows() a
// function that makes one (channel_table.js).
//
// A table with data-row-filter="always" has a filter box above it; a windowed table has one whatever it says,
// unless its page has its own (data-row-filter="own"), because the browser's own search does not see the rows
// that are not in the page.

function numSortVal(val) {
    return val !== null && val !== undefined ? String(val) : "";
}

var SORT_HINT = "Click a column heading to sort.";
var SORT_MISSING = "—";

// The most rows a table keeps whole in the page; above, it is windowed. Whole, a table is searched by the
// browser's own find and its cells wrap; the price is the layout of every row at each sort, which grows with
// the table. Measured on the channel table (15 columns, headless Chromium, a shared machine): from the click to
// the next frame 0.06 s at 300 rows, 0.15 s at 700, 0.25 s at 1,000, 0.45 s at 2,000, 1.2 s at 5,000 and 5 s at
// 20,000, where the page takes 6 s to open. 1,000 is the last size at which a sort still answers within a quarter
// of a second; windowed, sorting takes under 0.1 s at every size.
var WINDOW_ROWS = 1000;
// Rows kept in the page beyond each edge of what the wrapper shows, so that a scroll step finds them drawn.
var WINDOW_OVERSCAN = 12;
// The height of a row before one is measured, in px.
var ROW_HEIGHT_GUESS = 31;
// A windowed table's columns are sized by a hidden row holding, for each column, its SIZER_CANDIDATES widest
// cells: the widths are then those of the whole table and do not move while scrolling. More than one, because
// a cell's text is measured in the cell's own font and a cell may hold a little more than its text.
var SIZER_CANDIDATES = 3;
// A filter's result is announced to a screen reader once the typing has paused for this long, in ms.
var FILTER_ANNOUNCE_MS = 600;
var WINDOW_NOTE = "Large table: only the rows in view are loaded, so the browser's own search does not find the others. " +
    "Use the filter to find a row. Printing gives every row the filter keeps.";

// Above a table, in this order: the page's sort hint, the table's filter box, its note on the window.
function _above(table, el, kind) {
    var anchor = table.closest(".table-responsive") || table,
        note = table._ptNote && table._ptNote.parentNode ? table._ptNote : null,
        box = table._ptFilter ? table._ptFilter.box : null,
        before = anchor;
    if (kind === "hint") before = box || note || anchor;
    else if (kind === "filter") before = note || anchor;
    anchor.parentNode.insertBefore(el, before);
}

// One visible hint per page, above its first sortable table.
function _addSortHint(table) {
    if (document.querySelector(".pt-sort-hint")) return;
    var hint = document.createElement("p");
    hint.className = "export-sort-hint pt-sort-hint";
    hint.textContent = SORT_HINT;
    _above(table, hint, "hint");
}

function _markSorted(headers, header, direction) {
    for (var i = 0; i < headers.length; i++) {
        if (headers[i] !== header) {
            headers[i].removeAttribute('data-sort-direction');
            headers[i].setAttribute('aria-sort', 'none');
        }
    }
    header.setAttribute('data-sort-direction', direction);
    header.setAttribute('aria-sort', direction === 'asc' ? 'ascending' : 'descending');
}

// Put a rebuilt table back in the order the reader had chosen, when the column is still there.
function _reapplySort(table, headers) {
    var state = table._sortState;
    if (!state) return;
    for (var j = 0; j < headers.length; j++) {
        if (headers[j].textContent.trim() === state.label) {
            _markSorted(headers, headers[j], state.direction);
            sortRows(table, j, state.direction);
            return;
        }
    }
}

// Called at load and again by every page that has just built or rebuilt a table. A table met for the first time
// (or whose heading was rewritten: table_cells.js header()) gets its heading buttons; every table has its rows
// looked at again, since the page may have replaced them.
function initSortableTables() {
    var tables = document.querySelectorAll("table.sortable"),
        table, thead, headers, i, j, changed;
    for (i = 0; i < tables.length; i++) {
        table = tables[i];
        changed = _syncRows(table);
        if (table.hasAttribute('data-sort-initialized')) {
            _syncFilter(table, changed);
            continue;
        }
        if (table.closest("[hidden], .d-none") === null && table.querySelector("tbody tr")) _addSortHint(table);
        if ((thead = table.querySelector("thead"))) {
            headers = thead.querySelectorAll("th");
            if (headers.length === 0) continue;
            table.setAttribute('data-sort-initialized', 'true');
            for (j = 0; j < headers.length; j++) {
                if (!headers[j].hasAttribute('scope')) headers[j].setAttribute('scope', 'col');
                headers[j].setAttribute('aria-sort', 'none');
                headers[j].classList.add('th-sortable');
                var btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'th-sort-btn';
                btn.textContent = headers[j].textContent;
                headers[j].textContent = '';
                headers[j].appendChild(btn);
            }
            if (table._sortListener) thead.removeEventListener("click", table._sortListener);
            table._sortListener = sortTableFunction(table);
            thead.addEventListener("click", table._sortListener);
            _reapplySort(table, headers);
        }
        _syncFilter(table, true);
    }
}
if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initSortableTables);
} else {
    initSortableTables();
}

function sortTableFunction(table) {
    return function(ev) {
        var target = ev.target;
        var trigger = target.closest && target.closest('button.th-sort-btn, a');
        if (!trigger) return;
        var header = trigger.parentNode;
        if (!header || header.tagName.toLowerCase() !== 'th') return;
        var currentDirection = header.getAttribute('data-sort-direction');
        var direction = currentDirection === 'desc' ? 'asc' : 'desc';
        _markSorted(header.parentNode.children, header, direction);
        table._sortState = { label: header.textContent.trim(), direction: direction };
        sortRows(table, siblingIndex(header), direction);
        if (window.PulpitA11y) {
            var label = trigger.textContent.trim() || 'column';
            window.PulpitA11y.announce('Sorted by ' + label + ', ' + (direction === 'asc' ? 'ascending' : 'descending'));
        }
        ev.preventDefault();
    };
}

function siblingIndex(node) {
    var count = 0;
    while ((node = node.previousElementSibling)) count++;
    return count;
}

// What a cell sorts on: {missing} for a cell with no value, else its text and, when the text reads as one, its
// number. Number() is strict ("123abc" is no number), so a column mixing words and numbers sorts as text.
// `raw` is undefined for a row that has no such cell.
function _sortKey(raw) {
    if (raw === undefined || raw === null) return { missing: true };
    raw = String(raw).trim();
    if (raw === "" || raw === SORT_MISSING) return { missing: true };
    var plain = raw.replace(/,/g, "").replace(/^<\s*/, "").replace(/[\s%*]+$/, "");
    var num = plain === "" ? NaN : Number(plain);
    return { missing: false, text: raw, num: Number.isFinite(num) ? num : null };
}

function _cellRaw(cell) {
    if (!cell) return undefined;
    var raw = cell.getAttribute("data-sort-value");
    return raw === null || raw === "" ? cell.textContent : raw;
}

// One collator for every comparison: the order of String.localeCompare with the same options, which builds one
// per call (measured on 20,000 names: 0.03 s against 0.9 s).
var _collator = new Intl.Collator("en", { numeric: true, sensitivity: "base" });

// The rows after a sort, as their places in the present order: `rawAt(place)` is what the row there sorts on.
// The sort is stable, so rows with equal values keep the order they are in (reversed when descending), and the
// rows with no value follow in that order too.
function _sortedPlaces(count, rawAt, cls, direction) {
    var present = [],
        missing = [],
        allNum = true,
        place, key;
    for (place = 0; place < count; place++) {
        key = _sortKey(rawAt(place));
        key.place = place;
        if (key.missing) missing.push(key);
        else {
            present.push(key);
            if (key.num === null) allNum = false;
        }
    }
    if (cls === "" && allNum && present.length) cls = "number";
    if (cls === "number" || cls === "date") {
        // A cell that is no number (no date) in a column of them goes with the cells that have no value.
        var usable = [];
        present.forEach(function(k) {
            var value = cls === "number" ? k.num : Date.parse(k.text);
            if (value === null || isNaN(value)) missing.push(k);
            else {
                k.value = value;
                usable.push(k);
            }
        });
        present = usable;
        present.sort(function(a, b) { return a.value - b.value; });
    } else {
        present.sort(function(a, b) { return _collator.compare(a.text, b.text); });
    }
    if (direction === "desc") present.reverse();
    return present.concat(missing).map(function(k) { return k.place; });
}

function sortRows(table, columnIndex, direction) {
    var tbody = table.querySelector("tbody"),
        th = table.querySelector("thead th:nth-child(" + (columnIndex + 1) + ")"),
        cls = "",
        win = _window(table);
    if (!tbody) return;
    if (th && th.classList.contains("date")) cls = "date";
    else if (th && th.classList.contains("number")) cls = "number";
    if (win) {
        var order = win.order;
        win.order = _sortedPlaces(order.length, function(place) { return _rowRaw(win.source, order[place], columnIndex); }, cls, direction)
            .map(function(place) { return order[place]; });
        _applyFilter(win);
        return;
    }
    var rows = table.querySelectorAll("tbody tr"),
        sorted = document.createDocumentFragment();
    _sortedPlaces(rows.length, function(place) { return _cellRaw(rows[place].children[columnIndex]); }, cls, direction)
        .forEach(function(place) { sorted.appendChild(rows[place]); });
    tbody.appendChild(sorted);
}

// ── Rows ─────────────────────────────────────────────────────────────────────
// A *source* gives a windowed table its rows without their being in the page:
//   count              how many rows
//   renderRow(i)       the <tr> of row i, in the page's first order
//   cells(i)           the text of each cell of row i, as its <td> would show it
//   sortValue(i, col)  the cell's data-sort-value ("" or null: it sorts on its text), undefined for no such cell
// The rows a page wrote itself are taken over as they are; setRows() takes a source from the page.

function _adoptedSource(tbody) {
    var rows = Array.prototype.slice.call(tbody.rows);
    return {
        count: rows.length,
        renderRow: function(i) { return rows[i]; },
        cells: function(i) {
            var out = [],
                cell = rows[i].firstElementChild;
            for (; cell; cell = cell.nextElementSibling) out.push(cell.textContent);
            return out;
        },
        cellText: function(i, col) { return rows[i].children[col].textContent; },
        sortValue: function(i, col) {
            var cell = rows[i].children[col];
            return cell ? cell.getAttribute("data-sort-value") : undefined;
        },
    };
}

function _rowRaw(source, i, col) {
    var value = source.sortValue(i, col);
    if (value === undefined) return undefined;
    if (value !== null && value !== "") return value;
    return source.cellText ? source.cellText(i, col) : source.cells(i)[col];
}

// The table's window, when it has one and the page has not replaced the rows since.
function _window(table) {
    var win = table._ptWindow;
    return win && win.top.parentNode === win.tbody && win.tbody.parentNode === table ? win : null;
}

// Rows spanning rows or columns, several bodies, a table inside a cell: such a table stays whole.
function _plainRows(table, tbody) {
    return table.tBodies.length === 1 && !tbody.querySelector("[rowspan], [colspan]") &&
        table.querySelectorAll("tbody tr").length === tbody.rows.length;
}

// Look at the table's rows again: draw those handed to setRows(), take over a long table the page wrote.
// Returns whether the rows in the page changed here.
function _syncRows(table) {
    var tbody = table.tBodies[0],
        pending = table._ptPending,
        wrap, source, i, all;
    if (!tbody || (!pending && _window(table))) return false;
    if (table._ptWindow) _closeWindow(table);
    wrap = table.closest(".table-responsive");
    if (pending) {
        table._ptPending = null;
        tbody.textContent = "";
        if (!wrap || pending.count <= WINDOW_ROWS) {
            all = document.createDocumentFragment();
            for (i = 0; i < pending.count; i++) all.appendChild(pending.renderRow(i));
            tbody.appendChild(all);
            return true;
        }
        source = pending;
    } else {
        if (!wrap || tbody.rows.length <= WINDOW_ROWS || !_plainRows(table, tbody)) return false;
        source = _adoptedSource(tbody);
    }
    _openWindow(table, tbody, wrap, source);
    return true;
}

// ── The window ───────────────────────────────────────────────────────────────

function _hiddenRow(cols) {
    var tr = document.createElement("tr"),
        td = document.createElement("td");
    tr.setAttribute("data-pt-spacer", "");
    tr.setAttribute("aria-hidden", "true");
    td.colSpan = cols || 1;
    tr.appendChild(td);
    return tr;
}

// How wide a text is in each column, one function per column: the width the browser gives it in the font of
// the column's cells, read from a row put in the table for the time of the reading. A column in a fixed-width
// font (the numbers) is ranked by its number of characters, which costs nothing.
function _columnMeasures(win) {
    var sample = win.source.count ? win.source.renderRow(0) : null,
        byFont = {},
        measures = [],
        canvas = document.createElement("canvas"),
        col, style, font;

    function byLength(text) { return text.length; }

    function measure(font) {
        var ctx = canvas.getContext ? document.createElement("canvas").getContext("2d") : null,
            seen = new Map();
        if (!ctx) return byLength;
        ctx.font = font;
        if (ctx.measureText("iiii").width === ctx.measureText("WWWW").width) return byLength;
        return function(text) {
            var width = seen.get(text);
            if (width === undefined) seen.set(text, (width = ctx.measureText(text).width));
            return width;
        };
    }
    if (!sample) return measures;
    win.tbody.appendChild(sample);
    for (col = 0; col < sample.children.length; col++) {
        style = getComputedStyle(sample.children[col]);
        font = style.fontStyle + " " + style.fontWeight + " " + style.fontSize + " " + style.fontFamily;
        measures.push(byFont[font] || (byFont[font] = measure(font)));
    }
    sample.remove();
    return measures;
}

// The row that sizes the columns: for each one, the content of its widest cells, laid out at no height.
function _sizerRow(win) {
    var source = win.source,
        measures = _columnMeasures(win),
        best = [],
        made = {},
        tr = document.createElement("tr"),
        i, col, texts, list, at, size;
    for (i = 0; i < source.count; i++) {
        texts = source.cells(i);
        for (col = 0; col < texts.length; col++) {
            list = best[col] || (best[col] = []);
            size = measures[col] ? measures[col](texts[col]) : texts[col].length;
            if (list.length === SIZER_CANDIDATES && size <= list[list.length - 1].size) continue;
            for (at = list.length; at > 0 && list[at - 1].size < size; at--);
            list.splice(at, 0, { size: size, row: i });
            if (list.length > SIZER_CANDIDATES) list.pop();
        }
    }
    tr.className = "pt-sizer";
    tr.setAttribute("data-pt-spacer", "");
    tr.setAttribute("aria-hidden", "true");
    tr.inert = true;
    for (col = 0; col < best.length; col++) {
        var td = null;
        (best[col] || []).forEach(function(candidate) {
            var row = made[candidate.row] || (made[candidate.row] = source.renderRow(candidate.row)),
                cell = row.children[col];
            if (!cell) return;
            if (!td) {
                td = cell.cloneNode(false);
                td.removeAttribute("id");
            }
            td.appendChild(_sizerItem(cell));
        });
        tr.appendChild(td || document.createElement("td"));
    }
    return tr;
}

function _sizerItem(cell) {
    var item = document.createElement("div");
    item.className = "pt-sizer-item";
    for (var node = cell.firstChild; node; node = node.nextSibling) item.appendChild(node.cloneNode(true));
    return item;
}

function _openWindow(table, tbody, wrap, source) {
    var thead = table.tHead,
        cols = thead && thead.rows.length ? thead.rows[0].cells.length : 0,
        order = [],
        i;
    for (i = 0; i < source.count; i++) order.push(i);
    var win = {
        table: table,
        tbody: tbody,
        wrap: wrap,
        source: source,
        order: order, // every row, in the order of the last sort
        view: order, // the rows the filter keeps, in that order
        terms: [],
        lower: null,
        rowHeight: ROW_HEIGHT_GUESS,
        measured: false,
        first: -1,
        last: -1,
        rendered: new Map(), // row → its <tr>, for the rows in the page
        printing: false,
    };
    tbody.textContent = "";
    table.classList.add("pt-windowed");
    win.sizer = _sizerRow(win);
    win.top = _hiddenRow(cols || win.sizer.cells.length);
    win.bottom = _hiddenRow(cols || win.sizer.cells.length);
    tbody.appendChild(win.sizer);
    tbody.appendChild(win.top);
    tbody.appendChild(win.bottom);
    table._ptWindow = win;
    if (!table._ptScroll) {
        table._ptScroll = function() {
            var live = _window(table);
            if (live) _draw(live, false);
        };
        wrap.addEventListener("scroll", table._ptScroll, { passive: true });
    }
    _observe(wrap);
    _windowNote(table, true);
    _draw(win, true);
}

function _closeWindow(table) {
    table._ptWindow = null;
    table.classList.remove("pt-windowed");
    table.removeAttribute("aria-rowcount");
    _windowNote(table, false);
}

// The height of a row, as the step from the top of one to the top of the next: the median of the rows in the
// page, which a few taller rows (a channel's charts by period, opened) do not move.
function _medianRowHeight(win) {
    var tops = [],
        steps = [],
        last = null,
        i;
    win.rendered.forEach(function(tr) {
        last = tr.getBoundingClientRect();
        tops.push(last.top);
    });
    if (tops.length === 1) return last.height;
    for (i = 1; i < tops.length; i++) steps.push(tops[i] - tops[i - 1]);
    steps.sort(function(a, b) { return a - b; });
    return steps.length ? steps[steps.length >> 1] : 0;
}

// Put in the page the rows the wrapper shows, with WINDOW_OVERSCAN more on each side, and stand the two hidden
// rows in for the others. A row that stays in view is not touched, so a link in it keeps the keyboard focus.
function _draw(win, force) {
    var total = win.view.length,
        tbody = win.tbody,
        first = 0,
        last = total,
        keep = new Map(),
        place, row, tr, next;
    if (!win.printing) {
        var shown = Math.ceil(win.wrap.clientHeight / win.rowHeight);
        first = Math.floor(win.wrap.scrollTop / win.rowHeight) - WINDOW_OVERSCAN;
        first = Math.max(0, Math.min(first, total - shown - 2 * WINDOW_OVERSCAN));
        last = Math.min(total, first + shown + 2 * WINDOW_OVERSCAN);
    }
    if (force || first !== win.first || last !== win.last) {
        for (place = first; place < last; place++) {
            row = win.view[place];
            tr = win.rendered.get(row) || win.source.renderRow(row);
            // The heading rows come first (as _rowCount numbers them).
            tr.setAttribute("aria-rowindex", (win.table.tHead ? win.table.tHead.rows.length : 0) + place + 1);
            keep.set(row, tr);
        }
        win.rendered.forEach(function(old, key) { if (!keep.has(key)) old.remove(); });
        next = win.top.nextSibling;
        keep.forEach(function(el) {
            if (el === next) next = next.nextSibling;
            else tbody.insertBefore(el, next);
        });
        win.rendered = keep;
        win.first = first;
        win.last = last;
        win.top.firstChild.style.height = (first * win.rowHeight) + "px";
        win.bottom.firstChild.style.height = ((total - last) * win.rowHeight) + "px";
        _rowCount(win);
    }
    if (!win.measured && win.rendered.size && !win.printing) {
        var height = _medianRowHeight(win);
        if (height > 0) {
            win.measured = true;
            if (Math.abs(height - win.rowHeight) > 0.05) {
                win.rowHeight = height;
                _draw(win, true);
            }
        }
    }
}

// What a screen reader is told of a table most of whose rows are not in the page: how many there are, and the
// place of each (aria-rowindex, set as a row is drawn). The heading is counted, and the footer.
function _rowCount(win) {
    var table = win.table,
        heads = table.tHead ? table.tHead.rows : [],
        feet = table.tFoot ? table.tFoot.rows : [],
        i;
    table.setAttribute("aria-rowcount", heads.length + win.view.length + feet.length);
    for (i = 0; i < heads.length; i++) heads[i].setAttribute("aria-rowindex", i + 1);
    for (i = 0; i < feet.length; i++) feet[i].setAttribute("aria-rowindex", heads.length + win.view.length + i + 1);
}

function _eachWindow(root, fn) {
    var tables = root.querySelectorAll("table.pt-windowed"),
        i, win;
    for (i = 0; i < tables.length; i++)
        if ((win = _window(tables[i]))) fn(win);
}

// The row height is measured again when the wrapper changes size and when the fonts arrive.
function _remeasure(root) {
    _eachWindow(root, function(win) {
        win.measured = false;
        _draw(win, false);
    });
}

// Printing: every row the filter keeps goes into the page for the time of the print.
function _printing(on) {
    _eachWindow(document, function(win) {
        win.printing = on;
        if (!on) win.measured = false;
        _draw(win, true);
    });
}
window.addEventListener("beforeprint", function() { _printing(true); });
window.addEventListener("afterprint", function() { _printing(false); });
if (document.fonts && document.fonts.ready) document.fonts.ready.then(function() { _remeasure(document); });

function _windowNote(table, on) {
    var note = table._ptNote;
    if (!on) {
        if (note) note.hidden = true;
        return;
    }
    if (!note) {
        note = document.createElement("p");
        note.className = "export-sort-hint pt-window-note";
        note.textContent = WINDOW_NOTE;
        _above(table, note, "note");
        table._ptNote = note;
    }
    note.hidden = false;
}

// ── The filter box ───────────────────────────────────────────────────────────
// Type to keep the rows whose text holds every word typed, whatever the case. The box stays when the page
// rebuilds the table (another period), and what was typed applies to the new rows.

function _terms(text) {
    return text.toLowerCase().split(/\s+/).filter(Boolean);
}

function _holds(lower, terms) {
    for (var i = 0; i < terms.length; i++)
        if (lower.indexOf(terms[i]) === -1) return false;
    return true;
}

function _rowLower(tr) {
    if (tr._ptLower === undefined) {
        var texts = [];
        for (var cell = tr.firstElementChild; cell; cell = cell.nextElementSibling) texts.push(cell.textContent);
        tr._ptLower = texts.join("\t").toLowerCase();
    }
    return tr._ptLower;
}

// A windowed table: the rows the filter keeps, in the order of the last sort, then the rows in view again.
function _applyFilter(win) {
    var terms = win.terms,
        source = win.source,
        i;
    if (!terms.length) win.view = win.order;
    else {
        if (!win.lower) {
            win.lower = [];
            for (i = 0; i < source.count; i++) win.lower.push(source.cells(i).join("\t").toLowerCase());
        }
        var lower = win.lower;
        win.view = win.order.filter(function(row) { return _holds(lower[row], terms); });
    }
    _draw(win, true);
}

// Returns [rows kept, rows].
function _filterRows(table, text) {
    var terms = _terms(text),
        win = _window(table);
    if (win) {
        win.terms = terms;
        _applyFilter(win);
        return [win.view.length, win.order.length];
    }
    var rows = table.tBodies[0] ? table.tBodies[0].rows : [],
        kept = 0,
        i, keep;
    for (i = 0; i < rows.length; i++) {
        keep = !terms.length || _holds(_rowLower(rows[i]), terms);
        if (rows[i].hidden === keep) rows[i].hidden = !keep;
        if (keep) kept++;
    }
    return [kept, rows.length];
}

var _filterBoxes = 0;

function _filterBox(table) {
    var name = table.getAttribute("aria-label") || "",
        id = "pt-filter-" + (++_filterBoxes),
        box = document.createElement("div"),
        label = document.createElement("label"),
        input = document.createElement("input"),
        clear = document.createElement("button"),
        count = document.createElement("span"),
        announce = null;
    box.className = "pt-filter";
    box.setAttribute("role", "search");
    box.setAttribute("aria-label", name ? "Filter the table " + name : "Filter the table");
    label.className = "pt-filter-label";
    label.htmlFor = id;
    label.textContent = "Filter rows";
    input.type = "search";
    input.id = id;
    input.className = "form-control form-control-sm pt-filter-input";
    input.placeholder = "Type to keep the rows that match…";
    input.autocomplete = "off";
    input.spellcheck = false;
    input.setAttribute("aria-describedby", id + "-count");
    clear.type = "button";
    clear.className = "btn btn-sm btn-outline-secondary pt-filter-clear";
    clear.textContent = "Clear";
    clear.hidden = true;
    count.className = "pt-filter-count";
    count.id = id + "-count";
    box.appendChild(label);
    box.appendChild(input);
    box.appendChild(clear);
    box.appendChild(count);

    // Counts as format.js writes them, on a page that loads it (every page of an export does).
    var fmtInt = window.fmtInt || String;

    function apply(quiet) {
        var result = _filterRows(table, input.value),
            active = input.value.trim() !== "",
            text = active ? fmtInt(result[0]) + " of " + fmtInt(result[1]) + " rows" : "";
        count.textContent = text;
        clear.hidden = !active;
        clearTimeout(announce);
        if (quiet || !window.PulpitA11y) return;
        announce = setTimeout(function() {
            window.PulpitA11y.announce(active ? text + " shown" : "Filter cleared, " + fmtInt(result[1]) + " rows shown");
        }, FILTER_ANNOUNCE_MS);
    }
    input.addEventListener("input", function() { apply(false); });
    input.addEventListener("keydown", function(ev) {
        if (ev.key !== "Escape" || input.value === "") return;
        input.value = "";
        apply(false);
        ev.preventDefault();
    });
    clear.addEventListener("click", function() {
        input.value = "";
        apply(false);
        input.focus();
    });
    _above(table, box, "filter");
    return { box: box, input: input, apply: apply };
}

// The filter box of a table that is to have one, and what is typed in it applied to rows that have changed.
function _syncFilter(table, changed) {
    var mode = table.getAttribute("data-row-filter"),
        wanted = mode === "always" || (mode !== "own" && !!_window(table)),
        filter = table._ptFilter;
    if (!wanted) {
        if (filter && !filter.box.hidden) {
            filter.box.hidden = true;
            filter.input.value = "";
        }
        return;
    }
    if (!filter) filter = table._ptFilter = _filterBox(table);
    filter.box.hidden = false;
    if (filter.input.value.trim() !== "" && (changed || !_window(table))) filter.apply(true);
}

// ── Sizes ────────────────────────────────────────────────────────────────────
// A windowed table is drawn again when its wrapper changes size (a window resized, a section opened): the
// number of rows in view has changed, and perhaps their height.
var _sizes = window.ResizeObserver ? new ResizeObserver(function(entries) {
    entries.forEach(function(entry) { _remeasure(entry.target); });
}) : null;

function _observe(wrap) {
    if (!_sizes || wrap._ptObserved) return;
    wrap._ptObserved = true;
    _sizes.observe(wrap);
}

// ── For the pages ────────────────────────────────────────────────────────────
window.PulpitTables = {
    WINDOW_ROWS: WINDOW_ROWS,
    // Give `table` its rows as a source (see "Rows"), in place of writing them into its <tbody>; then call
    // initSortableTables(), as after any rebuild. Up to WINDOW_ROWS rows they are all drawn there and then.
    setRows: function(table, source) {
        table._ptPending = source;
    },
    // Whether only a window of the table's rows is in the page.
    windowed: function(table) {
        return !!_window(table);
    },
    // A windowed table's columns are sized by its longest cells: keep them at least as wide as this row's are
    // now (a row whose cells have grown since it was drawn).
    keepWidths: function(tr) {
        var win = tr.parentNode && tr.parentNode.parentNode ? _window(tr.parentNode.parentNode) : null;
        if (!win) return;
        for (var col = 0; col < tr.children.length && col < win.sizer.children.length; col++) {
            win.sizer.children[col].appendChild(_sizerItem(tr.children[col]));
        }
    },
    // The text of the cells (tab-separated) of every row the filter keeps, in the order shown, for a windowed
    // table; null for a whole one, whose rows are all in the page.
    viewTexts: function(table) {
        var win = _window(table);
        return win ? win.view.map(function(row) { return win.source.cells(row).join("\t"); }) : null;
    },
};
