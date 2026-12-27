---
paths:
  - "webapp_engine/map/graph.html"
  - "webapp_engine/map/graph3d.html"
  - "webapp_engine/map/css/graph.css"
  - "webapp_engine/map/css/a11y.css"
  - "webapp_engine/map/js/a11y.js"
  - "webapp/static/webapp/js/a11y.js"
  - "webapp_engine/map/js/equivalence_matrix.js"
  - "webapp_engine/map/js/consensus_matrix.js"
  - "webapp_engine/tests_export_a11y.py"
---

# The export on a phone, with a keyboard, with a screen reader

The target is WCAG 2.2 AA on every page of an export, in both themes and in every state a reader reaches. There is no browser in the suite: `webapp_engine/tests_export_a11y.py` pins in the sources what a browser check (axe-core, a 390×844 touch screen, a keyboard walk) found. Described for readers in `docs/export-formats.md` § *Keyboard, screen reader and phone*.

**Both map pages** (`graph.html`, `graph3d.html` — same body structure, keep them in step):
- viewport `width=device-width, initial-scale=1`: never `user-scalable=no` / `maximum-scale` (the page must stay zoomable). The map keeps its own gestures through `touch-action: none` on `.sigma-expand, #canvas-container` (graph.css): a pinch on the canvas zooms the map, a pinch on a panel or a dialog zooms the page.
- order of the body: two skip links (to the map, to its controls) → top bar → the sr-only summary with the one `h1#map-title` → the map (`main`) → `#graph-info-bar` (`role="group"`, not `status`: its chips are controls) → `#map-dock` holding `nav#menu_container` and `aside#infobar` → the two live regions (`#a11y-live-polite`, `#a11y-live-assertive`, in the page from the start; `PulpitA11y.announce` writes there).
- `#loading_modal` carries `data-bs-focus="false"`: a dialog that takes the focus and then goes leaves the first Tab at the end of the page.
- the panel: `.infobar-head` (close button first, `h2#node_label` with `tabindex="-1"` as the place the focus lands), the three lists `ul.node-list role="list" aria-labelledby=<its heading>`; the search field is `type="search"` with an `aria-label`, results in `section#results`.

**2D map** (`graph.js`): `#sigma-canvas` is `tabindex="0" role="application" aria-roledescription="map"`, named by the `h1`, described by `p#map-keys` (hidden until the canvas has `:focus-visible`). `map_keydown`: arrows pan by `KEY_PAN_SHARE` of the view, `+` `-` by `KEY_ZOOM_FACTOR`, `0` resets, `N`/`P`/`Home`/`End` step through `ranked_nodes()` (the size measure, descending, then the name), `Enter` moves the focus to the panel's heading, `/` opens the search, `Escape` → `close_panel()` (focus back on the canvas). A key with Ctrl/Alt/Meta is left alone. Every way of selecting ends in `announce_selection` (name, place in the order when stepped, the three counts); `choose_node` also brings the channel into the part of the map no panel covers (`bring_into_view`, `uncovered_view`; a click leaves the camera alone except when the panel is a sheet, `panel_is_sheet`). A channel in a list is a `<button class="node-link" data-node-id>` whose group is said in an `.sr-only` span (the coloured dot is `aria-hidden`); a search result closes the dialog and the focus moves to `#node_label` after Bootstrap returned it to the trigger (`hidden.bs.modal`, then a `setTimeout`). The period switcher is a group of `aria-pressed` buttons, not a listbox. `reduce_motion` / `motion_ms()` cut the camera and the period transitions. `window.PulpitMap` (`zoom`, `camera`, `selected`, `nodes`, `ranked`, `nodeViewport`) is read-only, for checks from outside. How the map holds its channels and edges and tells sigma what changed (the panel and the lists read `node_records`, not attributes of the graph): `[map-2d]`.

**3D map**: its keys, announcements and focus ring are `graph3d.js`'s own (`CANVAS_LABEL`, `init_canvas_keyboard`); the page only supplies the structure above. Its *About* dialog repeats the keys: change them together.

**graph.css**: `--c-soft-alpha` (0.72) is the opacity of secondary text — the least that keeps 4.5:1 on every surface of the four map themes is 0.68 (light theme, a pressed period button); `--c-target-min` 24 px (WCAG 2.5.8), `--c-target-touch` 44 px for the main controls on a small screen. Share buttons use darkened brand colours (white text at 4.5:1). Small screens: `max-width: 640px` — `#map-dock` is fixed to the bottom, column-reverse: the controls as a bar, the periods above them, the panel a sheet of at most 55 % of the height above both, the Contents menu as wide as the screen; `max-height: 500px` (a phone on its side) — the controls as a row at the bottom left, the panel stays a column. Above both, the desktop layout is untouched.

**a11y.css** (the export's; the web app has a shorter copy, its `a11y.js` offers the same functions — `SharedHelpersTests`): `--focus-ring` is the one colour of the focus indicator (`--accent` on the pages; `--c-sidebar-accent` on the maps, indigo inside dialogs and menus) and the outline is put back on Bootstrap's controls, whose own halo is under 3:1, and forced (`!important`) on links, buttons, summaries and `role=button|tab`, so that a page's own `outline: none` on a focused control cannot hide it; `@media (prefers-reduced-motion: reduce)` cuts every transition and animation but the spinner. `a11y.js`: `announce`, `prefersReducedMotion` (also turns Chart.js animation off when Chart.js is loaded first), `accessibleChart` (a chart is `role="img"` with a summary in its label — the screen-reader data tables were removed on purpose), `enhanceSortableHeaders`, `rovingGrid(group, step)`.

**The other pages**: `page.js` makes a scroll box without a control inside focusable and named (`data-scroll-region`); `site.css` keeps breadcrumb links and Contents items at 24 px. The alluvial diagram's `svg` is a `group` (an `img` would hide its ribbon buttons). The matrices (`equivalence_matrix.js`, `consensus_matrix.js`) are an ARIA `grid`: `svg[role=grid]` → `g[role=rowgroup]` → one `g[role=row]` per row that has a cell → the `gridcell` marks; `rovingGrid` leaves one Tab stop for the whole matrix (it was one per cell: 44,850 for 300 channels) and moves between cells with the arrows, Home and End, skipping the gaps of a sparse grid. axe does not finish on a matrix of that size: the check runs without the cells and samples 300 of them.
