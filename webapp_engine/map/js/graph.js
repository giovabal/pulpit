import { DEFAULT_STYLES, Sigma } from 'sigma';
import Graph from 'graphology';
import { layerBorder } from '@sigma/node-border';
import { extremityArrow, pathCurved, pathLine, sdfCircle } from 'sigma/rendering';
import { measure_label, strategy_label, layout_label, layout_long_label, LABELS_MODE_LABELS, THEME_LABELS } from './labels.js';
import { ENV_DEPTH_KEY, envDepthLabel, groupLabelOf, inFilterGroup, initialMapTheme, isCompareDataDir, legendGroups, mergeColorings, periodDataDir, readTimeline, rememberMapTheme } from './utils.js';
import { escHtml, fetchJson, fetchJsonOrNull, buildCommunityColorMaps, makeEdgeWidthScale, arrMin, arrMax } from './utils.js';

// =============================================================================
// Measure and strategy tooltips
// =============================================================================

var BASE_MEASURE_KEYS = { 'in_deg': true, 'out_deg': true, 'fans': true, 'messages_count': true };

// Shorthand for document.getElementById
function el(id) { return document.getElementById(id); }

// =============================================================================
// State
// =============================================================================

var loading_modal_bs = null;
var accessory_data = null;
var active_strategy = null;
var community_color_maps = {}; // { strategyKey: { communityLabel: hexColor } }
var community_strategy_data = {}; // { strategyKey: { groups: [...] } } — strategies + runtime-coloured colourings
var community_payload = null; // the raw communities.json of the current data dir (re-coloured on theme change)
var graph_loaded = false;
var accessory_loaded = false;
var is_graph_completely_rendered = false;
var current_data_dir = window.DATA_DIR || 'data/';
var base_data_dir = window.DATA_DIR || 'data/';

// Per-period data directory for this page's base layer: data/ → data_<key>/,
// data_coordination/ → data_coordination_<key>/ (a period key: 2024, 2024Q1, 2024-03).
function year_data_dir(year) {
    return year === 'all' ? base_data_dir : periodDataDir(base_data_dir, year);
}
// Up to this many periods are all preloaded at startup; beyond it (a quarterly or monthly timeline) only
// the full range is, and each period loads on demand with its neighbours prefetched.
var PRELOAD_LIMIT = 12;
// And only on a map of no more channels than this. Reading a period ahead is what makes its transition start
// at once, and it is paid behind the loading dialog, before the map first shows: a period of a generated map
// of 2,000 channels and 30,000 edges is 2.6 MB of JSON, twelve of them 31 MB; at 5,000 channels and 75,000
// edges, 6.5 MB each and 78 MB. Above it the periods load on demand too, and only the whole range, the period
// on show and its two neighbours are kept (trim_period_cache): a switch then waits for one period's files
// (a quarter of a second more at 5,000 channels, read from the same machine).
var PRELOAD_MAX_CHANNELS = 2000;
var _period_labels = {}; // period key → display label
var is_year_switch = false;
var active_year = null;
var animation_frame_id = null;
var year_cache = {}; // data_dir → { pos, ch, comm }: the periods read ahead, pos as compact_positions keeps it
var period_fetches = {}; // data_dir → { pos, ch, comm } promises: each file of a period is asked for once
var periods_on_demand = false; // a map over PRELOAD_MAX_CHANNELS: see trim_period_cache
var transition_serial = 0; // counts the period transitions, so that the end of one a later one replaced is dropped
var year_sequence = []; // ['all', '2021', '2022', …] built by init_year_switcher
var _year_switcher_inited = false;
var layout_cache = {}; // '<algo>:<data_dir>' → position data
var active_layout = 'fa2';
var active_theme = 'dark';
var colored_edges = true;
var show_edge_weight = false; // off by default; maps edge weight → line thickness
var show_edge_arrows = false; // off by default; draws an arrowhead at each edge's target
var edge_opacity = 0.25; // live edge alpha; re-syncs to the style's value on style change, overridable by the opacity slider
var selected_node = null; // the channel whose panel is open
var panel_counts = { mutual: 0, cited_by: 0, cites: 0 }; // what the open panel's three lists hold
var rank_cache = { key: '', ids: [], settled: false }; // the channels in the order N and P walk them

// The keyboard on the map. A press of an arrow key moves the view by this share of what it shows, a press of
// + or - multiplies the zoom by KEY_ZOOM_FACTOR.
var KEY_PAN_SHARE = 0.15;
var KEY_ZOOM_FACTOR = 1.5;
// A channel chosen from a list or with the keyboard is brought into view when it lies outside the part of
// the map no panel covers, or within this many pixels of its edge.
var IN_VIEW_MARGIN = 24;
// The camera's move to it, in milliseconds (none when the reader asked for reduced motion).
var IN_VIEW_MS = 250;
var reduce_motion = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : { matches: false };

// A transition's duration: none for a reader who asked for reduced motion.
function motion_ms(ms) { return reduce_motion.matches ? 0 : ms; }

function announce(text) { if (window.PulpitA11y) window.PulpitA11y.announce(text); }

// Sigma edge `size` units for the weighted-edge view. Sigma floors rendered
// thickness at MIN_EDGE_THICKNESS, so the thinnest edges still read; the
// max stays well below node sizes (1.5–15) so heavy edges are obvious without
// swamping the graph. EDGE_WEIGHT_BASE_SIZE is the fallback when a graph has no
// weight spread (e.g. the unweighted edge-weight strategy).
var EDGE_WEIGHT_MIN_SIZE = 0.5;
var EDGE_WEIGHT_MAX_SIZE = 7.0;
var EDGE_WEIGHT_BASE_SIZE = 2.5;

// Curvature of every edge in the curved styles (see edge_path).
// The curved path offsets the control point perpendicular to source→target, so
// the same value lands a two-way tie's A→B and B→A on opposite arcs — they bow
// apart and each direction reads as its own edge — while a one-way edge is a single
// arc. The straight styles ignore this and superpose a two-way tie's two edges.
var EDGE_CURVATURE = 0.25;

// Share of a node's radius taken by its border ring, in the theme's border colour. The border layer
// cannot draw a ring thinner than about a pixel (it tints the whole node instead), so a node
// smaller than NODE_BORDER_MIN_SIZE carries none: below it sigma 3's ring was too thin to see.
var NODE_BORDER_SHARE = 0.1;
var NODE_BORDER_MIN_SIZE = 5;

// The thinnest an edge is drawn, in pixels. Sigma 4 draws a thin edge as an unbroken line where
// sigma 3 left gaps along its curves, so its own default (1.7) covers more of the canvas: 1.5 keeps
// the map as dense as it was.
var MIN_EDGE_THICKNESS = 1.5;

// An edge at the minimum thickness is drawn at this share of its colour's brightness, a thicker one
// nearer its true colour (edge_shade). Sigma 3 drew the soft rim of a translucent edge darker
// than its core — on a thin edge the rim is all of it — and the styles' colours and opacities were
// tuned on that look, which also keeps pale edges visible on the light canvases. Sigma 4 draws an
// edge in its true colour throughout, so the shade is applied here, as the edges are drawn.
var THIN_EDGE_SHADE = 0.65;

// The box drawn behind a hovered node and its label, in the theme's hover colour.
var HOVER_PADDING = 2;
var HOVER_SHADOW_BLUR = 8;
var HOVER_SHADOW_COLOR = 'rgba(0, 0, 0, 0.4)';

// =============================================================================
// Sigma and graph instances
// sigma 4.x: `Sigma` draws a graphology `Graph` from primitives (what can be drawn)
// and styles (how each node and edge is drawn, read from its attributes)
// =============================================================================

var app_settings = {
    container: 'sigma-canvas',
    container_background_color: 'rgba(17, 34, 51, 1)',
    fade_color: 'rgba(27, 44, 61, .75)'
};

el(app_settings.container).style.backgroundColor = app_settings.container_background_color;

// =============================================================================
// Theme definitions
// =============================================================================

var THEMES = {
    dark: {
        label: 'Dark',
        canvas: 'rgba(17, 34, 51, 1)',
        fade: 'rgba(27, 44, 61, .75)',
        labelColor: '#ffffff',
        edgeOpacity: 0.25,
        curveEdges: true,
        defaultEdgeColor: '#484848',
        nodeBorderSize: 0,
        nodeBorderColor: '#000000',
        hoverFill: '#111111',
        cssVars: {
            // Sidebar accent uses indigo-300 — same Pulpit brand hue used app-wide,
            // shifted lighter so it stays readable on the dark navy panel.
            '--c-fg-raw': '255, 255, 255',
            '--c-logo-filter': 'invert(1)',
            '--c-panel-bg': 'rgba(8, 24, 40, 0.55)',
            '--c-sidebar-bg': '#0d2035',
            '--c-sidebar-accent': '#a5b4fc',
            '--c-year-menu-bg': 'rgba(8, 24, 40, 0.96)',
            '--c-year-menu-shadow': 'rgba(0, 0, 0, 0.5)',
            '--c-accordion-arrow': 'invert(1)',
        },
    },
    light: {
        label: 'Light',
        canvas: 'rgba(240, 244, 248, 1)',
        fade: 'rgba(180, 195, 210, .75)',
        labelColor: '#1a2a3a',
        edgeOpacity: 0.30,
        curveEdges: true,
        defaultEdgeColor: '#aaaaaa',
        nodeBorderSize: 0.08,
        nodeBorderColor: 'rgba(255,255,255,0.8)',
        hoverFill: '#cddaeb',
        cssVars: {
            '--c-fg-raw': '20, 35, 60',
            '--c-logo-filter': 'none',
            '--c-panel-bg': 'rgba(220, 232, 246, 0.78)',
            '--c-sidebar-bg': '#dce8f4',
            '--c-sidebar-accent': '#4338ca',
            '--c-year-menu-bg': 'rgba(215, 230, 245, 0.97)',
            '--c-year-menu-shadow': 'rgba(0, 0, 0, 0.12)',
            '--c-accordion-arrow': 'none',
        },
    },
    minimal: {
        label: 'Minimal',
        canvas: 'rgba(255, 255, 255, 1)',
        fade: 'rgba(210, 210, 210, .75)',
        labelColor: '#333333',
        edgeOpacity: 0.18,
        curveEdges: false,
        defaultEdgeColor: '#cccccc',
        nodeBorderSize: 0.15,
        nodeBorderColor: '#ffffff',
        hoverFill: '#eeeeee',
        cssVars: {
            '--c-fg-raw': '30, 30, 30',
            '--c-logo-filter': 'none',
            '--c-panel-bg': 'rgba(248, 248, 248, 0.82)',
            '--c-sidebar-bg': '#f4f4f4',
            '--c-sidebar-accent': '#4f46e5',
            '--c-year-menu-bg': 'rgba(248, 248, 248, 0.97)',
            '--c-year-menu-shadow': 'rgba(0, 0, 0, 0.10)',
            '--c-accordion-arrow': 'none',
        },
    },
    print: {
        label: 'Print',
        canvas: 'rgba(255, 255, 255, 1)',
        fade: 'rgba(200, 200, 200, .75)',
        labelColor: '#000000',
        edgeOpacity: 0.15,
        curveEdges: false,
        defaultEdgeColor: '#999999',
        nodeBorderSize: 0.20,
        nodeBorderColor: '#222222',
        hoverFill: '#eeeeee',
        cssVars: {
            // Print stays monochrome — black accent reads identically on b&w printers.
            '--c-fg-raw': '0, 0, 0',
            '--c-logo-filter': 'none',
            '--c-panel-bg': 'rgba(255, 255, 255, 0.90)',
            '--c-sidebar-bg': '#ffffff',
            '--c-sidebar-accent': '#000000',
            '--c-year-menu-bg': 'rgba(255, 255, 255, 0.99)',
            '--c-year-menu-shadow': 'rgba(0, 0, 0, 0.15)',
            '--c-accordion-arrow': 'none',
        },
    },
};

// =============================================================================
// Sigma and graph instances
// =============================================================================

// The thickness sigma gives an edge that has none of its own (sigma's size units; drawn at MIN_EDGE_THICKNESS).
var EDGE_DEFAULT_SIZE = 0.5;

// An edge between two channels takes the mean of their colours, darkened to this share.
var EDGE_BLEND_DARKEN = 0.75;

// What a channel and an edge are drawn in when the data file gives them no colour.
var NODE_FILE_RGB = 0x808080;
var EDGE_FILE_RGB = 0x484848;
// And a channel whose group has no colour in the colouring on show.
var NODE_GROUP_RGB = 0xcccccc;

// The edges' colours, thicknesses, paths and arrowheads are written straight into the typed arrays sigma
// uploads to the GPU (paint_edges), where sigma's own way is an attribute on each edge and a redraw of that
// edge. Measured on a map of 5,000 channels and 75,000 edges, headless Chromium: one pass of attributes takes
// 200 to 250 ms, and a change of colouring made three; the direct pass takes 1 to 3 ms. `false` draws the
// edges sigma's way, which is also what happens by itself when sigma's arrays are not found where version
// 4.1.3 keeps them (direct_edge_access): slower, the same picture.
var EDGE_WRITES_DIRECT = true;

// The curved path without its `spread`: sigma would otherwise bow a two-way tie's two edges itself,
// half as far apart and on sides that depend on which edge was added first. Left alone, every edge
// takes EDGE_CURVATURE and a direction always bows to the same side.
var curved_path = Object.assign(pathCurved(), { spread: null });

// The graph sigma draws. It is never edited item by item: install_graph builds the next one away from sigma
// and hands it over whole.
var graph = new Graph({ type: 'directed', multi: false });
var sigma_instance = new Sigma(graph, el(app_settings.container), {
    settings: {
        itemSizesReference: 'screen', // node and edge sizes are pixels at the default zoom
        minEdgeThickness: MIN_EDGE_THICKNESS,
        labelRenderedSizeThreshold: 8,
        renderEdgeLabels: false,
        hideEdgesOnMove: true,
        minCameraRatio: 0.03125,
        maxCameraRatio: 20,
    },
    primitives: {
        nodes: {
            shapes: [sdfCircle()],
            variables: { borderColor: { type: 'color', default: 'transparent' } },
            // A ring in the border colour around the fill.
            layers: [
                layerBorder({
                    borders: [
                        { size: NODE_BORDER_SHARE, color: { attribute: 'borderColor' }, mode: 'relative' },
                        { size: 0, color: { attribute: 'color' }, fill: true },
                    ],
                }),
            ],
        },
        // Self-loops get no path of their own: every edge pays the vertex cost of the heaviest path.
        edges: { paths: [pathLine(), curved_path], extremities: [extremityArrow()] },
    },
    // Every value is read from an attribute, none computed by a function: sigma evaluates a style with a
    // function again for every channel each time the pointer enters or leaves one, or the camera starts or
    // stops moving. What a theme, a size or a selection changes is written on the channel (node_attributes).
    styles: {
        nodes: [
            DEFAULT_STYLES.nodes, {
                color: { attribute: 'color', defaultValue: '#333' },
                size: { attribute: 'size', defaultValue: 2 },
                // The channels are drawn in the order of the data file, the later above the earlier (install_graph).
                zIndex: { attribute: 'zIndex', defaultValue: 0 },
                borderColor: { attribute: 'ringColor', defaultValue: 'transparent' },
                labelFont: 'bold sans-serif',
                labelSize: 12,
                labelColor: { attribute: 'labelColor', defaultValue: '#ffffff' },
                backdropColor: { attribute: 'hoverFill', defaultValue: '#111111' },
                backdropShadowColor: HOVER_SHADOW_COLOR,
                backdropShadowBlur: HOVER_SHADOW_BLUR,
                backdropPadding: HOVER_PADDING,
            },
        ],
        // Read only when the edges are drawn sigma's way (paint_edges_by_attribute); written directly, the
        // edges carry no attribute and sigma's defaults are painted over.
        edges: [
            DEFAULT_STYLES.edges, {
                color: { attribute: 'drawnColor', defaultValue: '#484848' },
                size: { attribute: 'size', defaultValue: EDGE_DEFAULT_SIZE },
                path: { attribute: 'path', defaultValue: 'curved' },
                head: { attribute: 'head', defaultValue: 'none' },
                curvature: EDGE_CURVATURE,
            },
        ],
    },
});

// =============================================================================
// What the map shows
// The channels and the edges of the period on show are kept in arrays, by index. What a control changes — a
// colour, a size, which channels are faded — is written there, and from there to sigma: the attributes of
// the channels that changed (refresh_nodes), the edges in one pass over typed arrays (paint_edges). No
// attribute is set edge by edge on the graph: each such call is an event that sigma answers by drawing that
// edge again.
// =============================================================================

var node_ids = []; // channel index → id, in the order the channels are drawn (the graph's)
var node_index = new Map(); // id → channel index
var node_records = []; // → its record of channels.json (name, measures, groups): read where it is, never copied
var node_attrs = []; // → what sigma draws it from: see node_attributes
var node_rgb = new Uint32Array(0); // → its own colour, 0xRRGGBB: its group's, or the data file's
var node_dim = new Uint8Array(0); // → 1 while a selection or a group filter leaves it faded
var node_fade = app_settings.fade_color; // the fade colour the faded channels were given
var edge_source = new Uint32Array(0); // edge index → channel index of the citing channel; edges in the graph's order
var edge_target = new Uint32Array(0); // → of the cited one
var edge_weight = new Float64Array(0);
var edge_file_rgb = new Uint32Array(0); // → the colour the data file gives it, 0xRRGGBB
var edge_size = new Float64Array(0); // → its thickness, in sigma's size units (size_edges)
var edge_rgba = new Uint32Array(0); // → its colour as drawn, packed as sigma packs one (compute_edge_colors)
var edge_slot = new Int32Array(0); // → its row in sigma's edge data texture
var edge_position = new Int32Array(0); // → its place in sigma's edge program
var edges_mapped = false; // whether the two arrays above are of the graph on show
var edges_painted_generation = -1; // sigma's count of rewrites of its edge buffer, as paint_edges left it
var edges_painted_program = null; // and the edge program it counted them on (sigma makes another after a lost context)
var edge_width_scale = null; // weight → thickness for the period on show, made when first asked for
// Until a colouring is applied the edges are drawn in the data file's colours, then in their two channels'.
var edges_from_file = true;
// The edges were last coloured by a selection or a group filter: one between two channels left in colour
// takes its own colour, even when the edges are plain, the others the fade colour. A repaint of the edges
// alone (theme, plain edges, opacity) ends it and leaves the channels as they are, as the map always did.
var edges_highlighted = false;

var _rgb_css = new Map(); // 0xRRGGBB → 'rgb(r,g,b)': a few colours shared by every channel
var _rgba_css = new Map(); // packed colour → 'rgba(r,g,b,a)', for edges drawn sigma's way

function rgb_css(rgb) {
    var css = _rgb_css.get(rgb);
    if (css === undefined) {
        css = 'rgb(' + (rgb >> 16 & 255) + ',' + (rgb >> 8 & 255) + ',' + (rgb & 255) + ')';
        _rgb_css.set(rgb, css);
    }
    return css;
}

// 'r,g,b' as the data files write a colour → 0xRRGGBB, `fallback` when there is none.
function file_rgb(text, fallback) {
    var m = text ? /(\d+)[,\s]+(\d+)[,\s]+(\d+)/.exec(text) : null;
    return m ? (+m[1] & 255) << 16 | (+m[2] & 255) << 8 | (+m[3] & 255) : fallback;
}

function hex_rgb(hex) {
    var parts = hex_to_rgb_parts(hex);
    return parts[0] << 16 | parts[1] << 8 | parts[2];
}

// An alpha as sigma stores one: a byte, its lowest bit kept for sigma's own use.
function alpha_byte(alpha) {
    return (alpha * 255 | 0) & 0xfe;
}

// What sigma draws a channel from. `ringColor` is the colour of its border ring: the theme's from
// NODE_BORDER_MIN_SIZE up, the channel's own below (no ring), so it follows the size, the colour and the theme.
function node_attributes(x, y, size, color, label, theme) {
    return {
        x: x,
        y: y,
        size: size,
        color: color,
        ringColor: size >= NODE_BORDER_MIN_SIZE ? theme.nodeBorderColor : color,
        label: label,
        labelColor: theme.labelColor,
        hoverFill: theme.hoverFill,
    };
}

function ring_color(attributes, theme) {
    return attributes.size >= NODE_BORDER_MIN_SIZE ? theme.nodeBorderColor : attributes.color;
}

function current_theme() { return THEMES[active_theme] || THEMES.dark; }

// Tell sigma which channels changed: their attributes were written in place (no event per attribute), and
// sigma reads them again, in time proportional to their number. `resized`: a size changed, so sigma also
// places the labels again.
function refresh_nodes(ids, resized) {
    if (!ids.length) return;
    try {
        sigma_instance.refresh({ partialGraph: { nodes: ids }, skipIndexation: !resized, schedule: true });
    } catch (err) {
        // Sigma has not placed these channels yet (it places nothing while its WebGL context is lost) and
        // refuses to redraw one in place: it reads them when it next places them all.
        sigma_instance.refresh({ partialGraph: { nodes: ids }, skipIndexation: false, schedule: true });
    }
}

// The same for every channel after a step of a transition (positions, sizes), drawn in this frame. The edges
// follow by themselves: sigma draws an edge from its two channels' places.
function redraw_nodes() {
    sigma_instance.refresh({ partialGraph: { nodes: node_ids }, skipIndexation: false, schedule: false });
}

// Fade every channel that `kept` (one byte per channel) leaves out, and the edges with them; null fades none.
// Only the channels whose state changes are written. `edges_stay_highlighted`: see the group filter.
function set_dimming(kept, edges_stay_highlighted) {
    var theme = current_theme();
    var fade = app_settings.fade_color;
    // Channels faded under another theme are faded again in this one's colour.
    var refade = !!kept && fade !== node_fade;
    var changed = [];
    node_fade = fade;
    for (var i = 0; i < node_ids.length; i++) {
        var dim = kept && !kept[i] ? 1 : 0;
        if (node_dim[i] === dim && !(dim && refade)) continue;
        node_dim[i] = dim;
        var attributes = node_attrs[i];
        attributes.color = dim ? fade : rgb_css(node_rgb[i]);
        attributes.ringColor = ring_color(attributes, theme);
        changed.push(node_ids[i]);
    }
    edges_highlighted = !!kept || !!edges_stay_highlighted;
    is_graph_completely_rendered = !kept;
    refresh_nodes(changed, false);
    paint_edges(false);
}

// The share of its colour's brightness an edge of a given thickness is drawn at: THIN_EDGE_SHADE at the
// minimum thickness and, with the square of the thickness, nearer 1 the thicker it is (fitted on sigma 3's
// rendering: 0.65 for its thinnest edge, 0.84 for one half as thick again).
function edge_shade(size) {
    var thickness = Math.max(size || 0, MIN_EDGE_THICKNESS);
    return 1 - (1 - THIN_EDGE_SHADE) * Math.pow(MIN_EDGE_THICKNESS / thickness, 2);
}

// The colour of every edge as it is drawn, into edge_rgba: its own colour — the mean of its two channels'
// colours, darkened (or the data file's colour until a colouring is applied), the theme's grey when the edges
// are plain, the fade colour when a selection or a filter leaves one of its channels out — at the edges'
// opacity, shaded for its thickness. Whole numbers at each step, as the colours were when they were strings.
function compute_edge_colors() {
    var count = edge_source.length;
    if (edge_rgba.length !== count) edge_rgba = new Uint32Array(count);
    var alpha = alpha_byte(edge_opacity);
    var fade = /(\d+)[,\s]+(\d+)[,\s]+(\d+)(?:[,\s/]+([\d.]+))?/.exec(node_fade) || [0, 128, 128, 128, 1];
    var fade_alpha = alpha_byte(fade[4] === undefined ? 1 : +fade[4]);
    var plain = hex_to_rgb_parts(current_theme().defaultEdgeColor);
    var shade = 0;
    var shaded_size = NaN;
    for (var i = 0; i < count; i++) {
        var s = edge_source[i];
        var t = edge_target[i];
        var r, g, b;
        var a = alpha;
        if (edges_highlighted && (node_dim[s] | node_dim[t])) {
            r = +fade[1];
            g = +fade[2];
            b = +fade[3];
            a = fade_alpha;
        } else if (!edges_highlighted && !colored_edges) {
            r = plain[0];
            g = plain[1];
            b = plain[2];
        } else if (edges_from_file) {
            var c = edge_file_rgb[i];
            r = c >> 16 & 255;
            g = c >> 8 & 255;
            b = c & 255;
        } else {
            var cs = node_rgb[s];
            var ct = node_rgb[t];
            r = Math.round(((cs >> 16 & 255) + (ct >> 16 & 255)) / 2 * EDGE_BLEND_DARKEN);
            g = Math.round(((cs >> 8 & 255) + (ct >> 8 & 255)) / 2 * EDGE_BLEND_DARKEN);
            b = Math.round(((cs & 255) + (ct & 255)) / 2 * EDGE_BLEND_DARKEN);
        }
        // The edges mostly share one thickness: the shade is worked out when it changes.
        if (edge_size[i] !== shaded_size) {
            shaded_size = edge_size[i];
            shade = edge_shade(shaded_size);
        }
        edge_rgba[i] = (a << 24 | Math.round(b * shade) << 16 | Math.round(g * shade) << 8 | Math.round(r * shade)) >>> 0;
    }
}

// The thickness of every edge, into edge_size: from its weight when the weights are shown; else sigma's thin
// default or, with arrows, a uniform width at which an arrowhead reads (it scales with its edge's thickness).
function size_edges() {
    if (!show_edge_weight) {
        edge_size.fill(show_edge_arrows ? EDGE_WEIGHT_BASE_SIZE : EDGE_DEFAULT_SIZE);
        return;
    }
    // The scale sorts the weights: it is made once for the period on show, and given them already in order (a
    // typed array sorts 300,000 weights in 20 ms where the scale's own sort takes 140, and then has nothing to do).
    if (!edge_width_scale) {
        var ordered = Float64Array.from(edge_weight).sort();
        edge_width_scale = makeEdgeWidthScale(ordered, EDGE_WEIGHT_MIN_SIZE, EDGE_WEIGHT_MAX_SIZE, EDGE_WEIGHT_BASE_SIZE);
    }
    for (var i = 0; i < edge_size.length; i++) edge_size[i] = edge_width_scale(edge_weight[i]);
}

// The path and the arrowhead every edge takes. The curved styles (dark, light) bow every edge — a two-way
// tie's two directions land on opposite arcs and separate, a one-way edge is a single arc. The straight
// styles (minimal, print) draw every edge as a straight line, so a two-way tie's two edges superpose, by
// design. The arrows toggle adds an arrowhead at the cited channel.
function edge_path() { return current_theme().curveEdges ? 'curved' : 'straight'; }

function edge_head() { return show_edge_arrows ? 'arrow' : 'none'; }

// Where sigma 4.1.3 keeps what it draws of the edges, or null when this sigma is not laid out that way: one
// entry of `STRIDE` numbers per edge in its edge program's buffer, the colour among them, and one row per edge
// in its edge data texture (thickness, path, arrowhead). These are sigma's own fields, not its interface:
// `webapp_engine/tests_map_js.py` reads the vendored library for them, and a sigma without them is drawn
// through its attributes instead.
function direct_edge_access() {
    if (!EDGE_WRITES_DIRECT) return null;
    var program = sigma_instance.edgeProgram;
    var internals = sigma_instance.internals;
    var texture = internals && internals.edgeDataTexture;
    if (!program || !texture || !Array.isArray(sigma_instance.edgePositions) || !Array.isArray(internals.edgeData)) return null;
    if (!(program.ints instanceof Uint32Array) || typeof program.bufferGeneration !== 'number') return null;
    if (typeof program.invalidateBuffers !== 'function' || typeof program.resolveEdgeIds !== 'function') return null;
    if (typeof texture.getIndex !== 'function' || typeof texture.updateEdge !== 'function') return null;
    // The colour's place in an entry: a number per float of the attributes before it, one for four bytes.
    var offset = 0;
    var color_offset = -1;
    (program.ATTRIBUTES || []).forEach(function(attribute) {
        if (attribute.name === 'a_color') color_offset = offset;
        offset += attribute.type === WebGL2RenderingContext.FLOAT ? attribute.size : 1;
    });
    if (color_offset < 0 || offset !== program.STRIDE) return null;
    return { color_offset: color_offset };
}

var edge_access = direct_edge_access();
if (EDGE_WRITES_DIRECT && !edge_access && typeof console !== 'undefined' && console.warn) {
    console.warn('Pulpit map: this sigma does not keep its edges where 4.1.3 does; they are drawn through their attributes, more slowly.');
}

// Where sigma put each edge of the graph on show: its row in the data texture and its place in the program.
function map_edges() {
    var texture = sigma_instance.internals.edgeDataTexture;
    var positions = sigma_instance.edgePositions;
    var count = edge_source.length;
    if (edge_slot.length !== count) {
        edge_slot = new Int32Array(count);
        edge_position = new Int32Array(count);
    }
    var i = 0;
    graph.forEachEdge(function(key) {
        var slot = texture.getIndex(key);
        var position = slot < 0 ? undefined : positions[slot];
        edge_slot[i] = slot;
        edge_position[i] = position === undefined ? -1 : position;
        i++;
    });
}

// What sigma's edge program calls the path and the arrowhead on show, for an edge and for a self-loop (which
// has no path of its own and takes the program's first).
function edge_shape_ids(is_loop) {
    var like = sigma_instance.internals.edgeData[edge_slot[0]];
    return sigma_instance.edgeProgram.resolveEdgeIds(Object.assign({}, like, { path: edge_path(), head: edge_head() }), is_loop, false);
}

// The one writer of the edges: every edge's colour and, with `shapes`, its thickness, path and arrowhead,
// from the arrays above. One pass with no event, no string and no object per edge. `in_render`: called while
// sigma is drawing a frame, which then shows it; otherwise a frame is asked for.
function paint_edges(shapes, in_render) {
    compute_edge_colors();
    if (!edge_access) {
        paint_edges_by_attribute();
        return;
    }
    // Sigma has not placed this graph's edges yet: they are painted as soon as it has (the afterProcess handler).
    if (!edges_mapped) return;
    var count = edge_source.length;
    var program = sigma_instance.edgeProgram;
    var ints = program.ints;
    var stride = program.STRIDE;
    var offset = edge_access.color_offset;
    var i;
    for (i = 0; i < count; i++) {
        if (edge_position[i] >= 0) ints[edge_position[i] * stride + offset] = edge_rgba[i];
    }
    if (shapes && count) {
        var texture = sigma_instance.internals.edgeDataTexture;
        var ids = edge_shape_ids(false);
        var loop_ids = edge_shape_ids(true);
        for (i = 0; i < count; i++) {
            if (edge_slot[i] < 0) continue;
            var shape = edge_source[i] === edge_target[i] ? loop_ids : ids;
            texture.updateEdge(edge_slot[i], edge_size[i], shape.headLengthRatio, shape.tailLengthRatio, shape.pathId, shape.headId, shape.tailId);
        }
    }
    program.invalidateBuffers();
    edges_painted_generation = program.bufferGeneration;
    edges_painted_program = program;
    if (!in_render) sigma_instance.scheduleRender();
}

// The same through sigma's interface: an attribute per edge and one event for them all, which sigma answers
// by reading every edge again.
function paint_edges_by_attribute() {
    var path = edge_path();
    var head = edge_head();
    var i = 0;
    var write = function(_key, attributes) {
        var packed = edge_rgba[i];
        var css = _rgba_css.get(packed);
        if (css === undefined) {
            // Half a step above the byte, so that sigma's own rounding lands on it.
            css = 'rgba(' + (packed & 255) + ',' + (packed >> 8 & 255) + ',' + (packed >> 16 & 255) + ',' + ((packed >>> 24) + 0.5) / 255 + ')';
            _rgba_css.set(packed, css);
        }
        attributes.drawnColor = css;
        attributes.size = edge_size[i];
        attributes.path = path;
        attributes.head = head;
        i++;
        return attributes;
    };
    try {
        graph.updateEachEdgeAttributes(write, { attributes: ['drawnColor', 'size', 'path', 'head'] });
    } catch (err) {
        // Every attribute is written before sigma is told. With no edge placed yet (a graph installed while
        // the WebGL context is lost) sigma refuses to repaint them, and reads them when it places the edges:
        // that refusal is not an error of the map. Anything raised before the last edge is.
        if (i < graph.size) throw err;
    }
}

// Sigma rewrites its edge buffers from its own defaults whenever it places the edges again (a new graph, a
// lost WebGL context): they are painted over before that frame is drawn. A pass that only moved the channels
// leaves the buffer's count where paint_edges left it, and nothing is done.
sigma_instance.on('afterProcess', function() {
    if (!edge_access) return;
    var program = sigma_instance.edgeProgram;
    if (edges_mapped && program === edges_painted_program && program.bufferGeneration === edges_painted_generation) return;
    map_edges();
    edges_mapped = true;
    paint_edges(true, true);
});

// From which size on screen a channel's label is drawn. Sigma reads the setting as it lays the labels out, but
// its setSetting also indexes and reads the whole graph again (160 ms on a map of 5,000 channels and 75,000
// edges): the value is written where sigma 4.1.3 keeps its settings, and sigma is told that one channel
// changed, which is what makes it lay the labels out again.
function set_label_threshold(value) {
    var settings = sigma_instance.internals && sigma_instance.internals.settings;
    if (edge_access && settings && 'labelRenderedSizeThreshold' in settings) {
        settings.labelRenderedSizeThreshold = value;
        refresh_nodes(node_ids.slice(0, 1), false);
    } else {
        sigma_instance.setSetting('labelRenderedSizeThreshold', value);
    }
}

// One attribute object for every edge written directly: sigma reads nothing from it.
var NO_EDGE_ATTRIBUTES = {};

// channels.json's records by channel id.
function records_by_id(ch_data) {
    var records = {};
    ch_data.nodes.forEach(function(n) { records[n.id] = n; });
    return records;
}

// The size a channel is given when a period is put on the map: its inbound connections, scaled over the
// period's channels. `ids` are the period's channels; the sizes come back in that order.
function in_degree_sizes(ids, records) {
    var values = ids.map(function(id) { return (records[id] || {}).in_deg || 0; });
    var min = values.length ? arrMin(values) : 0;
    var range = ((values.length ? arrMax(values) : 0) - min) || 1;
    return values.map(function(value) { return 1.5 + (value - min) / range * 13.5; });
}

// A channel_position*.json file as it is kept: the channels' ids and positions and, for each edge, its two
// channels by their place in that list (-1: not in it), its weight and its colour — typed arrays, with no
// object per edge.
function compact_positions(data) {
    var nodes = data.nodes || [];
    var edges = data.edges || [];
    var ids = new Array(nodes.length);
    var x = new Float64Array(nodes.length);
    var y = new Float64Array(nodes.length);
    var at = new Map();
    for (var i = 0; i < nodes.length; i++) {
        ids[i] = String(nodes[i].id);
        x[i] = nodes[i].x;
        y[i] = nodes[i].y;
        at.set(ids[i], i);
    }
    var source = new Int32Array(edges.length);
    var target = new Int32Array(edges.length);
    var weight = new Float64Array(edges.length);
    var rgb = new Uint32Array(edges.length);
    for (var e = 0; e < edges.length; e++) {
        var edge = edges[e];
        var s = at.get(String(edge.source));
        var t = at.get(String(edge.target));
        source[e] = s === undefined ? -1 : s;
        target[e] = t === undefined ? -1 : t;
        weight[e] = +edge.weight || 0;
        rgb[e] = file_rgb(edge.color, EDGE_FILE_RGB);
    }
    return { ids: ids, x: x, y: y, source: source, target: target, weight: weight, rgb: rgb };
}

// Put a graph on the map: the channels `ids`, in that drawing order, with their attributes, records, colours
// and fading, and the edges of `positions` (as compact_positions keeps them; none while a period transition
// runs). The graph is built away from sigma and handed over whole, for one pass of sigma over it: added to
// the graph sigma listens to, every channel and every edge was an event, and a redraw of that item.
function install_graph(ids, attrs, records, rgb, dim, positions) {
    var next = new Graph({ type: 'directed', multi: false });
    var index = new Map();
    var i;
    for (i = 0; i < ids.length; i++) {
        // Its place in the drawing order. Without one sigma draws the channels in the order it holds them,
        // and a channel the pointer has left goes to the end of that: it would be drawn above its neighbours
        // from the next change of size or of layout on. The map always drew them in the data's order.
        attrs[i].zIndex = i;
        next.addNode(ids[i], attrs[i]);
        index.set(ids[i], i);
    }
    var count = positions ? positions.source.length : 0;
    var source = new Uint32Array(count);
    var target = new Uint32Array(count);
    var weight = new Float64Array(count);
    var colors = new Uint32Array(count);
    var kept = 0;
    if (count) {
        // An edge of the file names its channels by their place in the file's list.
        var place = positions.ids.map(function(id) { return index.get(id); });
        for (var e = 0; e < count; e++) {
            var s = positions.source[e] < 0 ? undefined : place[positions.source[e]];
            var t = positions.target[e] < 0 ? undefined : place[positions.target[e]];
            if (s === undefined || t === undefined) continue;
            try {
                next.addEdge(ids[s], ids[t], edge_access ? NO_EDGE_ATTRIBUTES : {});
            } catch (err) {
                // A repeated pair: keep loading the rest, but surface the cause so schema mismatches don't hide silently.
                if (typeof console !== 'undefined' && console.warn) console.warn('addEdge skipped', ids[s], '→', ids[t], err.message);
                continue;
            }
            source[kept] = s;
            target[kept] = t;
            weight[kept] = positions.weight[e];
            colors[kept] = positions.rgb[e];
            kept++;
        }
        if (kept < count && typeof console !== 'undefined' && console.warn) console.warn((count - kept) + ' edges of the data file are not on the map (a channel that is not in it, or a repeated pair).');
    }
    node_ids = ids;
    node_index = index;
    node_attrs = attrs;
    node_records = records;
    node_rgb = rgb;
    node_dim = dim;
    edge_source = source.subarray(0, kept);
    edge_target = target.subarray(0, kept);
    edge_weight = weight.subarray(0, kept);
    edge_file_rgb = colors.subarray(0, kept);
    edge_size = new Float64Array(kept);
    edge_width_scale = null;
    edges_from_file = true;
    edges_highlighted = false;
    edges_mapped = false;
    size_edges();
    graph = next;
    // Sigma reads the whole graph and draws it, here and now: the afterProcess handler paints the edges.
    sigma_instance.setGraph(next);
    if (!edge_access) paint_edges(true);
}

// =============================================================================
// Theme application
// =============================================================================

function apply_theme(themeKey) {
    var theme = THEMES[themeKey];
    if (!theme) return;
    active_theme = themeKey;

    // CSS custom properties (nav bar, infobar, year switcher)
    var root = document.documentElement;
    for (var v in theme.cssVars) root.style.setProperty(v, theme.cssVars[v]);

    // Canvas and document background
    el(app_settings.container).style.backgroundColor = theme.canvas;
    document.documentElement.style.backgroundColor = theme.canvas;
    app_settings.container_background_color = theme.canvas;
    app_settings.fade_color = theme.fade;

    // Edge opacity re-syncs to the style's tuned value; the slider re-defaults to it.
    edge_opacity = theme.edgeOpacity;
    var op_slider = el('edge-opacity-slider');
    if (op_slider) op_slider.value = edge_opacity;

    // The environment-depth colours are derived from the canvas colour, so a theme change
    // re-derives them (and repaints + re-legends when that colouring is the active one).
    if (community_payload) {
        community_strategy_data = mergeColorings(community_payload, theme.canvas);
        community_color_maps = buildCommunityColorMaps(community_strategy_data);
        if (active_strategy === ENV_DEPTH_KEY) {
            build_legend(community_strategy_data[active_strategy]);
            if (graph_loaded) apply_strategy_colors(active_strategy);
        }
    }

    // Live graph updates (only when data is loaded): the channels' label, hover and ring colours, and the
    // edges, which take the style's opacity and all curve in dark/light, all run straight in minimal/print.
    // A channel a selection left faded keeps the colour it was faded in.
    if (graph_loaded) {
        for (var i = 0; i < node_attrs.length; i++) {
            var attributes = node_attrs[i];
            attributes.labelColor = theme.labelColor;
            attributes.hoverFill = theme.hoverFill;
            attributes.ringColor = ring_color(attributes, theme);
        }
        refresh_nodes(node_ids, false);
        edges_highlighted = false;
        paint_edges(true);
    }

    // Sync the select element if apply_theme was called programmatically
    var sel = el('theme-select');
    if (sel && sel.value !== themeKey) sel.value = themeKey;

}

// The theme a map starts in, and the one it remembers, are shared with the 3D map: utils.js initialMapTheme /
// rememberMapTheme.

// =============================================================================
// Color helpers
// =============================================================================

function hex_to_rgb_parts(hex) {
    hex = hex.replace(/^#/, '');
    if (hex.length === 3) hex = hex[0] + hex[0] + hex[1] + hex[1] + hex[2] + hex[2];
    return [parseInt(hex.slice(0, 2), 16), parseInt(hex.slice(2, 4), 16), parseInt(hex.slice(4, 6), 16)];
}


// =============================================================================
// Graph helpers
// =============================================================================

function structured_neighbors(nodeId) {
    var in_set = new Set(graph.inNeighbors(nodeId));
    var out_set = new Set(graph.outNeighbors(nodeId));
    var mutual_neighbors = [];
    var in_neighbors = [];
    var out_neighbors = [];
    graph.neighbors(nodeId).forEach(function(k) {
        if (in_set.has(k) && out_set.has(k)) mutual_neighbors.push(k);
        else if (in_set.has(k)) in_neighbors.push(k);
        else if (out_set.has(k)) out_neighbors.push(k);
    });
    return { mutual_neighbors: mutual_neighbors, in_neighbors: in_neighbors, out_neighbors: out_neighbors };
}

// =============================================================================
// Infobar
// =============================================================================

// Two channels, by index, in the order of their names.
function node_sort(x, y) {
    return (node_records[x].label || '').localeCompare(node_records[y].label || '');
}

function get_anchor(i) {
    var node = node_records[i];
    var color = rgb_css(node_rgb[i]);
    var label = active_strategy ? groupLabelOf(node, active_strategy) : '';
    // A button, not a link: choosing it selects the channel on the map. The colour's group is said in words too.
    return '<button type="button" class="node-link" data-node-id="' + escHtml(node_ids[i]) + '">' +
        '<i class="bi bi-circle-fill" aria-hidden="true" style="color: ' + escHtml(color) + '" title="' + escHtml(label) + '"></i> ' +
        escHtml(node.label || node_ids[i]) + (label ? '<span class="sr-only">, ' + escHtml(label) + '</span>' : '') + '</button>';
}

function get_group(node) {
    if (!community_color_maps) return '';
    var parts = [];
    for (var strategy in (node.communities || {})) {
        var label = node.communities[strategy] || '';
        var colorMap = community_color_maps[strategy] || {};
        var color = (label && colorMap[label]) ? colorMap[label] : '#ccc';
        var displayName = strategy_label(strategy);
        parts.push('<i class="bi bi-circle-fill" aria-hidden="true" style="color: ' + escHtml(color) + '"></i>' +
            ' <b>' + escHtml(displayName) + ':</b> ' + escHtml(label));
    }
    // Environment depth rides along when the export offers that colouring (0 = in target).
    if (community_strategy_data && community_strategy_data[ENV_DEPTH_KEY] &&
        node.environment_depth !== null && node.environment_depth !== undefined) {
        var dLabel = envDepthLabel(node.environment_depth);
        var dMap = community_color_maps[ENV_DEPTH_KEY] || {};
        parts.push('<i class="bi bi-circle-fill" aria-hidden="true" style="color: ' + escHtml(dMap[dLabel] || '#ccc') + '"></i>' +
            ' <b>' + escHtml(strategy_label(ENV_DEPTH_KEY)) + ':</b> ' + escHtml(dLabel));
    }
    return parts.join('<br>');
}

function get_neighbors_list(id_list) {
    var nodes = id_list.map(function(id) { return node_index.get(id); });
    nodes.sort(node_sort);
    return nodes.map(function(i) { return '<li>' + get_anchor(i) + '</li>'; });
}

function show_node_info(nodeId) {
    var node = node_records[node_index.get(String(nodeId))];
    // Extract the @username only when the URL is a real t.me/ link; otherwise
    // skip the prefix so we don't render gibberish like "@https://example.com/...".
    var tg_match = node.url ? /^https?:\/\/t\.me\/(.+)$/.exec(node.url) : null;
    var key = tg_match ? tg_match[1] : '';
    el('node_label').textContent = node.label || nodeId;
    var urlEl = el('node_url');
    urlEl.textContent = key ? '@' + key : '';
    urlEl.href = (node.url && /^https?:\/\//.test(node.url)) ? node.url : '#';
    urlEl.hidden = !key; // no handle to show: an empty link would still take the keyboard's focus
    // The picture adds nothing to the name beside it: an empty alt keeps it out of a screen reader's way.
    el('node_picture').innerHTML = node.pic ? "<img src='" + escHtml(node.pic) + "' alt='' style='max-width: 60px;' />" : '';
    el('node_group').innerHTML = get_group(node);
    el('node_followers_count').textContent = (node.fans != null) ? Number(node.fans).toLocaleString() : '—';
    var measures_html = '';
    if (accessory_data) {
        accessory_data.measures.forEach(function(m) {
            if (BASE_MEASURE_KEYS[m[0]]) return;
            var val = node[m[0]];
            var formatted = (val !== undefined && val !== null) ? val.toFixed(4) : 'N/A';
            measures_html += '<br><abbr>' + escHtml(measure_label(m[0], m[1])) + '</abbr>: ' + formatted;
        });
    }
    el('node_measures').innerHTML = measures_html;
    el('node_messages_count').textContent = (node.messages_count != null) ? Number(node.messages_count).toLocaleString() : '—';
    el('node_activity_period').textContent = node.activity_period || '—';
    el('node_is_lost').style.display = node.is_lost ? '' : 'none';
    el('node_details').style.display = '';

    var nbrs = structured_neighbors(nodeId);
    var mutual = get_neighbors_list(nbrs.mutual_neighbors);
    var inbound = get_neighbors_list(nbrs.in_neighbors);
    var outbound = get_neighbors_list(nbrs.out_neighbors);
    el('node_mutual_count').innerHTML = mutual.length;
    el('node_mutual_list').innerHTML = mutual.join('');
    el('node_in_count').innerHTML = inbound.length;
    el('node_in_list').innerHTML = inbound.join('');
    el('node_out_count').innerHTML = outbound.length;
    el('node_out_list').innerHTML = outbound.join('');
    panel_counts = { mutual: mutual.length, cited_by: inbound.length, cites: outbound.length };
    el('infobar').style.display = 'block';
}

// =============================================================================
// Community coloring
// =============================================================================

// Colour every channel by its group in `strategy`, and the edges by their two channels. Ends any fading.
function apply_strategy_colors(strategy) {
    var colorMap = community_color_maps[strategy] || {};
    var theme = current_theme();
    var group_rgb = {}; // group label → 0xRRGGBB: each group's colour is read once
    var changed = [];
    for (var i = 0; i < node_ids.length; i++) {
        var label = groupLabelOf(node_records[i], strategy);
        var rgb = group_rgb[label];
        if (rgb === undefined) {
            rgb = (label && colorMap[label]) ? hex_rgb(colorMap[label]) : NODE_GROUP_RGB;
            group_rgb[label] = rgb;
        }
        node_rgb[i] = rgb;
        node_dim[i] = 0;
        var attributes = node_attrs[i];
        var color = rgb_css(rgb);
        if (attributes.color === color) continue;
        attributes.color = color;
        attributes.ringColor = ring_color(attributes, theme);
        changed.push(node_ids[i]);
    }
    refresh_nodes(changed, false);
    edges_from_file = false;
    refresh_edge_colors();
    is_graph_completely_rendered = true;
}

// Repaint the edges in their own colours: the colouring, the plain-edges toggle, the opacity or the theme
// changed. Ends the highlighting a selection or a group filter put on the edges.
function refresh_edge_colors() {
    if (!graph_loaded) return;
    edges_highlighted = false;
    paint_edges(false);
}

// Give every edge its thickness, path and arrowhead again: the weight or arrows toggle flipped.
function apply_edge_widths() {
    if (!graph_loaded) return;
    size_edges();
    paint_edges(true);
}

function maybe_apply_initial_colors() {
    if (graph_loaded && accessory_loaded && active_strategy) {
        apply_strategy_colors(active_strategy);
        if (is_year_switch) {
            var metric = el('size-select').value;
            if (metric) apply_node_size(metric);
            // Group filter values are per-year; reset to "All nodes" so a stale
            // label from the previous year does not silently fade everything.
            var group_sel = el('group-select');
            if (group_sel) group_sel.value = '';
            is_year_switch = false;
        }
        update_info_bar();
    }
}

// =============================================================================
// Info bar
// =============================================================================

function update_info_bar() {
    var chips_el = el('graph-info-chips');
    if (!chips_el) return;

    var chips = [];
    chips.push(layout_label(active_layout));
    if (active_strategy) chips.push(strategy_label(active_strategy));

    var size_sel = el('size-select');
    if (size_sel && size_sel.options.length > 0)
        chips.push(size_sel.options[size_sel.selectedIndex].text);

    chips.push(THEME_LABELS[active_theme] || active_theme);

    var labels_sel = el('labels-select');
    if (labels_sel) chips.push(LABELS_MODE_LABELS[labels_sel.value] || labels_sel.value);

    chips.push(colored_edges ? 'Colored edges' : 'Plain edges');
    if (show_edge_weight) chips.push('Weighted width');
    if (show_edge_arrows) chips.push('Arrows');

    var group_sel = el('group-select');
    // The chosen group as the selector words it (a group without ties is not named by its label).
    var group_val = (group_sel && group_sel.value && group_sel.selectedIndex >= 0) ? group_sel.options[group_sel.selectedIndex].text : '';

    var html = chips.map(function(t) { return '<span class="info-chip">' + escHtml(t) + '</span>'; }).join('');
    if (group_val) html += '<span class="info-chip info-chip--filter">' + escHtml(group_val) + '</span>';

    chips_el.innerHTML = html;
}

(function() {
    var toggle = el('graph-info-toggle');
    var bar = el('graph-info-bar');
    if (!toggle || !bar) return;
    bar.addEventListener('click', function() {
        bar.classList.toggle('is-expanded');
        toggle.setAttribute('aria-expanded', String(bar.classList.contains('is-expanded')));
    });
})();

// =============================================================================
// Node sizing
// =============================================================================

function apply_node_size(metric) {
    var count = node_ids.length;
    var vals = new Array(count);
    for (var i = 0; i < count; i++) vals[i] = node_records[i][metric] || 0;
    var minV = arrMin(vals);
    var range = (arrMax(vals) - minV) || 1;
    var theme = current_theme();
    var changed = [];
    for (i = 0; i < count; i++) {
        var size = 1.5 + (vals[i] - minV) / range * 13.5;
        var attributes = node_attrs[i];
        if (attributes.size === size) continue;
        attributes.size = size;
        attributes.ringColor = ring_color(attributes, theme);
        changed.push(node_ids[i]);
    }
    refresh_nodes(changed, true);
}

// =============================================================================
// UI builders
// =============================================================================


function build_strategy_selector(communities) {
    var strategies = Object.keys(communities);
    if (strategies.length <= 1) { el('community-strategy-group').style.display = 'none'; return; }
    var items = strategies.map(function(s) {
        // A label group's strategy is labelled with the group's name: escaped like every other name.
        return '<option value="' + escHtml(s) + '">' + escHtml(strategy_label(s)) + '</option>';
    });
    el('community-strategy-select').innerHTML = items.join('');
    el('community-strategy-group').style.display = '';
}

function build_legend(strategyData) {
    var legend_items = [];
    var group_select_items = ['<option value="" selected="selected">All nodes</option>'];
    legendGroups(strategyData).forEach(function(group) {
        var color = escHtml(group.color);
        legend_items.push(
            '<li style="padding-bottom: .75em;">' +
            '<i class="bi bi-circle-fill" aria-hidden="true" style="color: ' + color + ';"></i> ' + escHtml(group.text) + ', ' + escHtml(group.count) + ' channels' +
            '</li>'
        );
        group_select_items.push('<option value="' + escHtml(group.value) + '">' + escHtml(group.text) + '</option>');
    });
    el('legend').innerHTML = legend_items.join('');
    el('group-select').innerHTML = group_select_items.join('');
}

// =============================================================================
// Search
// =============================================================================

function search(word, result_el) {
    result_el.innerHTML = '';
    if (word.length <= 2) {
        result_el.innerHTML = '<i>Search for terms of at least 3 characters.</i>';
        result_el.style.display = '';
        return;
    }
    var escaped = word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    var pattern = RegExp(escaped, 'i');
    var matches = [];
    for (var i = 0; i < node_ids.length; i++) {
        if (pattern.test(node_records[i].label)) matches.push(i);
    }
    matches.sort(node_sort);

    // The count comes first, and is announced: a reader hears how long the list is before walking it.
    var count = matches.length === 1 ? '1 channel' : matches.length + ' channels';
    var html = [];
    if (matches.length > 0) {
        html.push('<p class="search-count"><b>Results:</b> ' + count + '</p><ul class="list-unstyled node-list" role="list">');
        matches.forEach(function(n) { html.push('<li>' + get_anchor(n) + '</li>'); });
        html.push('</ul>');
    } else {
        html.push('<p class="search-count"><b>Results:</b> <i>No results.</i></p>');
    }
    result_el.innerHTML = html.join('');
    result_el.style.display = '';
    announce(matches.length > 0 ? count + ' found. Choose one to select it on the map.' : 'No channel found.');
}

// =============================================================================
// Node selection
// =============================================================================

// Select a channel: its panel, and every channel but itself and its neighbours faded, with their edges.
function select_node(nodeId) {
    var kept = new Uint8Array(node_ids.length);
    graph.forEachNeighbor(nodeId, function(neighbor) { kept[node_index.get(neighbor)] = 1; });
    kept[node_index.get(String(nodeId))] = 1;
    selected_node = nodeId;
    show_node_info(nodeId);
    set_dimming(kept);
}

function reset_colors() {
    set_dimming(null);
}

function click_node(nodeId) {
    // Selection mutates node colours; an in-flight year/layout animation also
    // mutates colours and positions per frame, so let the animation finish
    // first to avoid a visual race. Nor while a period is being read (graph_loaded): the map still shows the
    // period before, and its panel would stay open over the new one.
    if (animation_frame_id || !graph_loaded || !graph.hasNode(nodeId)) return false;
    select_node(nodeId);
    return true;
}

// =============================================================================
// The map without a mouse: keyboard, focus and what a screen reader is told
// =============================================================================

// The channels in the order N and P walk them: by the measure that sets their size, largest first, then by
// name. Kept until the measure, the period or the number of channels changes.
function ranked_nodes() {
    var metric = el('size-select').value || 'in_deg';
    var key = metric + '|' + current_data_dir + '|' + graph.order;
    // An order read while a period is still being put on the map is of the in-between graph, whose channels
    // still carry the records of the period before: it is not kept.
    var settled = graph_loaded && accessory_loaded;
    if (rank_cache.key !== key || !rank_cache.settled) {
        var rows = node_ids.map(function(id, i) {
            var record = node_records[i];
            return { id: id, value: Number(record[metric]) || 0, label: record.label || id };
        });
        rows.sort(function(a, b) { return (b.value - a.value) || a.label.localeCompare(b.label); });
        rank_cache = { key: key, ids: rows.map(function(row) { return row.id; }), settled: settled };
    }
    return rank_cache.ids;
}

function size_measure_name() {
    var sel = el('size-select');
    return sel.selectedIndex >= 0 ? sel.options[sel.selectedIndex].text : 'size';
}

// What a screen reader hears when a channel is selected: its name, where it stands when it was reached by
// rank, and what the panel now shows.
function announce_selection(nodeId, with_rank) {
    var label = graph.getNodeAttribute(nodeId, 'label') || nodeId;
    var text = label + ' selected';
    if (with_rank) {
        var ids = ranked_nodes();
        text += ', ' + (ids.indexOf(nodeId) + 1) + ' of ' + ids.length + ' by ' + size_measure_name();
    }
    var ties = panel_counts.mutual === 1 ? '1 mutual tie' : panel_counts.mutual + ' mutual ties';
    text += '. The panel shows its figures and its neighbours: ' + ties + ', cited by ' + panel_counts.cited_by +
        ', cites ' + panel_counts.cites + '.';
    announce(text);
}

// The channel's panel is a column on the right on a wide screen and a sheet along the bottom on a phone
// (graph.css): a sheet is as wide as the map.
function panel_is_sheet() {
    var panel = el('infobar');
    return panel.offsetWidth > 0 && panel.offsetWidth >= el(app_settings.container).offsetWidth * 0.9;
}

// The part of the map no panel covers, in the canvas' own pixels.
function uncovered_view() {
    var box = el(app_settings.container).getBoundingClientRect();
    var view = { left: 0, top: 0, right: box.width, bottom: box.height };
    var panel = el('infobar');
    if (panel.style.display !== 'none' && panel.offsetWidth > 0) {
        var p = panel.getBoundingClientRect();
        if (panel_is_sheet()) view.bottom = Math.max(view.top + 1, p.top - box.top);
        else view.right = Math.max(view.left + 1, p.left - box.left);
    }
    return view;
}

// Bring a channel into the uncovered part of the map when it is outside it (the zoom is kept).
function bring_into_view(nodeId) {
    var point = sigma_instance.graphToViewport({ x: graph.getNodeAttribute(nodeId, 'x'), y: graph.getNodeAttribute(nodeId, 'y') });
    var view = uncovered_view();
    if (point.x >= view.left + IN_VIEW_MARGIN && point.x <= view.right - IN_VIEW_MARGIN &&
        point.y >= view.top + IN_VIEW_MARGIN && point.y <= view.bottom - IN_VIEW_MARGIN) return;
    var from = sigma_instance.viewportToFramedGraph(point);
    var to = sigma_instance.viewportToFramedGraph({ x: (view.left + view.right) / 2, y: (view.top + view.bottom) / 2 });
    var camera = sigma_instance.getCamera();
    var state = camera.getState();
    var target = { x: state.x + from.x - to.x, y: state.y + from.y - to.y };
    if (motion_ms(IN_VIEW_MS)) camera.animate(target, { duration: IN_VIEW_MS });
    else camera.setState(target);
}

// A channel chosen from a list (search, a neighbour) or with the keyboard: select it, bring it into view, say
// it. `focus_panel` moves the keyboard to the panel's heading, from where Tab reaches the neighbour lists.
function choose_node(nodeId, options) {
    if (!click_node(nodeId)) return false;
    bring_into_view(nodeId);
    announce_selection(nodeId, !!(options && options.with_rank));
    if (options && options.focus_panel) el('node_label').focus();
    return true;
}

// N / P, Home / End on the map: the next or previous channel by rank, or the one at `index`.
function step_selection(delta, index) {
    var ids = ranked_nodes();
    if (!ids.length) return;
    var at = selected_node === null ? -1 : ids.indexOf(selected_node);
    var next = index !== undefined ? index : (at === -1 ? (delta > 0 ? 0 : ids.length - 1) : at + delta);
    if (next < 0 || next >= ids.length) {
        announce(next < 0 ? 'First channel.' : 'Last channel.');
        return;
    }
    choose_node(ids[next], { with_rank: true });
}

// Close the channel's panel and clear the selection. The keyboard goes back to the map when it was in the panel.
function close_panel() {
    var panel = el('infobar');
    var was_open = panel.style.display !== 'none' && panel.offsetWidth > 0;
    var had_focus = panel.contains(document.activeElement);
    panel.style.display = 'none';
    selected_node = null;
    if (!is_graph_completely_rendered) reset_colors();
    if (had_focus) el(app_settings.container).focus();
    if (was_open) announce('Panel closed, selection cleared.');
}

function move_camera(change) {
    var camera = sigma_instance.getCamera();
    var state = camera.getState();
    camera.setState(change(state));
}

function zoom_by(factor) {
    move_camera(function(state) { return { ratio: state.ratio / factor }; });
}

function map_keydown(event) {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    var handled = true;
    switch (event.key) {
        // The camera's y grows upwards: the up arrow shows what lies above.
        case 'ArrowLeft':
            move_camera(function(s) { return { x: s.x - KEY_PAN_SHARE * s.ratio }; });
            break;
        case 'ArrowRight':
            move_camera(function(s) { return { x: s.x + KEY_PAN_SHARE * s.ratio }; });
            break;
        case 'ArrowUp':
            move_camera(function(s) { return { y: s.y + KEY_PAN_SHARE * s.ratio }; });
            break;
        case 'ArrowDown':
            move_camera(function(s) { return { y: s.y - KEY_PAN_SHARE * s.ratio }; });
            break;
        case '+':
        case '=':
            zoom_by(KEY_ZOOM_FACTOR);
            announce('Zoom ' + Math.round(100 / sigma_instance.getCamera().getState().ratio) + '%');
            break;
        case '-':
        case '_':
            zoom_by(1 / KEY_ZOOM_FACTOR);
            announce('Zoom ' + Math.round(100 / sigma_instance.getCamera().getState().ratio) + '%');
            break;
        case '0':
            sigma_instance.getCamera().setState({ x: 0.5, y: 0.5, ratio: 1, angle: 0 });
            announce('The whole map.');
            break;
        case 'n':
        case 'N':
            step_selection(1);
            break;
        case 'p':
        case 'P':
            step_selection(-1);
            break;
        case 'Home':
            step_selection(0, 0);
            break;
        case 'End':
            step_selection(0, ranked_nodes().length - 1);
            break;
        case 'Enter':
        case ' ':
            if (selected_node !== null && el('infobar').style.display !== 'none') el('node_label').focus();
            else announce('No channel is selected. Press N for the first channel, or slash to search.');
            break;
        case '/':
            bootstrap.Modal.getOrCreateInstance(el('search_modal')).show();
            break;
        default:
            handled = false;
    }
    if (handled) event.preventDefault();
}

// What a browser harness reads to follow the map (nothing here changes it).
window.PulpitMap = {
    zoom: function() { return 1 / sigma_instance.getCamera().getState().ratio; },
    camera: function() { return sigma_instance.getCamera().getState(); },
    selected: function() { return selected_node; },
    nodes: function() { return graph.nodes(); },
    ranked: function() { return ranked_nodes().slice(); },
    nodeViewport: function(id) {
        var point = sigma_instance.graphToViewport({ x: graph.getNodeAttribute(id, 'x'), y: graph.getNodeAttribute(id, 'y') });
        var box = el(app_settings.container).getBoundingClientRect();
        return { x: box.left + point.x, y: box.top + point.y, size: graph.getNodeAttribute(id, 'size') };
    },
};

// =============================================================================
// Graph loading
// =============================================================================

// The three files of a period, each asked for once whoever needs it first (the graph, the selectors, the
// read-ahead): they were fetched, and parsed, up to three times. The positions are kept compact.
function period_files(data_dir) {
    var files = period_fetches[data_dir];
    if (!files) {
        files = period_fetches[data_dir] = {
            pos: fetchJson(data_dir + 'channel_position.json').then(compact_positions),
            ch: fetchJson(data_dir + 'channels.json'),
            comm: fetchJson(data_dir + 'communities.json'),
        };
        // A file that could not be read is asked for again the next time (and whoever waits for it is told).
        var forget = function() { if (period_fetches[data_dir] === files) delete period_fetches[data_dir]; };
        files.pos.catch(forget);
        files.ch.catch(forget);
        files.comm.catch(forget);
    }
    return files;
}

function get_data(data_dir) {
    var files = period_files(data_dir);
    return Promise.all([files.pos, files.ch]).then(function(results) {
        var pos = results[0];
        el('loading_message').innerHTML = 'Building graph…';

        var records = records_by_id(results[1]);
        var sizes = in_degree_sizes(pos.ids, records);
        var theme = current_theme();
        var count = pos.ids.length;
        var attrs = new Array(count);
        var node_recs = new Array(count);
        var rgb = new Uint32Array(count);
        for (var i = 0; i < count; i++) {
            var record = records[pos.ids[i]] || { id: pos.ids[i] };
            node_recs[i] = record;
            rgb[i] = file_rgb(record.color, NODE_FILE_RGB);
            attrs[i] = node_attributes(pos.x[i], pos.y[i], sizes[i], rgb_css(rgb[i]), record.label, theme);
        }
        install_graph(pos.ids, attrs, node_recs, rgb, new Uint8Array(count), pos);

        el('about_graph_stats').innerHTML =
            graph.order + ' channels, ' +
            graph.size + ' connections';

        graph_loaded = true;
        maybe_apply_initial_colors();
    });
}

function _apply_accessory(ch_data, comm_data, prev_strategy, prev_size) {
    accessory_data = ch_data;
    community_payload = comm_data;
    // Strategies plus the environment-depth colouring, coloured against the current canvas.
    community_strategy_data = mergeColorings(comm_data, (THEMES[active_theme] || THEMES.dark).canvas);
    community_color_maps = buildCommunityColorMaps(community_strategy_data);

    var strategies = Object.keys(community_strategy_data);
    active_strategy = (prev_strategy && strategies.indexOf(prev_strategy) !== -1) ?
        prev_strategy : (strategies[0] || null);

    build_strategy_selector(community_strategy_data);
    if (active_strategy) {
        var sel = el('community-strategy-select');
        if (sel) sel.value = active_strategy;
        build_legend(community_strategy_data[active_strategy]);
    }

    var size_items = ch_data.measures.map(function(m) {
        return '<option value="' + escHtml(m[0]) + '">' + escHtml(measure_label(m[0], m[1])) + '</option>';
    });
    el('size-select').innerHTML = size_items.join('');
    if (prev_size) {
        var opts = el('size-select').options;
        for (var i = 0; i < opts.length; i++) {
            if (opts[i].value === prev_size) { el('size-select').value = prev_size; break; }
        }
    }

    var tpc = el('total_pages_count');
    if (tpc) tpc.textContent = ch_data.total_pages_count;

    accessory_loaded = true;
    maybe_apply_initial_colors();
}

function load_accessory(data_dir) {
    var prev_strategy = active_strategy;
    var prev_size = el('size-select') ? el('size-select').value : '';

    var c = year_cache[data_dir];
    if (c) {
        _apply_accessory(c.ch, c.comm, prev_strategy, prev_size);
        return;
    }

    var files = period_files(data_dir);
    Promise.all([files.ch, files.comm]).then(function(results) {
        // Files that arrive after another period was asked for are not that period's legend and selectors.
        if (data_dir !== current_data_dir) return;
        _apply_accessory(results[0], results[1], prev_strategy, prev_size);
    }).catch(function(err) { console.error('load_accessory failed:', err); });
}

// =============================================================================
// Year data preloading
// =============================================================================

function preload_year(data_dir) {
    if (year_cache[data_dir]) return Promise.resolve();
    var files = period_files(data_dir);
    return Promise.all([files.pos, files.ch, files.comm]).then(function(results) {
        // Let go by trim_period_cache while it was being read: not kept.
        if (period_fetches[data_dir] !== files) return;
        year_cache[data_dir] = { pos: results[0], ch: results[1], comm: results[2] };
    }).catch(function(err) {
        console.warn('preload_year failed for', data_dir, err);
    });
}

// On a map over PRELOAD_MAX_CHANNELS channels a period that is no longer the one on show, one of its two
// neighbours or the whole range is let go, with its layouts: it is read again when the reader comes back.
function trim_period_cache(year) {
    if (!periods_on_demand) return;
    var idx = year_sequence.indexOf(String(year));
    var keep = {};
    keep[base_data_dir] = true;
    [idx - 1, idx, idx + 1].forEach(function(i) {
        if (i >= 0 && i < year_sequence.length) keep[year_data_dir(year_sequence[i])] = true;
    });
    Object.keys(year_cache).forEach(function(dir) { if (!keep[dir]) delete year_cache[dir]; });
    Object.keys(period_fetches).forEach(function(dir) { if (!keep[dir]) delete period_fetches[dir]; });
    Object.keys(layout_cache).forEach(function(key) { if (!keep[key.slice(key.indexOf(':') + 1)]) delete layout_cache[key]; });
}

// =============================================================================
// Year switcher
// =============================================================================

function update_year_buttons_active(year_str) {
    active_year = String(year_str);
    var container = el('year-switcher');
    if (!container) return;

    // All button
    var all_btn = container.querySelector('.year-btn--all');
    if (all_btn) {
        all_btn.classList.toggle('active', active_year === 'all');
        all_btn.setAttribute('aria-pressed', String(active_year === 'all'));
    }

    // Dropdown toggle label and drop-item highlights
    var lbl = el('year-drop-label');
    if (lbl) lbl.textContent = (active_year === 'all') ? '—' : (_period_labels[active_year] || active_year);
    var drop_btn = el('year-drop-btn');
    if (drop_btn) drop_btn.setAttribute('aria-label', 'Choose a period' + (active_year === 'all' ? '' : ', now ' + (_period_labels[active_year] || active_year)));
    container.querySelectorAll('.year-drop-item').forEach(function(btn) {
        btn.classList.toggle('active', btn.dataset.year === active_year);
        btn.setAttribute('aria-pressed', String(btn.dataset.year === active_year));
    });

    // Prev / next disabled state
    var idx = year_sequence.indexOf(active_year);
    var prev = el('year-prev');
    var next = el('year-next');
    if (prev) prev.disabled = (idx <= 0);
    if (next) next.disabled = (idx < 0 || idx >= year_sequence.length - 1);
}

function _go_year(year) {
    if (year === active_year) return;
    update_year_buttons_active(year);
    // Lazy timeline (more periods than PRELOAD_LIMIT, or a large map): warm the neighbouring periods for prev / next.
    trim_period_cache(year);
    var idx = year_sequence.indexOf(String(year));
    [idx - 1, idx + 1].forEach(function(i) {
        if (i > 0 && i < year_sequence.length) preload_year(year_data_dir(year_sequence[i]));
    });
    reload_graph(year_data_dir(year));
}

function _year_drop_close() {
    var menu = el('year-drop-menu');
    var btn = el('year-drop-btn');
    if (menu) menu.classList.remove('open');
    if (btn) btn.setAttribute('aria-expanded', 'false');
}

function init_year_switcher(timeline) {
    var years_with_graph = readTimeline(timeline).periods.filter(function(y) { return y.has_graph; });
    if (!years_with_graph.length) return;
    var container = el('year-switcher');
    if (!container) return;

    year_sequence = ['all'].concat(years_with_graph.map(function(y) { return y.key; }));
    years_with_graph.forEach(function(y) { _period_labels[y.key] = y.label; });

    if (!_year_switcher_inited) {
        _year_switcher_inited = true;

        container.innerHTML = [
            '<button type="button" class="year-btn year-btn--nav" id="year-prev" aria-label="Previous period" disabled>',
            '<i class="bi bi-chevron-left" aria-hidden="true"></i></button>',
            '<button type="button" class="year-btn year-btn--all" data-year="all" title="All periods">All periods</button>',
            '<span class="year-sep" aria-hidden="true"></span>',
            '<div class="year-drop-wrap">',
            // A button that shows and hides a group of buttons, one per period: the one on show is pressed.
            '<button type="button" class="year-btn year-drop-toggle" id="year-drop-btn" aria-label="Choose a period" aria-controls="year-drop-menu" aria-expanded="false">',
            '<span id="year-drop-label">—</span>',
            '<i class="bi bi-chevron-up year-chevron" aria-hidden="true"></i>',
            '</button>',
            '<div class="year-drop-menu" id="year-drop-menu" role="group" aria-label="Periods"></div>',
            '</div>',
            '<button type="button" class="year-btn year-btn--nav" id="year-next" aria-label="Next period">',
            '<i class="bi bi-chevron-right" aria-hidden="true"></i></button>',
        ].join('');

        // Built with the DOM API: a period label is text, never markup.
        var drop_menu = el('year-drop-menu');
        years_with_graph.forEach(function(entry) {
            var item = document.createElement('button');
            item.type = 'button';
            item.className = 'year-btn year-drop-item';
            item.dataset.year = entry.key;
            item.textContent = entry.label;
            drop_menu.appendChild(item);
        });

        container.style.display = 'flex';

        container.querySelector('.year-btn--all').addEventListener('click', function() {
            _go_year('all');
            _year_drop_close();
        });

        el('year-prev').addEventListener('click', function() {
            var idx = year_sequence.indexOf(active_year);
            if (idx > 0) {
                _go_year(year_sequence[idx - 1]);
                _year_drop_close();
            }
        });

        el('year-next').addEventListener('click', function() {
            var idx = year_sequence.indexOf(active_year);
            if (idx >= 0 && idx < year_sequence.length - 1) {
                _go_year(year_sequence[idx + 1]);
                _year_drop_close();
            }
        });

        el('year-drop-btn').addEventListener('click', function(e) {
            e.stopPropagation();
            var menu = el('year-drop-menu');
            var open = menu.classList.toggle('open');
            this.setAttribute('aria-expanded', String(open));
        });

        el('year-drop-menu').addEventListener('click', function(e) {
            e.stopPropagation(); // keep menu open after selecting a year
            var btn = e.target.closest('.year-drop-item');
            if (!btn) return;
            _go_year(btn.dataset.year);
        });

        document.addEventListener('click', function() { _year_drop_close(); });
        // Escape closes the list of periods and gives the keyboard back to its button.
        container.addEventListener('keydown', function(e) {
            if (e.key !== 'Escape' || !el('year-drop-menu').classList.contains('open')) return;
            e.stopPropagation();
            _year_drop_close();
            el('year-drop-btn').focus();
        });
    }

    update_year_buttons_active('all');
}

function _lerp(a, b, t) { return a + (b - a) * t; }

function _ease(t) { return t < 0.5 ? 2 * t * t : -1 + (4 - 2 * t) * t; }


// Move the map from the period on show to another: `new_pos` its positions (as compact_positions keeps them),
// `new_ch` its channels.json. The edges go, the channels of both periods glide to their new place and size,
// those leaving go at once, those arriving grow from the centre; then the new period's edges are put on.
function animate_year_transition(new_pos, new_ch, duration_ms) {
    if (animation_frame_id) {
        cancelAnimationFrame(animation_frame_id);
        animation_frame_id = null;
    }
    var serial = ++transition_serial;

    var new_records = records_by_id(new_ch);
    // Target sizes (in_deg-based, same formula as get_data), in the order of new_pos.ids
    var target_size = in_degree_sizes(new_pos.ids, new_records);
    var new_place = new Map();
    new_pos.ids.forEach(function(id, k) { new_place.set(id, k); });

    // Centre of current graph (spawn point for new nodes)
    var old_count = node_ids.length;
    var cx = 0,
        cy = 0;
    var i;
    if (old_count) {
        for (i = 0; i < old_count; i++) {
            cx += node_attrs[i].x;
            cy += node_attrs[i].y;
        }
        cx /= old_count;
        cy /= old_count;
    }

    // The channels of the in-between graph, in drawing order: those of both periods as they are now, then
    // those arriving, at the centre with size 0 so they can grow into place. `goal`: their place in new_pos.
    var theme = current_theme();
    var ids = [],
        attrs = [],
        records = [],
        rgb = [],
        dim = [],
        goal = [],
        snap = []; // current positions and sizes of the channels of both periods
    for (i = 0; i < old_count; i++) {
        var k = new_place.get(node_ids[i]);
        if (k === undefined) continue; // departing
        ids.push(node_ids[i]);
        attrs.push(node_attrs[i]);
        records.push(node_records[i]);
        rgb.push(node_rgb[i]);
        dim.push(node_dim[i]);
        goal.push(k);
        snap.push({ x: node_attrs[i].x, y: node_attrs[i].y, size: node_attrs[i].size });
    }
    var both = ids.length;
    new_pos.ids.forEach(function(id, k) {
        if (node_index.has(id)) return;
        var record = new_records[id] || { id: id };
        var color = file_rgb(record.color, NODE_FILE_RGB);
        ids.push(id);
        attrs.push(node_attributes(cx, cy, 0, rgb_css(color), record.label, theme));
        records.push(record);
        rgb.push(color);
        dim.push(0);
        goal.push(k);
    });

    // Animate camera toward Sigma's "show everything" state: (0.5, 0.5, ratio=1).
    // This is valid under any normalization, so it never flies off-screen.
    var start_cam = sigma_instance.getCamera().getState();
    var target_cam = { x: 0.5, y: 0.5, ratio: 1, angle: 0 };

    install_graph(ids, attrs, records, Uint32Array.from(rgb), Uint8Array.from(dim), null);

    var start_ts = null;

    function step(ts) {
        if (!start_ts) start_ts = ts;
        var raw = duration_ms > 0 ? Math.min((ts - start_ts) / duration_ms, 1) : 1;
        var e = _ease(raw);
        var theme_now = current_theme();

        for (var j = 0; j < ids.length; j++) {
            var a = attrs[j],
                to = goal[j];
            if (j < both) {
                // Nodes in both years: glide to new position, adjust size
                var s = snap[j];
                a.x = _lerp(s.x, new_pos.x[to], e);
                a.y = _lerp(s.y, new_pos.y[to], e);
                a.size = _lerp(s.size, target_size[to] || s.size, e);
            } else {
                // Nodes entering this year: grow from centre to their final position
                a.x = _lerp(cx, new_pos.x[to], e);
                a.y = _lerp(cy, new_pos.y[to], e);
                a.size = (target_size[to] || 2) * e;
            }
            a.ringColor = ring_color(a, theme_now);
        }

        // Pan and zoom the camera gradually toward the new year's bounding box
        sigma_instance.getCamera().setState({
            x: _lerp(start_cam.x, target_cam.x, e),
            y: _lerp(start_cam.y, target_cam.y, e),
            ratio: _lerp(start_cam.ratio, target_cam.ratio, e),
            angle: 0,
        });

        redraw_nodes();

        if (raw < 1) {
            animation_frame_id = requestAnimationFrame(step);
        } else {
            animation_frame_id = null;
            // Defer the remaining cleanup to the next frame so the last animation
            // frame is painted before any synchronous work blocks the thread.
            requestAnimationFrame(function() {
                // Another period was asked for in the meantime: this one's end is not for the map any more.
                if (serial !== transition_serial) return;
                // The channels take the new period's records (name, measures, groups) and its edges come on.
                for (var j = 0; j < ids.length; j++) {
                    var record = new_records[ids[j]];
                    if (!record) continue;
                    records[j] = record;
                    attrs[j].label = record.label;
                }
                install_graph(ids, attrs, records, node_rgb, node_dim, new_pos);

                el('about_graph_stats').innerHTML =
                    graph.order + ' channels, ' + graph.size + ' connections';
                announce((active_year === 'all' || active_year === null ? 'All periods' : (_period_labels[active_year] || active_year)) +
                    ': ' + graph.order + ' channels, ' + graph.size + ' connections.');
                graph_loaded = true;
                maybe_apply_initial_colors();
            });
        }
    }

    animation_frame_id = requestAnimationFrame(step);
}

function animate_layout_transition(new_pos, duration_ms) {
    if (animation_frame_id) {
        cancelAnimationFrame(animation_frame_id);
        animation_frame_id = null;
    }

    var new_place = new Map();
    new_pos.ids.forEach(function(id, k) { new_place.set(id, k); });

    // The channels as they are now, and where each goes (-1: not in the layout, it stays).
    var attrs = node_attrs;
    var goal = node_ids.map(function(id) { var k = new_place.get(id); return k === undefined ? -1 : k; });
    var snap = attrs.map(function(a) { return { x: a.x, y: a.y }; });

    var start_cam = sigma_instance.getCamera().getState();
    var target_cam = { x: 0.5, y: 0.5, ratio: 1, angle: 0 };
    var start_ts = null;

    function step(ts) {
        if (!start_ts) start_ts = ts;
        var raw = duration_ms > 0 ? Math.min((ts - start_ts) / duration_ms, 1) : 1;
        var e = _ease(raw);
        for (var i = 0; i < attrs.length; i++) {
            if (goal[i] < 0) continue;
            attrs[i].x = _lerp(snap[i].x, new_pos.x[goal[i]], e);
            attrs[i].y = _lerp(snap[i].y, new_pos.y[goal[i]], e);
        }
        sigma_instance.getCamera().setState({
            x: _lerp(start_cam.x, target_cam.x, e),
            y: _lerp(start_cam.y, target_cam.y, e),
            ratio: _lerp(start_cam.ratio, target_cam.ratio, e),
            angle: 0,
        });
        redraw_nodes();
        if (raw < 1) {
            animation_frame_id = requestAnimationFrame(step);
        } else {
            animation_frame_id = null;
        }
    }

    animation_frame_id = requestAnimationFrame(step);
}

// Point the layout dropdown at `algo`, reflecting the active layout. The <option> list is built
// only from window.EXTRA_LAYOUTS, which omits 'fa2' unless FA2 was exported as a selectable layout;
// assigning a value with no matching <option> would silently blank the control (selectedIndex = -1).
// So add a matching option first when one is missing (e.g. the FA2 fallback on a failed layout load).
function select_layout_option(algo) {
    var sel = el('layout-select');
    if (!sel) return;
    var has = Array.prototype.some.call(sel.options, function(o) { return o.value === algo; });
    if (!has) {
        var opt = document.createElement('option');
        opt.value = algo;
        opt.textContent = layout_long_label(algo);
        sel.insertBefore(opt, sel.firstChild);
    }
    sel.value = algo;
}

function switch_layout(algo) {
    if (algo === active_layout || !graph_loaded) return;
    active_layout = algo;
    var cache_key = algo + ':' + current_data_dir;
    if (layout_cache[cache_key]) {
        animate_layout_transition(layout_cache[cache_key], motion_ms(600));
    } else {
        // The default layout is the period's own positions file, which is already read.
        var positions = algo === 'fa2' ?
            period_files(current_data_dir).pos :
            fetchJson(current_data_dir + 'channel_position_' + algo + '.json').then(compact_positions);
        positions.then(function(data) {
            layout_cache[cache_key] = data;
            animate_layout_transition(data, motion_ms(600));
        }).catch(function(err) {
            console.error('Failed to load layout', algo, err);
            active_layout = 'fa2';
            select_layout_option('fa2');
        });
    }
}

function reload_graph(data_dir) {
    if (animation_frame_id) {
        cancelAnimationFrame(animation_frame_id);
        animation_frame_id = null;
    }

    transition_serial++;
    is_year_switch = true;
    current_data_dir = data_dir;
    graph_loaded = false;
    accessory_loaded = false;
    is_graph_completely_rendered = false;
    if (el('infobar').contains(document.activeElement)) el(app_settings.container).focus();
    el('infobar').style.display = 'none';
    el('node_details').style.display = 'none';
    selected_node = null;

    var yc = year_cache[data_dir];
    // A file that arrives after another period was asked for is not put on the map.
    var serial = transition_serial;

    if (active_layout === 'fa2') {
        if (yc) {
            animate_year_transition(yc.pos, yc.ch, motion_ms(700));
        } else {
            var files = period_files(data_dir);
            Promise.all([files.pos, files.ch]).then(function(results) {
                if (serial === transition_serial) animate_year_transition(results[0], results[1], motion_ms(700));
            }).catch(function(err) {
                console.error('reload_graph fetch failed for', data_dir, err);
            });
        }
    } else {
        var lc_key = active_layout + ':' + data_dir;
        var pos_p = layout_cache[lc_key] ?
            Promise.resolve(layout_cache[lc_key]) :
            fetchJson(data_dir + 'channel_position_' + active_layout + '.json')
            .then(function(d) { layout_cache[lc_key] = compact_positions(d); return layout_cache[lc_key]; });
        var ch_p = yc ?
            Promise.resolve(yc.ch) :
            period_files(data_dir).ch;
        Promise.all([pos_p, ch_p]).then(function(results) {
            if (serial === transition_serial) animate_year_transition(results[0], results[1], motion_ms(700));
        }).catch(function() {
            if (serial !== transition_serial) return;
            console.error('reload_graph: layout', active_layout, 'not available for', data_dir, '— falling back to FA2');
            active_layout = 'fa2';
            select_layout_option('fa2');
            reload_graph(data_dir);
        });
    }

    load_accessory(data_dir);
}

// =============================================================================
// Document ready
// =============================================================================

document.addEventListener('DOMContentLoaded', function() {
    apply_theme(initialMapTheme());

    if (!window.VERTICAL_LAYOUT) el('menu_container').classList.add('menu--lateral');

    var loading_el = document.getElementById('loading_modal');
    loading_modal_bs = new bootstrap.Modal(loading_el, { backdrop: 'static', keyboard: false });

    // Kick off graph + accessory loads in parallel; keep spinner open until all
    // year data is preloaded, updating the message for each year as it loads.
    var graph_promise = new Promise(function(resolve) {
        loading_el.addEventListener('shown.bs.modal', function() {
            get_data(current_data_dir).then(resolve).catch(function(err) {
                console.error('get_data failed:', err);
                resolve(); // never leave the (static, non-dismissable) spinner trapped
            });
        }, { once: true });
    });

    loading_modal_bs.show();
    el('loading_message').innerHTML = 'Loading…<br>Please wait.';
    load_accessory(current_data_dir);

    // Fetch timeline and preload ALL year data in parallel with the graph build,
    // so everything is cached by the time the spinner closes. Resolved against
    // the page's data directory: alternate-layer pages (window.DATA_DIR, e.g.
    // the coordination map's data_coordination/) carry no timeline.json, so
    // their year switcher stays hidden instead of driving the main graph's years.
    // A compared analysis' map (data_2/) shows its whole period only: its period folders are not copied.
    var years_promise = (isCompareDataDir(current_data_dir) ? Promise.resolve(null) : fetchJsonOrNull(current_data_dir + 'timeline.json'))
        .then(function(timeline) {
            if (!timeline) return;
            init_year_switcher(timeline);
            var years = readTimeline(timeline).periods.filter(function(y) { return y.has_graph; });
            var labels = {};
            labels[base_data_dir] = 'All periods';
            years.forEach(function(y) { labels[year_data_dir(y.key)] = y.label; });
            // Whether the periods are read ahead depends on the size of the whole range's map.
            return period_files(base_data_dir).pos.then(function(pos) {
                periods_on_demand = pos.ids.length > PRELOAD_MAX_CHANNELS;
                var dirs = [base_data_dir];
                if (years.length <= PRELOAD_LIMIT && !periods_on_demand) dirs = dirs.concat(years.map(function(y) { return year_data_dir(y.key); }));
                var total = dirs.length,
                    done = 0;
                return Promise.all(dirs.map(function(dir) {
                    return preload_year(dir).then(function() {
                        done++;
                        el('loading_message').textContent = (labels[dir] || 'All periods') + ' (' + done + ' / ' + total + ')';
                    });
                }));
            });
        })
        // The whole range's positions could not be read: get_data says so, and the dialog closes when it has
        // (closed before it finished opening, a static dialog stays up).
        .catch(function() {});

    // Keep spinner open until both the graph and all year caches are ready
    Promise.all([graph_promise, years_promise])
        .then(function() { loading_modal_bs.hide(); })
        .catch(function() { loading_modal_bs.hide(); });

    // Sigma click handlers registered once here (not inside get_data to avoid duplicates on reload)
    sigma_instance.on('clickNode', function(event) {
        if (!click_node(event.node)) return;
        // On a phone the panel is a sheet over the lower half of the map: a channel tapped there would
        // disappear under it. On a wide screen a click leaves the map where it is, as it always did.
        if (panel_is_sheet()) bring_into_view(event.node);
        announce_selection(event.node, false);
    });
    el(app_settings.container).addEventListener('keydown', map_keydown);
    sigma_instance.on('clickStage', function() {
        if (!is_graph_completely_rendered) reset_colors();
    });

    el('community-strategy-select').addEventListener('change', function() {
        active_strategy = this.value;
        if (community_strategy_data) build_legend(community_strategy_data[active_strategy]);
        if (graph_loaded) {
            apply_strategy_colors(active_strategy);
            el('group-select').value = '';
        }
        update_info_bar();
    });

    el('search_input').value = '';
    el('search_modal').addEventListener('shown.bs.modal', function() { el('search_input').focus(); });
    el('search_modal').addEventListener('hide.bs.modal', function() {
        var r = el('results');
        r.innerHTML = '';
        r.style.display = 'none';
    });
    el('search').addEventListener('submit', function(e) {
        e.preventDefault();
        search(el('search_input').value, el('results'));
    });

    document.querySelectorAll('.infobar-toggle').forEach(function(btn) {
        btn.addEventListener('click', close_panel);
    });

    // Escape closes the channel's panel from the panel itself and from the map; a dialog or a menu that is
    // open takes the key first.
    document.addEventListener('keydown', function(e) {
        if (e.key !== 'Escape' || e.defaultPrevented) return;
        if (document.querySelector('.modal.show, .dropdown-menu.show')) return;
        var panel = el('infobar');
        if (panel.style.display === 'none' || !panel.offsetWidth) return;
        var active = document.activeElement;
        if (panel.contains(active) || active === el(app_settings.container) || active === document.body) close_panel();
    });

    // A channel chosen in a list: a neighbour in the panel, or a search result. The search dialog closes, and
    // the keyboard lands on the panel's heading: the dialog must be gone first, or it would take the focus
    // back, and what is said while it is open may not be read.
    document.addEventListener('click', function(e) {
        var link = e.target.closest('.node-link');
        if (!link) return;
        e.preventDefault();
        var node_id = link.dataset.nodeId;
        var dialog = link.closest('#search_modal');
        if (!dialog) {
            choose_node(node_id, { focus_panel: true });
            return;
        }
        if (!click_node(node_id)) return;
        dialog.addEventListener('hidden.bs.modal', function() {
            setTimeout(function() {
                if (selected_node !== node_id) return;
                bring_into_view(node_id);
                announce_selection(node_id, false);
                el('node_label').focus();
            }, 0);
        }, { once: true });
        bootstrap.Modal.getOrCreateInstance(dialog).hide();
    });

    el('size-select').addEventListener('change', function() {
        apply_node_size(this.value);
        update_info_bar();
    });

    el('labels-select').addEventListener('change', function() {
        var thresholds = { 'always': 0, 'on_size': 8, 'never': Infinity };
        set_label_threshold(thresholds[this.value]);
        update_info_bar();
    });

    el('group-select').addEventListener('change', function() {
        var v = this.value;
        if (v === '') {
            // Every channel back in its colour, and every edge in its own: also when the edges are plain,
            // until the edges are next repainted (set_dimming's second argument), as the map always did.
            set_dimming(null, true);
            update_info_bar();
            return;
        }
        var kept = new Uint8Array(node_ids.length);
        for (var i = 0; i < node_ids.length; i++) {
            var label = active_strategy ? groupLabelOf(node_records[i], active_strategy) : '';
            if (inFilterGroup(community_strategy_data[active_strategy], label, v)) kept[i] = 1;
        }
        set_dimming(kept);
        update_info_bar();
    });

    el('theme-select').addEventListener('change', function() {
        apply_theme(this.value);
        rememberMapTheme(this.value);
        update_info_bar();
    });
    el('colored-edges-toggle').addEventListener('change', function() {
        colored_edges = this.checked;
        refresh_edge_colors();
        update_info_bar();
    });
    el('edge-weight-toggle').addEventListener('change', function() {
        show_edge_weight = this.checked;
        apply_edge_widths();
        update_info_bar();
    });
    el('edge-arrows-toggle').addEventListener('change', function() {
        show_edge_arrows = this.checked;
        apply_edge_widths(); // the arrowheads, and a visible width so that they read
        update_info_bar();
    });
    el('edge-opacity-slider').addEventListener('input', function() {
        edge_opacity = parseFloat(this.value);
        refresh_edge_colors();
    });

    var extra_layouts = window.EXTRA_LAYOUTS || [];
    if (extra_layouts.length > 0) {
        var layout_group = el('layout-select-group');
        var layout_sel = el('layout-select');
        if (layout_group && layout_sel) {
            layout_group.style.display = '';
            var _opts = extra_layouts.map(function(algo) {
                return '<option value="' + escHtml(algo) + '">' + escHtml(layout_long_label(algo)) + '</option>';
            });
            layout_sel.innerHTML = _opts.join('');
            layout_sel.addEventListener('change', function() {
                switch_layout(this.value);
                update_info_bar();
            });
        }
    }

    el('zoom_in').addEventListener('click', function() {
        var cam = sigma_instance.getCamera();
        cam.setState(Object.assign({}, cam.getState(), { ratio: cam.getState().ratio * 0.5 }));
    });
    el('zoom_out').addEventListener('click', function() {
        var cam = sigma_instance.getCamera();
        cam.setState(Object.assign({}, cam.getState(), { ratio: cam.getState().ratio * 1.5 }));
    });
    el('zoom_reset').addEventListener('click', function() {
        sigma_instance.getCamera().setState({ x: 0.5, y: 0.5, ratio: 1, angle: 0 });
    });
});
