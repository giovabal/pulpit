import { Sigma } from 'sigma';
import Graph from 'graphology';
import EdgeCurveProgram, { EdgeCurvedArrowProgram } from '@sigma/edge-curve';
import { NodeBorderProgram } from '@sigma/node-border';
import { drawDiscNodeLabel, EdgeArrowProgram, EdgeRectangleProgram } from 'sigma/rendering';
import { measure_label, strategy_label, layout_label, layout_long_label, LABELS_MODE_LABELS, THEME_LABELS } from './labels.js';
import { ENV_DEPTH_KEY, envDepthLabel, groupLabelOf, initialMapTheme, isCompareDataDir, mergeColorings, periodDataDir, readTimeline, rememberMapTheme } from './utils.js';
import { escHtml, fetchJson, fetchJsonOrNull, buildCommunityColorMaps, avgColor, makeEdgeWidthScale, arrMin, arrMax } from './utils.js';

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
var _period_labels = {}; // period key → display label
var is_year_switch = false;
var active_year = null;
var animation_frame_id = null;
var year_cache = {}; // data_dir → { pos, ch, comm }
var year_cache_pend = {}; // data_dir → true while fetch is in flight
var year_sequence = []; // ['all', '2021', '2022', …] built by init_year_switcher
var _year_switcher_inited = false;
var layout_cache = {}; // '<algo>:<data_dir>' → position data
var active_layout = 'fa2';
var active_theme = 'dark';
var colored_edges = true;
var show_edge_weight = false; // off by default; maps edge weight → line thickness
var show_edge_arrows = false; // off by default; draws an arrowhead at each edge's target
var edge_opacity = 0.25; // live edge alpha; re-syncs to the style's value on style change, overridable by the opacity slider

// Sigma edge `size` units for the weighted-edge view. Sigma floors rendered
// thickness at its own minEdgeThickness, so the thinnest edges still read; the
// max stays well below node sizes (1.5–15) so heavy edges are obvious without
// swamping the graph. EDGE_WEIGHT_BASE_SIZE is the fallback when a graph has no
// weight spread (e.g. the unweighted edge-weight strategy).
var EDGE_WEIGHT_MIN_SIZE = 0.5;
var EDGE_WEIGHT_MAX_SIZE = 7.0;
var EDGE_WEIGHT_BASE_SIZE = 2.5;

// Curvature applied to every edge in the curved styles (see apply_edge_styles).
// The curve program offsets the control point perpendicular to source→target, so
// the same value lands a two-way tie's A→B and B→A on opposite arcs — they bow
// apart and each direction reads as its own edge — while a one-way edge is a single
// arc. The straight styles ignore this and superpose a two-way tie's two edges.
var EDGE_CURVATURE = 0.25;

// =============================================================================
// Sigma and graph instances
// sigma 3.x: Sigma.Sigma is the main class (UMD global is `Sigma` namespace)
// graphology: graphology.Graph is the main class (UMD global is `graphology` namespace)
// =============================================================================

var app_settings = {
    container: 'sigma-canvas',
    container_background_color: 'rgba(17, 34, 51, 1)',
    fade_color: 'rgba(27, 44, 61, .75)'
};

el(app_settings.container).style.backgroundColor = app_settings.container_background_color;

// Returns a node-hover renderer that uses the given background fill colour.
// drawDiscNodeHover hardcodes a white (#FFF) background; this factory lets
// each theme supply its own contrasting colour.
function make_node_hover_renderer(fillStyle) {
    return function(context, data, settings) {
        var size = settings.labelSize,
            font = settings.labelFont,
            weight = settings.labelWeight;
        context.font = weight + ' ' + size + 'px ' + font;
        context.fillStyle = fillStyle;
        context.shadowOffsetX = 0;
        context.shadowOffsetY = 0;
        context.shadowBlur = 8;
        context.shadowColor = 'rgba(0,0,0,0.4)';
        var PADDING = 2;
        if (typeof data.label === 'string') {
            var textWidth = context.measureText(data.label).width,
                boxWidth = Math.round(textWidth + 5),
                boxHeight = Math.round(size + 2 * PADDING),
                radius = Math.max(data.size, size / 2) + PADDING;
            var angleRadian = Math.asin(boxHeight / 2 / radius);
            var xDeltaCoord = Math.sqrt(Math.abs(Math.pow(radius, 2) - Math.pow(boxHeight / 2, 2)));
            context.beginPath();
            context.moveTo(data.x + xDeltaCoord, data.y + boxHeight / 2);
            context.lineTo(data.x + radius + boxWidth, data.y + boxHeight / 2);
            context.lineTo(data.x + radius + boxWidth, data.y - boxHeight / 2);
            context.lineTo(data.x + xDeltaCoord, data.y - boxHeight / 2);
            context.arc(data.x, data.y, radius, angleRadian, -angleRadian);
            context.closePath();
            context.fill();
        } else {
            context.beginPath();
            context.arc(data.x, data.y, data.size + PADDING, 0, Math.PI * 2);
            context.closePath();
            context.fill();
        }
        context.shadowOffsetX = 0;
        context.shadowOffsetY = 0;
        context.shadowBlur = 0;
        drawDiscNodeLabel(context, data, settings);
    };
}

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
        nodeBorderColor: 'transparent',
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

var graph = new Graph({ type: 'directed', multi: false });
var sigma_instance = new Sigma(graph, el(app_settings.container), {
    defaultEdgeColor: '#484848',
    defaultNodeColor: '#333',
    labelColor: { color: '#FFFFFF' },
    labelSize: 12,
    labelFont: 'sans-serif',
    labelWeight: 'bold',
    labelRenderedSizeThreshold: 8,
    renderEdgeLabels: false,
    hideEdgesOnMove: true,
    minCameraRatio: 0.03125,
    maxCameraRatio: 20,
    defaultEdgeType: 'curved',
    edgeProgramClasses: {
        straight: EdgeRectangleProgram, // one-way edge
        straightArrow: EdgeArrowProgram, // one-way edge + arrowhead
        curved: EdgeCurveProgram, // one of a reciprocal pair
        curvedArrow: EdgeCurvedArrowProgram, // reciprocal pair member + arrowhead
    },
    defaultNodeType: 'border',
    nodeProgramClasses: { border: NodeBorderProgram },
    defaultDrawNodeHover: make_node_hover_renderer('#111111'),
});

// Sigma enables gl.BLEND but leaves the blend function at the WebGL default
// (ONE, ZERO), which ignores alpha. Override it on the edge context so
// overlapping semi-transparent edges composite correctly.
sigma_instance.on('beforeRender', function() {
    var gl = sigma_instance.webGLContexts && sigma_instance.webGLContexts.edges;
    if (gl) gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
});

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

    // Sigma rendering settings. The edge type (curved vs. curved-with-arrow) is
    // driven by the arrows toggle, not the theme, so it is left untouched here.
    sigma_instance.setSetting('labelColor', { color: theme.labelColor });
    sigma_instance.setSetting('defaultEdgeColor', theme.defaultEdgeColor);
    sigma_instance.setSetting('defaultDrawNodeHover', make_node_hover_renderer(theme.hoverFill));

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

    // Live graph updates (only when data is loaded)
    if (graph_loaded) {
        graph.nodes().forEach(function(id) {
            graph.setNodeAttribute(id, 'borderSize', theme.nodeBorderSize);
            graph.setNodeAttribute(id, 'borderColor', theme.nodeBorderColor);
        });
        graph.edges().forEach(function(edgeId) {
            var orig = graph.getEdgeAttribute(edgeId, 'originalColor');
            if (!orig) return;
            var parts = rgb_str_to_parts(orig);
            var c = 'rgba(' + parts.join(',') + ',' + edge_opacity + ')';
            graph.setEdgeAttribute(edgeId, 'originalColor', c);
        });
        apply_edge_styles(); // all edges curve in dark/light, all straight in minimal/print
        refresh_edge_colors();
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

function rgb_str_to_parts(s) {
    var m = s.match(/(\d+)[,\s]+(\d+)[,\s]+(\d+)/);
    return m ? [+m[1], +m[2], +m[3]] : [128, 128, 128];
}

function avg_and_darken(c1, c2, factor) {
    return avgColor(c1, c2, factor).map(Math.round);
}


// =============================================================================
// Graph helpers (replaces sigma v1 graph.addMethod extensions)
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

function node_sort(x, y) {
    return (x.label || '').localeCompare(y.label || '');
}

function get_anchor(node) {
    var color = node.originalColor || '#ccc';
    var label = active_strategy ? groupLabelOf(node, active_strategy) : '';
    return '<i class="bi bi-circle-fill" aria-hidden="true" style="color: ' + color + '" title="' + escHtml(label) + '"></i>' +
        ' <a href="#" class="node-link" data-node-id="' + escHtml(node.id) + '">' + escHtml(node.label || node.id) + '</a>';
}

function get_group(node) {
    if (!community_color_maps) return '';
    var parts = [];
    for (var strategy in (node.communities || {})) {
        var label = node.communities[strategy] || '';
        var colorMap = community_color_maps[strategy] || {};
        var color = (label && colorMap[label]) ? colorMap[label] : '#ccc';
        var displayName = strategy_label(strategy);
        parts.push('<i class="bi bi-circle-fill" aria-hidden="true" style="color: ' + color + '"></i>' +
            ' <b>' + escHtml(displayName) + ':</b> ' + escHtml(label));
    }
    // Environment depth rides along when the export offers that colouring (0 = in target).
    if (community_strategy_data && community_strategy_data[ENV_DEPTH_KEY] &&
        node.environment_depth !== null && node.environment_depth !== undefined) {
        var dLabel = envDepthLabel(node.environment_depth);
        var dMap = community_color_maps[ENV_DEPTH_KEY] || {};
        parts.push('<i class="bi bi-circle-fill" aria-hidden="true" style="color: ' + (dMap[dLabel] || '#ccc') + '"></i>' +
            ' <b>' + escHtml(strategy_label(ENV_DEPTH_KEY)) + ':</b> ' + escHtml(dLabel));
    }
    return parts.join('<br>');
}

function get_neighbors_list(id_list) {
    var nodes = id_list.map(function(id) { return graph.getNodeAttributes(id); });
    nodes.sort(node_sort);
    return nodes.map(function(node) { return '<li>' + get_anchor(node) + '</li>'; });
}

function show_node_info(nodeId) {
    var node = graph.getNodeAttributes(nodeId);
    // Extract the @username only when the URL is a real t.me/ link; otherwise
    // skip the prefix so we don't render gibberish like "@https://example.com/...".
    var tg_match = node.url ? /^https?:\/\/t\.me\/(.+)$/.exec(node.url) : null;
    var key = tg_match ? tg_match[1] : '';
    el('node_label').textContent = node.label || node.id;
    var urlEl = el('node_url');
    urlEl.textContent = key ? '@' + key : '';
    urlEl.href = (node.url && /^https?:\/\//.test(node.url)) ? node.url : '#';
    el('node_picture').innerHTML = node.pic ? "<img src='" + escHtml(node.pic) + "' style='max-width: 60px;' />" : '';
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
    el('infobar').style.display = 'block';
}

// =============================================================================
// Community coloring
// =============================================================================

function apply_strategy_colors(strategy) {
    var colorMap = community_color_maps[strategy] || {};
    graph.nodes().forEach(function(id) {
        var n = graph.getNodeAttributes(id);
        var label = groupLabelOf(n, strategy);
        var rgb = (label && colorMap[label]) ? hex_to_rgb_parts(colorMap[label]) : [204, 204, 204];
        var color = 'rgb(' + rgb.join(',') + ')';
        graph.setNodeAttribute(id, 'color', color);
        graph.setNodeAttribute(id, 'originalColor', color);
    });
    graph.edges().forEach(function(edgeId) {
        var src = graph.getNodeAttributes(graph.source(edgeId));
        var tgt = graph.getNodeAttributes(graph.target(edgeId));
        var avg = avg_and_darken(rgb_str_to_parts(src.originalColor), rgb_str_to_parts(tgt.originalColor), 0.75);
        var color = 'rgba(' + avg.join(',') + ',' + edge_opacity + ')';
        graph.setEdgeAttribute(edgeId, 'originalColor', color);
    });
    refresh_edge_colors();
    is_graph_completely_rendered = true;
}

function refresh_edge_colors() {
    if (!graph_loaded) return;
    var theme = THEMES[active_theme] || THEMES.dark;
    if (colored_edges) {
        graph.edges().forEach(function(edgeId) {
            var orig = graph.getEdgeAttribute(edgeId, 'originalColor');
            if (orig) graph.setEdgeAttribute(edgeId, 'color', orig);
        });
    } else {
        var grayParts = hex_to_rgb_parts(theme.defaultEdgeColor);
        var grayColor = 'rgba(' + grayParts.join(',') + ',' + edge_opacity + ')';
        graph.edges().forEach(function(edgeId) {
            graph.setEdgeAttribute(edgeId, 'color', grayColor);
        });
    }
    sigma_instance.refresh();
}

// Maps each edge's weight to a sigma `size` (line thickness) when the
// "show edge weight" toggle is on. When weight is off the `size` attribute is
// removed so edges render at sigma's thin default — pixel-identical to the
// unweighted view — UNLESS arrows are on: the curved-arrow program scales the
// arrowhead by the edge thickness, so the thin default would make the heads
// invisible; a uniform base width keeps them legible. Called after every
// (re)build and whenever the weight or arrows toggle flips.
function apply_edge_widths() {
    if (!graph_loaded) return;
    if (!show_edge_weight) {
        graph.edges().forEach(function(edgeId) {
            if (show_edge_arrows) graph.setEdgeAttribute(edgeId, 'size', EDGE_WEIGHT_BASE_SIZE);
            else graph.removeEdgeAttribute(edgeId, 'size');
        });
        sigma_instance.refresh();
        return;
    }
    var weights = graph.edges().map(function(edgeId) { return graph.getEdgeAttribute(edgeId, 'weight') || 0; });
    var scale = makeEdgeWidthScale(weights, EDGE_WEIGHT_MIN_SIZE, EDGE_WEIGHT_MAX_SIZE, EDGE_WEIGHT_BASE_SIZE);
    graph.edges().forEach(function(edgeId) {
        graph.setEdgeAttribute(edgeId, 'size', scale(graph.getEdgeAttribute(edgeId, 'weight') || 0));
    });
    sigma_instance.refresh();
}

// Re-derive every edge's `originalColor` alpha to the current edge_opacity (the
// rgb is left as the active strategy / colored-edges state set it), then repaint.
// Drives the opacity slider; the rest of the pipeline bakes edge_opacity in directly.
function apply_edge_opacity() {
    if (!graph_loaded) return;
    graph.edges().forEach(function(edgeId) {
        var orig = graph.getEdgeAttribute(edgeId, 'originalColor');
        if (!orig) return;
        var parts = rgb_str_to_parts(orig);
        graph.setEdgeAttribute(edgeId, 'originalColor', 'rgba(' + parts.join(',') + ',' + edge_opacity + ')');
    });
    refresh_edge_colors();
}

// Assign each edge its render program from the active style. The curved styles
// (dark/light) bow every edge with the curve program — a two-way tie's two
// directions land on opposite arcs and separate, a one-way edge is a single arc.
// The straight styles (minimal/print) draw every edge with the straight-line
// program, so a two-way tie's two edges superpose, by design. Straight edges use a
// dedicated straight program rather than curvature 0, which would collapse the
// curve program's Bézier and leave the edge undrawn. The arrowed variants ('*Arrow')
// add a target arrowhead. Edges carry an explicit `type`; sigma buckets edges into
// programs by `data.type` and reprocesses on attribute change, so flipping the
// arrows toggle or switching style re-renders existing edges. Called after every
// (re)build and whenever the arrows toggle or style changes.
function apply_edge_styles() {
    if (!graph_loaded) return;
    var curved = (THEMES[active_theme] || THEMES.dark).curveEdges;
    graph.forEachEdge(function(edge) {
        if (curved) {
            graph.setEdgeAttribute(edge, 'curvature', EDGE_CURVATURE);
            graph.setEdgeAttribute(edge, 'type', show_edge_arrows ? 'curvedArrow' : 'curved');
        } else {
            graph.setEdgeAttribute(edge, 'type', show_edge_arrows ? 'straightArrow' : 'straight');
        }
    });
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
    var group_val = group_sel ? group_sel.value : '';

    var html = chips.map(function(t) { return '<span class="info-chip">' + t + '</span>'; }).join('');
    if (group_val) html += '<span class="info-chip info-chip--filter">' + group_val + '</span>';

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
    var vals = graph.nodes().map(function(id) { return graph.getNodeAttribute(id, metric) || 0; });
    var minV = arrMin(vals);
    var range = (arrMax(vals) - minV) || 1;
    graph.nodes().forEach(function(id) {
        var val = graph.getNodeAttribute(id, metric) || 0;
        graph.setNodeAttribute(id, 'size', 1.5 + (val - minV) / range * 13.5);
    });
    sigma_instance.refresh();
}

// =============================================================================
// UI builders
// =============================================================================


function build_strategy_selector(communities) {
    var strategies = Object.keys(communities);
    if (strategies.length <= 1) { el('community-strategy-group').style.display = 'none'; return; }
    var items = strategies.map(function(s) {
        return '<option value="' + s + '">' + strategy_label(s) + '</option>';
    });
    el('community-strategy-select').innerHTML = items.join('');
    el('community-strategy-group').style.display = '';
}

function build_legend(strategyData) {
    var legend_items = [];
    var group_select_items = ['<option value="" selected="selected">All nodes</option>'];
    strategyData.groups.forEach(function(l) {
        // l = [id, count, label, hexColor]
        var label = escHtml(l[2]);
        var color = escHtml(l[3]);
        legend_items.push(
            '<li style="padding-bottom: .75em;">' +
            '<i class="bi bi-circle-fill" style="color: ' + color + ';"></i> ' + label + ', ' + l[1] + ' channels' +
            '</li>'
        );
        group_select_items.push('<option value="' + label + '">' + label + '</option>');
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
    graph.nodes().forEach(function(id) {
        var n = graph.getNodeAttributes(id);
        if (pattern.test(n.label)) matches.push(n);
    });
    matches.sort(node_sort);

    var html = ['<b>Results:</b> <ul class="list-unstyled">'];
    if (matches.length > 0) {
        matches.forEach(function(n) { html.push('<li>' + get_anchor(n) + '</li>'); });
        html.push('</ul><i>' + (matches.length === 1 ? '1 channel' : matches.length + ' channels') + '</i>');
    } else {
        html.push('<li><i>No results.</i></li></ul>');
    }
    result_el.innerHTML = html.join('');
    result_el.style.display = '';
}

// =============================================================================
// Node selection
// =============================================================================

function select_node(nodeId) {
    var neighbors = new Set(graph.neighbors(nodeId));
    neighbors.add(nodeId);
    show_node_info(nodeId);
    graph.nodes().forEach(function(id) {
        graph.setNodeAttribute(id, 'color',
            neighbors.has(id) ?
            graph.getNodeAttribute(id, 'originalColor') :
            app_settings.fade_color);
    });
    graph.edges().forEach(function(edgeId) {
        var src = graph.source(edgeId);
        var tgt = graph.target(edgeId);
        graph.setEdgeAttribute(edgeId, 'color',
            (neighbors.has(src) && neighbors.has(tgt)) ?
            graph.getEdgeAttribute(edgeId, 'originalColor') :
            app_settings.fade_color);
    });
    sigma_instance.refresh();
    is_graph_completely_rendered = false;
}

function reset_colors() {
    graph.nodes().forEach(function(id) {
        graph.setNodeAttribute(id, 'color', graph.getNodeAttribute(id, 'originalColor'));
    });
    refresh_edge_colors();
    is_graph_completely_rendered = true;
}

function click_node(nodeId) {
    // Selection mutates node colours; an in-flight year/layout animation also
    // mutates colours and positions per frame, so let the animation finish
    // first to avoid a visual race.
    if (animation_frame_id) return;
    if (!is_graph_completely_rendered) reset_colors();
    select_node(nodeId);
}

// =============================================================================
// Graph loading
// =============================================================================

function get_data(data_dir) {
    return Promise.all([
        fetchJson(data_dir + 'channel_position.json'),
        fetchJson(data_dir + 'channels.json'),
    ]).then(function(results) {
        var pos_data = results[0];
        var ch_data = results[1];
        el('loading_message').innerHTML = 'Building graph…';

        var measure_map = {};
        ch_data.nodes.forEach(function(n) { measure_map[n.id] = n; });

        var inDegVals = pos_data.nodes.map(function(n) { return (measure_map[n.id] || {}).in_deg || 0; });
        var minInDeg = arrMin(inDegVals);
        var inDegRange = (arrMax(inDegVals) - minInDeg) || 1;

        var _t = THEMES[active_theme] || THEMES.dark;
        pos_data.nodes.forEach(function(pos) {
            var m = measure_map[pos.id] || {};
            var rgbColor = 'rgb(' + (m.color || '128,128,128') + ')';
            graph.addNode(pos.id, Object.assign({}, m, {
                id: pos.id,
                x: pos.x,
                y: pos.y,
                size: 1.5 + ((m.in_deg || 0) - minInDeg) / inDegRange * 13.5,
                color: rgbColor,
                originalColor: rgbColor,
                borderSize: _t.nodeBorderSize,
                borderColor: _t.nodeBorderColor,
            }));
        });

        var _op = edge_opacity;
        pos_data.edges.forEach(function(e) {
            var color = e.color ? 'rgba(' + e.color + ',' + _op + ')' : 'rgba(72,72,72,' + _op + ')';
            var attrs = Object.assign({}, e, { color: color, originalColor: color });
            delete attrs.source;
            delete attrs.target;
            delete attrs.id;
            try {
                graph.addEdge(e.source, e.target, attrs);
            } catch (err) {
                // Duplicate or otherwise invalid edge: keep loading the rest,
                // but surface the cause so schema mismatches don't hide silently.
                if (typeof console !== 'undefined' && console.warn) console.warn('addEdge skipped', e.source, '→', e.target, err.message);
            }
        });

        sigma_instance.refresh();
        el('about_graph_stats').innerHTML =
            graph.nodes().length + ' channels, ' +
            graph.edges().length + ' connections';

        graph_loaded = true;
        apply_edge_styles();
        apply_edge_widths();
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
        return '<option value="' + m[0] + '">' + escHtml(measure_label(m[0], m[1])) + '</option>';
    });
    el('size-select').innerHTML = size_items.join('');
    if (prev_size) {
        var opts = el('size-select').options;
        for (var i = 0; i < opts.length; i++) {
            if (opts[i].value === prev_size) { el('size-select').value = prev_size; break; }
        }
    }

    var tpc = el('total_pages_count');
    if (tpc) tpc.innerHTML = ch_data.total_pages_count;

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

    Promise.all([
        fetchJson(data_dir + 'channels.json'),
        fetchJson(data_dir + 'communities.json'),
    ]).then(function(results) {
        _apply_accessory(results[0], results[1], prev_strategy, prev_size);
    }).catch(function(err) { console.error('load_accessory failed:', err); });
}

// =============================================================================
// Year data preloading
// =============================================================================

function preload_year(data_dir) {
    if (year_cache[data_dir] || year_cache_pend[data_dir]) return Promise.resolve();
    year_cache_pend[data_dir] = true;
    return Promise.all([
        fetchJson(data_dir + 'channel_position.json'),
        fetchJson(data_dir + 'channels.json'),
        fetchJson(data_dir + 'communities.json'),
    ]).then(function(results) {
        delete year_cache_pend[data_dir];
        year_cache[data_dir] = { pos: results[0], ch: results[1], comm: results[2] };
    }).catch(function(err) {
        delete year_cache_pend[data_dir];
        console.warn('preload_year failed for', data_dir, err);
    });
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
    if (all_btn) all_btn.classList.toggle('active', active_year === 'all');

    // Dropdown toggle label and drop-item highlights
    var lbl = el('year-drop-label');
    if (lbl) lbl.textContent = (active_year === 'all') ? '—' : (_period_labels[active_year] || active_year);
    container.querySelectorAll('.year-drop-item').forEach(function(btn) {
        btn.classList.toggle('active', btn.dataset.year === active_year);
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
    // Lazy timeline (more periods than PRELOAD_LIMIT): warm the neighbouring periods for prev / next.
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
            '<button class="year-btn year-btn--nav" id="year-prev" aria-label="Previous period" disabled>',
            '<i class="bi bi-chevron-left" aria-hidden="true"></i></button>',
            '<button class="year-btn year-btn--all" data-year="all" title="All periods">All periods</button>',
            '<span class="year-sep" aria-hidden="true"></span>',
            '<div class="year-drop-wrap">',
            '<button class="year-btn year-drop-toggle" id="year-drop-btn" aria-haspopup="listbox" aria-expanded="false">',
            '<span id="year-drop-label">—</span>',
            '<i class="bi bi-chevron-up year-chevron" aria-hidden="true"></i>',
            '</button>',
            '<div class="year-drop-menu" id="year-drop-menu" role="listbox"></div>',
            '</div>',
            '<button class="year-btn year-btn--nav" id="year-next" aria-label="Next period">',
            '<i class="bi bi-chevron-right" aria-hidden="true"></i></button>',
        ].join('');

        // Built with the DOM API: a period label is text, never markup.
        var drop_menu = el('year-drop-menu');
        years_with_graph.forEach(function(entry) {
            var item = document.createElement('button');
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
    }

    update_year_buttons_active('all');
}

function _lerp(a, b, t) { return a + (b - a) * t; }

function _ease(t) { return t < 0.5 ? 2 * t * t : -1 + (4 - 2 * t) * t; }


function animate_year_transition(new_pos_data, new_ch_data, duration_ms) {
    if (animation_frame_id) {
        cancelAnimationFrame(animation_frame_id);
        animation_frame_id = null;
    }

    // Build lookup maps
    var new_pos_map = {},
        new_ch_map = {};
    new_pos_data.nodes.forEach(function(n) { new_pos_map[n.id] = n; });
    new_ch_data.nodes.forEach(function(n) { new_ch_map[n.id] = n; });

    // Target sizes (in_deg-based, same formula as get_data)
    var in_deg_vals = new_pos_data.nodes.map(function(n) { return (new_ch_map[n.id] || {}).in_deg || 0; });
    var min_in_deg = in_deg_vals.length ? arrMin(in_deg_vals) : 0;
    var in_deg_rng = ((in_deg_vals.length ? arrMax(in_deg_vals) : 0) - min_in_deg) || 1;
    var target_size = {};
    new_pos_data.nodes.forEach(function(n) {
        target_size[n.id] = 1.5 + (((new_ch_map[n.id] || {}).in_deg || 0) - min_in_deg) / in_deg_rng * 13.5;
    });

    // Centre of current graph (spawn point for new nodes)
    var old_ids = graph.nodes().slice();
    var cx = 0,
        cy = 0;
    if (old_ids.length) {
        old_ids.forEach(function(id) {
            cx += graph.getNodeAttribute(id, 'x');
            cy += graph.getNodeAttribute(id, 'y');
        });
        cx /= old_ids.length;
        cy /= old_ids.length;
    }

    // Snapshot current positions and sizes
    var snap = {};
    old_ids.forEach(function(id) {
        snap[id] = {
            x: graph.getNodeAttribute(id, 'x'),
            y: graph.getNodeAttribute(id, 'y'),
            size: graph.getNodeAttribute(id, 'size'),
        };
    });

    var old_only = old_ids.filter(function(id) { return !new_pos_map[id]; });
    var both = old_ids.filter(function(id) { return !!new_pos_map[id]; });
    var new_only = new_pos_data.nodes.map(function(n) { return n.id; }).filter(function(id) { return !graph.hasNode(id); });

    // Animate camera toward Sigma's "show everything" state: (0.5, 0.5, ratio=1).
    // This is valid under any normalization, so it never flies off-screen.
    var start_cam = sigma_instance.getCamera().getState();
    var target_cam = { x: 0.5, y: 0.5, ratio: 1, angle: 0 };

    // Clear all edges in one bulk pass before touching nodes.
    // clearEdges() is a single internal loop — far cheaper than letting dropNode()
    // remove each incident edge one by one (O(degree) per node).
    // After this call every dropNode() is O(1).
    graph.clearEdges();

    // Drop departing nodes — O(1) each because no edges remain.
    old_only.forEach(function(id) { if (graph.hasNode(id)) graph.dropNode(id); });

    // Add arriving nodes at the centre with size 0 so they can grow into place
    var _yt = THEMES[active_theme] || THEMES.dark;
    new_only.forEach(function(id) {
        var m = new_ch_map[id] || {};
        var c = 'rgb(' + (m.color || '128,128,128') + ')';
        graph.addNode(id, Object.assign({}, m, {
            id: id,
            x: cx,
            y: cy,
            size: 0,
            color: c,
            originalColor: c,
            borderSize: _yt.nodeBorderSize,
            borderColor: _yt.nodeBorderColor,
        }));
    });

    var SKIP_ATTRS = { id: 1, x: 1, y: 1, size: 1, color: 1, originalColor: 1 };
    var start_ts = null;

    function step(ts) {
        if (!start_ts) start_ts = ts;
        var raw = Math.min((ts - start_ts) / duration_ms, 1);
        var e = _ease(raw);

        // Nodes in both years: glide to new position, adjust size
        both.forEach(function(id) {
            var s = snap[id],
                n = new_pos_map[id],
                sz = target_size[id] || s.size;
            graph.setNodeAttribute(id, 'x', _lerp(s.x, n.x, e));
            graph.setNodeAttribute(id, 'y', _lerp(s.y, n.y, e));
            graph.setNodeAttribute(id, 'size', _lerp(s.size, sz, e));
        });
        // Nodes entering this year: grow from centre to their final position
        new_only.forEach(function(id) {
            var n = new_pos_map[id],
                sz = target_size[id] || 2;
            graph.setNodeAttribute(id, 'x', _lerp(cx, n.x, e));
            graph.setNodeAttribute(id, 'y', _lerp(cy, n.y, e));
            graph.setNodeAttribute(id, 'size', sz * e);
        });

        // Pan and zoom the camera gradually toward the new year's bounding box
        sigma_instance.getCamera().setState({
            x: _lerp(start_cam.x, target_cam.x, e),
            y: _lerp(start_cam.y, target_cam.y, e),
            ratio: _lerp(start_cam.ratio, target_cam.ratio, e),
            angle: 0,
        });

        sigma_instance.refresh();

        if (raw < 1) {
            animation_frame_id = requestAnimationFrame(step);
        } else {
            animation_frame_id = null;
            // Defer the remaining cleanup to the next frame so the last animation
            // frame is painted before any synchronous work blocks the thread.
            requestAnimationFrame(function() {
                // Add the new year's edges (old edges were cleared before animation started)
                new_pos_data.edges.forEach(function(edge) {
                    if (!graph.hasNode(edge.source) || !graph.hasNode(edge.target)) return;
                    var col = edge.color ? 'rgba(' + edge.color + ',' + edge_opacity + ')' : 'rgba(72,72,72,' + edge_opacity + ')';
                    var attrs = Object.assign({}, edge, { color: col, originalColor: col });
                    delete attrs.source;
                    delete attrs.target;
                    delete attrs.id;
                    try { graph.addEdge(edge.source, edge.target, attrs); } catch (err) { if (typeof console !== 'undefined' && console.warn) console.warn('addEdge skipped', edge.source, '→', edge.target, err.message); }
                });

                // Update node metadata (measures, communities, label, etc.)
                graph.nodes().forEach(function(id) {
                    var m = new_ch_map[id];
                    if (!m) return;
                    Object.keys(m).forEach(function(k) { if (!SKIP_ATTRS[k]) graph.setNodeAttribute(id, k, m[k]); });
                });

                el('about_graph_stats').innerHTML =
                    graph.nodes().length + ' channels, ' + graph.edges().length + ' connections';
                graph_loaded = true;
                apply_edge_styles();
                apply_edge_widths();
                maybe_apply_initial_colors();
            });
        }
    }

    animation_frame_id = requestAnimationFrame(step);
}

function animate_layout_transition(new_pos_data, duration_ms) {
    if (animation_frame_id) {
        cancelAnimationFrame(animation_frame_id);
        animation_frame_id = null;
    }

    var new_pos_map = {};
    new_pos_data.nodes.forEach(function(n) { new_pos_map[n.id] = n; });

    var snap = {};
    graph.nodes().forEach(function(id) {
        snap[id] = { x: graph.getNodeAttribute(id, 'x'), y: graph.getNodeAttribute(id, 'y') };
    });

    var start_cam = sigma_instance.getCamera().getState();
    var target_cam = { x: 0.5, y: 0.5, ratio: 1, angle: 0 };
    var start_ts = null;

    function step(ts) {
        if (!start_ts) start_ts = ts;
        var raw = Math.min((ts - start_ts) / duration_ms, 1);
        var e = _ease(raw);
        graph.nodes().forEach(function(id) {
            var s = snap[id],
                n = new_pos_map[id];
            if (!s || !n) return;
            graph.setNodeAttribute(id, 'x', _lerp(s.x, n.x, e));
            graph.setNodeAttribute(id, 'y', _lerp(s.y, n.y, e));
        });
        sigma_instance.getCamera().setState({
            x: _lerp(start_cam.x, target_cam.x, e),
            y: _lerp(start_cam.y, target_cam.y, e),
            ratio: _lerp(start_cam.ratio, target_cam.ratio, e),
            angle: 0,
        });
        sigma_instance.refresh();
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
    var filename = algo === 'fa2' ? 'channel_position.json' : 'channel_position_' + algo + '.json';
    var cache_key = algo + ':' + current_data_dir;
    if (layout_cache[cache_key]) {
        animate_layout_transition(layout_cache[cache_key], 600);
    } else {
        fetchJson(current_data_dir + filename)
            .then(function(data) {
                layout_cache[cache_key] = data;
                animate_layout_transition(data, 600);
            })
            .catch(function(err) {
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

    is_year_switch = true;
    current_data_dir = data_dir;
    graph_loaded = false;
    accessory_loaded = false;
    is_graph_completely_rendered = false;
    el('infobar').style.display = 'none';
    el('node_details').style.display = 'none';

    var yc = year_cache[data_dir];

    if (active_layout === 'fa2') {
        if (yc) {
            animate_year_transition(yc.pos, yc.ch, 700);
        } else {
            Promise.all([
                fetchJson(data_dir + 'channel_position.json'),
                fetchJson(data_dir + 'channels.json'),
            ]).then(function(results) {
                animate_year_transition(results[0], results[1], 700);
            }).catch(function(err) {
                console.error('reload_graph fetch failed for', data_dir, err);
            });
        }
    } else {
        var lc_key = active_layout + ':' + data_dir;
        var pos_p = layout_cache[lc_key] ?
            Promise.resolve(layout_cache[lc_key]) :
            fetchJson(data_dir + 'channel_position_' + active_layout + '.json')
            .then(function(d) { layout_cache[lc_key] = d; return d; });
        var ch_p = yc ?
            Promise.resolve(yc.ch) :
            fetchJson(data_dir + 'channels.json');
        Promise.all([pos_p, ch_p]).then(function(results) {
            animate_year_transition(results[0], results[1], 700);
        }).catch(function() {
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
            var dirs = [base_data_dir];
            if (years.length <= PRELOAD_LIMIT) dirs = dirs.concat(years.map(function(y) { return year_data_dir(y.key); }));
            var labels = {};
            labels[base_data_dir] = 'All periods';
            years.forEach(function(y) { labels[year_data_dir(y.key)] = y.label; });
            var total = dirs.length,
                done = 0;
            return Promise.all(dirs.map(function(dir) {
                return preload_year(dir).then(function() {
                    done++;
                    el('loading_message').textContent = (labels[dir] || 'All periods') + ' (' + done + ' / ' + total + ')';
                });
            }));
        });

    // Keep spinner open until both the graph and all year caches are ready
    Promise.all([graph_promise, years_promise])
        .then(function() { loading_modal_bs.hide(); })
        .catch(function() { loading_modal_bs.hide(); });

    // Sigma click handlers registered once here (not inside get_data to avoid duplicates on reload)
    sigma_instance.on('clickNode', function(event) {
        click_node(event.node);
    });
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
        btn.addEventListener('click', function() {
            var infobar = el('infobar');
            infobar.style.display = infobar.style.display === 'none' ? 'block' : 'none';
            if (!is_graph_completely_rendered) reset_colors();
        });
    });

    document.addEventListener('click', function(e) {
        var link = e.target.closest('a.node-link');
        if (!link) return;
        e.preventDefault();
        click_node(link.dataset.nodeId);
    });

    el('size-select').addEventListener('change', function() {
        apply_node_size(this.value);
        update_info_bar();
    });

    el('labels-select').addEventListener('change', function() {
        var thresholds = { 'always': 0, 'on_size': 8, 'never': Infinity };
        sigma_instance.setSetting('labelRenderedSizeThreshold', thresholds[this.value]);
        update_info_bar();
    });

    el('group-select').addEventListener('change', function() {
        var v = this.value;
        if (v === '') {
            graph.nodes().forEach(function(id) {
                graph.setNodeAttribute(id, 'color', graph.getNodeAttribute(id, 'originalColor'));
            });
            graph.edges().forEach(function(edgeId) {
                graph.setEdgeAttribute(edgeId, 'color', graph.getEdgeAttribute(edgeId, 'originalColor'));
            });
            sigma_instance.refresh();
            is_graph_completely_rendered = true;
            update_info_bar();
            return;
        }
        var toKeep = new Set();
        graph.nodes().forEach(function(id) {
            var label = active_strategy ? groupLabelOf(graph.getNodeAttributes(id), active_strategy) : '';
            if (label === v) toKeep.add(id);
        });
        graph.nodes().forEach(function(id) {
            graph.setNodeAttribute(id, 'color',
                toKeep.has(id) ? graph.getNodeAttribute(id, 'originalColor') : app_settings.fade_color);
        });
        graph.edges().forEach(function(edgeId) {
            var src = graph.source(edgeId);
            var tgt = graph.target(edgeId);
            graph.setEdgeAttribute(edgeId, 'color',
                (toKeep.has(src) && toKeep.has(tgt)) ?
                graph.getEdgeAttribute(edgeId, 'originalColor') :
                app_settings.fade_color);
        });
        sigma_instance.refresh();
        is_graph_completely_rendered = false;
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
        apply_edge_styles();
        apply_edge_widths(); // also refreshes; gives edges a visible width so arrowheads read
        update_info_bar();
    });
    el('edge-opacity-slider').addEventListener('input', function() {
        edge_opacity = parseFloat(this.value);
        apply_edge_opacity();
    });

    var extra_layouts = window.EXTRA_LAYOUTS || [];
    if (extra_layouts.length > 0) {
        var layout_group = el('layout-select-group');
        var layout_sel = el('layout-select');
        if (layout_group && layout_sel) {
            layout_group.style.display = '';
            var _opts = extra_layouts.map(function(algo) {
                return '<option value="' + algo + '">' + layout_long_label(algo) + '</option>';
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
