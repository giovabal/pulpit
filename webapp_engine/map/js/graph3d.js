import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { CSS2DRenderer, CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js';
import { LineSegments2 } from 'three/addons/lines/LineSegments2.js';
import { LineSegmentsGeometry } from 'three/addons/lines/LineSegmentsGeometry.js';
import { LineMaterial } from 'three/addons/lines/LineMaterial.js';
import { measure_label, strategy_label, layout_label, layout_long_label, LABELS_MODE_LABELS, THEME_LABELS } from './labels.js';
import { ENV_DEPTH_KEY, envDepthLabel, groupLabelOf, inFilterGroup, initialMapTheme, isCompareDataDir, legendGroups, mergeColorings, periodDataDir, readTimeline, rememberMapTheme } from './utils.js';
import { escHtml, fetchJson, fetchJsonOrNull, buildCommunityColorMaps, avgColor, makeEdgeWidthScale, arrMin, arrMax } from './utils.js';

// =============================================================================
// Constants
// =============================================================================

var BG_COLOR = 0x112233;
var FADE_COLOR_HEX = 0x1b2c3d;
var EDGE_OPACITY = 0.30;
var EDGE_DARKEN = 0.75; // factor applied to averaged endpoint color
// Fat-line thickness in CSS pixels for the weighted-edge view. EDGE_WEIGHT_BASE_PX
// is the uniform width when weights are hidden (or a graph has no weight spread,
// e.g. the unweighted edge-weight strategy) — kept thin to match the default look.
var EDGE_WEIGHT_MIN_PX = 0.6;
var EDGE_WEIGHT_MAX_PX = 5.0;
var EDGE_WEIGHT_BASE_PX = 1.0;
var CURVE_SEGMENTS = 10; // line segments per curved edge
var CURVATURE = 0.15; // control-point offset as fraction of edge length
var SELF_LOOP_ARM = 1.0; // self-loop arm spread as multiple of node radius
var SELF_LOOP_HEIGHT = 3.5; // self-loop arc peak as multiple of node radius
var ZOOM_STEP = 0.75;
// Cone arrowheads (one instance per edge), sized relative to the target node radius.
var ARROW_LEN_FACTOR = 2.0; // arrowhead length ÷ target node radius
var ARROW_RADIUS_FACTOR = 0.85; // arrowhead base radius ÷ target node radius
var ARROW_OPACITY = 0.9; // arrowheads sit slightly more opaque than edges so direction reads clearly
// curve_edges: bow every edge (dark/light, all-curved look — two-way pairs then
// separate); when false (minimal/print) every edge is straight and a two-way pair
// superposes. focus_ring: the outline of the canvas when the keyboard is on it, at
// least 3:1 against bg.
var THEMES_3D = {
    dark: { bg: 0x112233, fade: 0x1b2c3d, edge_opacity: 0.30, curve_edges: true, focus_ring: '#9ec5fe' },
    light: { bg: 0xf0f4f8, fade: 0xb4c3d2, edge_opacity: 0.40, curve_edges: true, focus_ring: '#0a58ca' },
    minimal: { bg: 0xffffff, fade: 0xd2d2d2, edge_opacity: 0.25, curve_edges: false, focus_ring: '#0a58ca' },
    print: { bg: 0xffffff, fade: 0xc8c8c8, edge_opacity: 0.80, curve_edges: false, focus_ring: '#0a58ca' },
};
// Node radii as fractions of spatial network diameter
var SIZE_MIN_FRAC = 0.00225;
var SIZE_MAX_FRAC = 0.01350;
var LABEL_SIZE_FRAC = 0.5; // show label when size > SIZE_MIN + FRAC*(SIZE_MAX-SIZE_MIN)
var LABEL_OFFSET = 1.3; // a label sits this many radii above its channel's centre
var BASE_MEASURE_KEYS = { in_deg: true, out_deg: true, fans: true, messages_count: true };

// What keeps a large map interactive. Every channel is one instance of a single
// mesh, so a frame costs a constant number of draw calls whatever the map's size.

// The canvas is drawn at the screen's pixel ratio up to this one. A phone that
// reports 3 would shade nine pixels per CSS pixel, 2.25 times the work of 2, for
// a difference few eyes see on spheres and thin lines.
var MAX_PIXEL_RATIO = 2;
// The sphere every channel is an instance of: [segments around, segments top to
// bottom], finest first. A map takes the finest whose triangles × channels fit
// NODE_TRIANGLE_BUDGET, the coarsest when none does. The first is the sphere of
// every map before instancing: up to about 2,000 channels nothing changes.
var SPHERE_DETAIL_LEVELS = [
    [32, 20],
    [24, 16],
    [16, 12],
    [12, 8],
    [8, 6]
];
var NODE_TRIANGLE_BUDGET = 2500000;
// Labels in the page at one time, at most. A label mode that asks for no more
// than this many shows them all, as before; one that asks for more (Always, on
// a map of more channels than this) shows the ones in view whose channel is
// drawn largest, chosen again every LABEL_RESELECT_MS while the camera moves
// and once when it stops.
var LABEL_MAX_DOM = 1000;
var LABEL_RESELECT_MS = 150;
// The camera is at rest once it has not moved for this long: what is kept for
// the still picture (the labels chosen for the view) is done then.
var CAMERA_REST_MS = 200;
// Edges are hidden from the moment a drag, a wheel turn or a pinch moves the
// camera until it rests, on a map of more edges than this. Infinity: never,
// every edge is drawn in every frame, as it always was (the 2D map hides its
// edges while it moves).
var EDGES_REST_ONLY_ABOVE = Infinity;
// Keyboard, with the canvas focused: an arrow key orbits by this angle, with
// Shift it moves the view by this share of the distance to the orbit centre.
var KEY_ORBIT_STEP = Math.PI / 36;
var KEY_PAN_FRAC = 0.08;
var FOCUS_RING_PX = 3;
// A finger is wider than most channels are drawn: a tap that hits none selects
// the one drawn nearest, when its edge is within this many CSS pixels.
var TOUCH_PICK_RADIUS_PX = 12;
var CANVAS_LABEL = '3D map of the network. Arrow keys rotate the view, Shift and an arrow key move it, ' +
    'plus and minus zoom, 0 resets it. Page Down and Page Up select the next and the previous channel, ' +
    'largest first; Escape clears the selection.';

// =============================================================================
// State
// =============================================================================

var nodes_index = {}; // id → node record (position, size, metadata, idx, orig_color, dim)
var node_list = []; // instance index → node record: node_list[node.idx] === node
var node_mesh = null; // the single THREE.InstancedMesh drawing every channel
var node_capacity = 0; // instances node_mesh has room for
var edge_segments = null; // single LineSegments2 for all edges
var edge_colors = null; // its colour buffer: one r,g,b per line segment
var arrow_mesh = null; // single THREE.InstancedMesh of cone arrowheads, built when arrows are first shown
var edge_list = []; // [{source, target, src, tgt, weight}]; edge n owns segments n*CURVE_SEGMENTS …
var edge_focus = null; // Set of node ids whose edges keep their colour (a selection), null: every edge does
var has_self_loops = false;

var adj_out = {}; // id → Set of target ids
var adj_in = {}; // id → Set of source ids

var active_strategy = null;
var community_color_maps = {};
var community_strategy_data = {}; // strategies + runtime-coloured colourings (environment depth)
var community_payload = null; // raw communities.json of the current data dir, re-coloured on theme change
var accessory_data = null;

var selected_node_id = null;
var selection_announcement = ''; // what the last selection said, repeated once the search dialog has closed
var hovered_node_id = null;
var current_size_key = 'in_deg';
var current_group = '';
var labels_mode = 'on_size';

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
var active_year = null;
var year_sequence = [];
var _year_switcher_inited = false;
var year_cache = {};
var year_cache_pend = {};
var animation_frame_id_3d = null;

var active_layout = 'fa2';
var layout_cache_3d = {};
var layout_anim_id = null;
var _layout_bbox = null; // bounding box of the initial FA2 3D layout; used to rescale extra layouts
var colored_edges = true;
var show_edge_weight = false; // off by default; maps edge weight → line thickness
var show_edge_arrows = false; // off by default; draws a cone arrowhead at each edge's target
var edge_opacity_3d = EDGE_OPACITY; // live edge-line alpha; re-syncs to the style on style change, overridable by the opacity slider
var active_theme_3d = 'dark';

// Diameter-derived size bounds (set in build_graph, reused in apply_node_size)
var g_size_min = 1;
var g_size_max = 10;
var g_label_threshold = 5;

// Labels: only the ones shown exist, as CSS2DObjects in labels_group.
var labels_group = null;
var active_labels = new Map(); // node id → CSS2DObject
var label_candidates = []; // the nodes the label mode asks a label for
var label_selection = []; // the ones shown among them (all, unless labels_by_view)
var labels_by_view = false; // more candidates than LABEL_MAX_DOM: the selection follows the camera
var labels_frozen = false; // a period transition keeps the labels it started with until it ends
var last_label_select = 0;
var label_drawn = new Float64Array(0); // scratch of select_labels: each candidate's radius on screen

// Drawing on demand: a frame is drawn when something changed, never otherwise.
var frame_id = null; // the pending requestAnimationFrame, null when none
var draw_pending = false; // something changed that the next frame has to draw
var camera_dirty = false; // the camera moved since the last frame
var camera_at_rest = true; // it has not moved for CAMERA_REST_MS
var last_camera_move = 0; // when it last did, on the clock of requestAnimationFrame
var user_moving = false; // a drag, a wheel turn or a pinch began and the camera has not rested since
var user_holding = false; // between the controls' 'start' and 'end': a button or a finger is down
var coast_frames = 0; // frames still to run for the controls' damping after the camera last moved
var hover_frame_id = null;
var hover_x = 0;
var hover_y = 0;
var key_order = null; // the channels in keyboard order, largest first; null: to compute

// =============================================================================
// Three.js objects
// =============================================================================

var scene, camera, renderer, label_renderer, controls;
var raycaster = new THREE.Raycaster();
var pointer = new THREE.Vector2();
var CLICK_MOVE_TOLERANCE = 5; // px the pointer may stray, button down, and still click
var press_start = null; // where the button went down, null for touch
var press_touch = false; // the last press was a finger
var press_dragged = false; // the pointer strayed further than that since
var sphere_geoms = {}; // 'AxB' → THREE.SphereGeometry, shared by every map of the page, never disposed
var node_material = new THREE.MeshLambertMaterial({ color: 0xffffff }); // × the instance's colour
// Unit cone pointing +Y (apex at +0.5, base at -0.5); scaled/oriented per edge.
var cone_geom = new THREE.ConeGeometry(1, 1, 10);
var fade_color = new THREE.Color(FADE_COLOR_HEX);

// Reused scratch objects so per-edge arrow transforms don't allocate in hot loops.
var _AR_UP = new THREE.Vector3(0, 1, 0);
var _ar_sp = new THREE.Vector3();
var _ar_tp = new THREE.Vector3();
var _ar_cp = new THREE.Vector3();
var _ar_dir = new THREE.Vector3();
var _ar_pos = new THREE.Vector3();
var _ar_q = new THREE.Quaternion();
var _ar_scl = new THREE.Vector3();
var _ar_zero = new THREE.Matrix4().makeScale(0, 0, 0);
var _GRAY3 = new THREE.Color(0.30, 0.30, 0.30);
var _c1 = [0, 0, 0];
var _c2 = [0, 0, 0];
var _view_proj = new THREE.Matrix4();
var _key_offset = new THREE.Vector3();
var _key_sph = new THREE.Spherical();
var _key_move = new THREE.Vector3();

// =============================================================================
// Helpers
// =============================================================================

function el(id) { return document.getElementById(id); }


function parse_color(css_rgb) {
    var parts = css_rgb.split(',').map(function(s) { return parseInt(s.trim(), 10); });
    return new THREE.Color(parts[0] / 255, parts[1] / 255, parts[2] / 255);
}

// The colour of an edge between two node colours, as [r, g, b].
function avg_darken(c1, c2) {
    _c1[0] = c1.r;
    _c1[1] = c1.g;
    _c1[2] = c1.b;
    _c2[0] = c2.r;
    _c2[1] = c2.g;
    _c2[2] = c2.b;
    return avgColor(_c1, _c2, EDGE_DARKEN);
}

// Quadratic Bézier control point: mid offset perpendicular to edge direction
var _up = new THREE.Vector3(0, 1, 0);
var _alt = new THREE.Vector3(1, 0, 0);
var _cc_dir = new THREE.Vector3();
var _cc_perp = new THREE.Vector3();

function curve_control(src_pos, tgt_pos, out) {
    out.addVectors(src_pos, tgt_pos).multiplyScalar(0.5);
    _cc_dir.subVectors(tgt_pos, src_pos);
    var len = _cc_dir.length();
    if (len < 1e-9) return out;
    _cc_perp.crossVectors(_cc_dir, _up);
    if (_cc_perp.length() < 1e-6) _cc_perp.crossVectors(_cc_dir, _alt);
    _cc_perp.normalize().multiplyScalar(len * CURVATURE);
    return out.add(_cc_perp);
}

// Whether edges are drawn curved in the active style: the curved styles (dark/light)
// bow every edge — a two-way tie's two directions then land on opposite arcs and
// separate; the straight styles (minimal/print) draw every edge straight, so a
// two-way tie's two edges superpose, by design.
function _edge_curves() {
    return (THEMES_3D[active_theme_3d] || THEMES_3D.dark).curve_edges;
}

// Control point for an edge, written into `out`: a perpendicular offset (a curved
// arc) when curved, else the plain midpoint, which collapses the quadratic Bézier
// to a straight line.
function _control_point(src_pos, tgt_pos, curved, out) {
    if (curved) return curve_control(src_pos, tgt_pos, out);
    return out.addVectors(src_pos, tgt_pos).multiplyScalar(0.5);
}

// =============================================================================
// Scene initialisation
// =============================================================================

function init_three() {
    var container = el('canvas-container');

    scene = new THREE.Scene();
    scene.background = new THREE.Color(BG_COLOR);

    // Ambient light keeps dark sides readable; directional light follows the
    // camera so shading is consistent regardless of graph orientation.
    scene.add(new THREE.AmbientLight(0xffffff, 0.70));
    var cam_light = new THREE.DirectionalLight(0xffffff, 0.85);
    cam_light.position.set(0, 0, 1); // local space: points straight at the scene

    camera = new THREE.PerspectiveCamera(60, container.clientWidth / container.clientHeight, 0.01, 1e8);
    camera.position.z = 2000;
    camera.add(cam_light);
    scene.add(camera);

    labels_group = new THREE.Group();
    scene.add(labels_group);

    renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, MAX_PIXEL_RATIO));
    renderer.setSize(container.clientWidth, container.clientHeight);
    container.appendChild(renderer.domElement);

    label_renderer = new CSS2DRenderer();
    label_renderer.setSize(container.clientWidth, container.clientHeight);
    label_renderer.domElement.style.position = 'absolute';
    label_renderer.domElement.style.top = '0';
    label_renderer.domElement.style.pointerEvents = 'none';
    container.appendChild(label_renderer.domElement);

    // One finger orbits and two pinch or pan (the controls' defaults); they also set
    // touch-action: none on the canvas, without which a phone scrolls the page instead.
    controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.05;
    controls.screenSpacePanning = false;
    // Fired by every update() that moved the camera: a drag, the wheel, a pinch, the
    // damping that follows them, auto-rotation.
    controls.addEventListener('change', function() {
        camera_dirty = true;
        request_render();
    });
    controls.addEventListener('start', function() {
        user_moving = true;
        user_holding = true;
    });
    controls.addEventListener('end', function() {
        user_holding = false;
        if (camera_at_rest) user_moving = false;
    });

    window.addEventListener('resize', on_resize);
    renderer.domElement.addEventListener('pointerdown', on_canvas_pointerdown);
    renderer.domElement.addEventListener('pointermove', on_canvas_pointermove);
    renderer.domElement.addEventListener('click', on_canvas_click);
    renderer.domElement.addEventListener('mousemove', on_canvas_mousemove);
    renderer.domElement.addEventListener('webglcontextrestored', request_render);
    init_canvas_keyboard(renderer.domElement);
    // Whatever a control of the page changed, the picture follows: a frame costs
    // nothing next to a frame forgotten.
    ['change', 'input', 'click'].forEach(function(type) {
        document.addEventListener(type, request_render, true);
    });

    request_render();
}

// Ask for a frame. Any number of calls before the next repaint draw one frame.
function request_render() {
    draw_pending = true;
    if (frame_id === null) frame_id = requestAnimationFrame(render_frame);
}

// Once the camera's step per frame falls under what the controls report as a
// change, their damping still has 1 / dampingFactor such steps to travel, in
// changes further and further apart: none is left after this many frames.
function _damping_tail_frames() {
    var d = controls.dampingFactor;
    return (controls.enableDamping && d > 0 && d < 1) ? Math.ceil(Math.log(d) / Math.log(1 - d)) : 0;
}

// One repaint. It draws when something changed, and runs again only while the
// camera moves (a drag, the damping after it, auto-rotation), has not yet rested
// or may still move (the damping's tail, about a second, in which most frames
// draw nothing): a map nobody touches draws nothing and runs nothing.
function render_frame(now) {
    frame_id = null;
    controls.update(); // advances damping and auto-rotation; fires 'change' when the camera moved
    var moved = camera_dirty;
    camera_dirty = false;
    var came_to_rest = false;
    if (moved) {
        camera_at_rest = false;
        last_camera_move = now;
        coast_frames = _damping_tail_frames();
    } else {
        if (coast_frames > 0) coast_frames--;
        if (!camera_at_rest && now - last_camera_move >= CAMERA_REST_MS) {
            camera_at_rest = true;
            came_to_rest = true;
            if (!user_holding) user_moving = false; // a drag that pauses is still a drag
        }
    }

    if (labels_by_view && !labels_frozen && (came_to_rest || (moved && now - last_label_select >= LABEL_RESELECT_MS))) {
        select_labels();
    }
    if (animation_frame_id_3d === null && edge_list.length > EDGES_REST_ONLY_ABOVE) {
        var hide_edges = user_moving && !camera_at_rest;
        if (edge_segments && edge_segments.visible === hide_edges) {
            edge_segments.visible = !hide_edges;
            draw_pending = true;
        }
        if (arrow_mesh) arrow_mesh.visible = show_edge_arrows && !hide_edges;
    }
    if (draw_pending) {
        draw_pending = false;
        renderer.render(scene, camera);
        label_renderer.render(scene, camera);
    }
    if ((coast_frames > 0 || !camera_at_rest) && frame_id === null) frame_id = requestAnimationFrame(render_frame);
}

function on_resize() {
    var container = el('canvas-container');
    camera.aspect = container.clientWidth / container.clientHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(container.clientWidth, container.clientHeight);
    label_renderer.setSize(container.clientWidth, container.clientHeight);
    // Fat-line thickness is computed in the shader against the viewport size.
    if (edge_segments) edge_segments.material.resolution.set(container.clientWidth, container.clientHeight);
    camera_dirty = true; // the labels in view changed with the frame
    request_render();
}

// =============================================================================
// Nodes: one instanced mesh
// =============================================================================

function _sphere_geometry(count) {
    var level = SPHERE_DETAIL_LEVELS[SPHERE_DETAIL_LEVELS.length - 1];
    for (var i = 0; i < SPHERE_DETAIL_LEVELS.length; i++) {
        var l = SPHERE_DETAIL_LEVELS[i];
        // A sphere of a × b segments has 2a(b − 1) triangles.
        if (count * 2 * l[0] * (l[1] - 1) <= NODE_TRIANGLE_BUDGET) {
            level = l;
            break;
        }
    }
    var key = level[0] + 'x' + level[1];
    if (!sphere_geoms[key]) sphere_geoms[key] = new THREE.SphereGeometry(1, level[0], level[1]);
    return sphere_geoms[key];
}

// Make node_mesh hold node_list: a new mesh when it has no room for it (the old one
// disposed), the sphere detail that fits the count, then every transform and colour.
function _sync_node_mesh() {
    var count = node_list.length;
    var geom = _sphere_geometry(count);
    if (!node_mesh || count > node_capacity) {
        if (node_mesh) {
            scene.remove(node_mesh);
            node_mesh.dispose(); // frees the per-instance matrix and colour buffers
        }
        node_capacity = Math.max(count, 1);
        node_mesh = new THREE.InstancedMesh(geom, node_material, node_capacity);
        node_mesh.instanceColor = new THREE.InstancedBufferAttribute(new Float32Array(node_capacity * 3), 3);
        // Transforms are rewritten in place during animations; one object is not worth culling.
        node_mesh.frustumCulled = false;
        scene.add(node_mesh);
    } else if (node_mesh.geometry !== geom) {
        node_mesh.geometry = geom;
    }
    node_mesh.count = count;
    for (var i = 0; i < count; i++) node_list[i].idx = i;
    key_order = null;
    _write_node_transforms();
    _paint_nodes();
}

// Every node's position and size → its instance matrix (a uniform scale and a translation).
function _write_node_transforms() {
    if (!node_mesh) return;
    var arr = node_mesh.instanceMatrix.array;
    for (var i = 0, n = node_list.length; i < n; i++) {
        var node = node_list[i];
        var o = i * 16;
        arr[o] = node.size;
        arr[o + 5] = node.size;
        arr[o + 10] = node.size;
        arr[o + 12] = node.x;
        arr[o + 13] = node.y;
        arr[o + 14] = node.z;
    }
    node_mesh.instanceMatrix.needsUpdate = true;
    request_render();
}

// Every node's colour: its own, or the fade colour when it is dimmed (node.dim).
function _paint_nodes() {
    if (!node_mesh) return;
    var arr = node_mesh.instanceColor.array;
    for (var i = 0, n = node_list.length; i < n; i++) {
        var node = node_list[i];
        var c = node.dim ? fade_color : node.orig_color;
        arr[i * 3] = c.r;
        arr[i * 3 + 1] = c.g;
        arr[i * 3 + 2] = c.b;
    }
    node_mesh.instanceColor.needsUpdate = true;
    request_render();
}

// The channel under a point of the page, the nearest to the camera when several
// are: the ray through that point against every sphere, read from the instance
// matrices (a few arithmetic operations per channel, no mesh, no triangle).
function node_at(client_x, client_y) {
    if (!node_mesh || !node_list.length) return null;
    var rect = renderer.domElement.getBoundingClientRect();
    pointer.x = ((client_x - rect.left) / rect.width) * 2 - 1;
    pointer.y = -((client_y - rect.top) / rect.height) * 2 + 1;
    raycaster.setFromCamera(pointer, camera);
    var o = raycaster.ray.origin,
        d = raycaster.ray.direction;
    var arr = node_mesh.instanceMatrix.array;
    var best = -1,
        best_t = Infinity;
    for (var i = 0, n = node_list.length; i < n; i++) {
        var k = i * 16;
        var r = arr[k];
        var lx = arr[k + 12] - o.x,
            ly = arr[k + 13] - o.y,
            lz = arr[k + 14] - o.z;
        var along = lx * d.x + ly * d.y + lz * d.z;
        var off2 = lx * lx + ly * ly + lz * lz - along * along;
        if (off2 > r * r) continue;
        var half = Math.sqrt(r * r - off2);
        var t = along - half;
        if (t < 0) t = along + half; // the camera is inside the sphere
        if (t < 0 || t >= best_t) continue;
        best_t = t;
        best = i;
    }
    return best >= 0 ? node_list[best] : null;
}

// The channel drawn nearest to a point of the page, when the edge of its disc is
// within `reach` CSS pixels of it; null when none is. For a finger: node_at()
// first, this when the tap hit nothing.
function node_near(client_x, client_y, reach) {
    if (!node_list.length) return null;
    var rect = renderer.domElement.getBoundingClientRect();
    camera.updateMatrixWorld();
    _view_proj.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse);
    var m = _view_proj.elements;
    // A sphere of radius r at depth w covers r × this ÷ w pixels.
    var px_per_unit = camera.projectionMatrix.elements[5] * rect.height / 2;
    var best = null,
        best_gap = reach;
    for (var i = 0, n = node_list.length; i < n; i++) {
        var node = node_list[i];
        var w = m[3] * node.x + m[7] * node.y + m[11] * node.z + m[15];
        if (w <= 0) continue; // behind the camera
        var sx = rect.left + ((m[0] * node.x + m[4] * node.y + m[8] * node.z + m[12]) / w + 1) / 2 * rect.width;
        var sy = rect.top + (1 - (m[1] * node.x + m[5] * node.y + m[9] * node.z + m[13]) / w) / 2 * rect.height;
        var gap = Math.hypot(sx - client_x, sy - client_y) - node.size * px_per_unit / w;
        if (gap < best_gap) {
            best_gap = gap;
            best = node;
        }
    }
    return best;
}

// =============================================================================
// Graph building
// =============================================================================

function node_size_from_metric(metric_val, minV, range) {
    var t = (metric_val - minV) / range;
    return g_size_min + t * (g_size_max - g_size_min);
}

function build_graph(pos_data, ch_data) {
    var measure_map = {};
    ch_data.nodes.forEach(function(n) { measure_map[n.id] = n; });

    // ── 1. Spatial bounding box → diameter → size bounds ──────────────────────
    var min_x = Infinity,
        max_x = -Infinity;
    var min_y = Infinity,
        max_y = -Infinity;
    var min_z = Infinity,
        max_z = -Infinity;
    pos_data.nodes.forEach(function(p) {
        if (p.x < min_x) min_x = p.x;
        if (p.x > max_x) max_x = p.x;
        if (p.y < min_y) min_y = p.y;
        if (p.y > max_y) max_y = p.y;
        if (p.z < min_z) min_z = p.z;
        if (p.z > max_z) max_z = p.z;
    });
    var dx = max_x - min_x,
        dy = max_y - min_y,
        dz = max_z - min_z;
    _layout_bbox = { cx: (min_x + max_x) / 2, cy: (min_y + max_y) / 2, cz: (min_z + max_z) / 2, w: dx || 1, h: dy || 1, d: dz || 1 };
    var diameter = Math.sqrt(dx * dx + dy * dy + dz * dz) || 1;
    g_size_min = diameter * SIZE_MIN_FRAC;
    g_size_max = diameter * SIZE_MAX_FRAC;
    g_label_threshold = g_size_min + LABEL_SIZE_FRAC * (g_size_max - g_size_min);

    // ── 2. Metric range for initial size key ───────────────────────────────────
    var vals = ch_data.nodes.map(function(n) { return n[current_size_key] || 0; });
    var minV = arrMin(vals);
    var range = (arrMax(vals) - minV) || 1;

    // ── 3. Node records, then the one mesh that draws them ─────────────────────
    pos_data.nodes.forEach(function(pos) {
        var m = measure_map[pos.id] || {};
        var size = node_size_from_metric((m[current_size_key] || 0), minV, range);
        var color = m.color ? parse_color(m.color) : new THREE.Color(0.5, 0.5, 0.5);

        var node = Object.assign({}, m, {
            id: pos.id,
            x: pos.x,
            y: pos.y,
            z: pos.z,
            size: size,
            orig_color: color,
            dim: false,
            idx: node_list.length,
        });
        nodes_index[pos.id] = node;
        node_list.push(node);
    });
    _sync_node_mesh();
    refresh_labels();

    // ── 4. Edges ───────────────────────────────────────────────────────────────
    _build_edges(pos_data.edges);
}

// (Re)build everything that depends on the edge list: adjacency, the line object
// and, when shown, the arrowheads; what they replace is disposed. The caller
// paints them (apply_strategy_colors or rebuild_edge_colors).
function _build_edges(edges) {
    _dispose_edges();
    edge_list = [];
    edge_focus = null;
    has_self_loops = false;
    node_list.forEach(function(node) {
        adj_out[node.id] = new Set();
        adj_in[node.id] = new Set();
    });
    edges.forEach(function(e) {
        var src = nodes_index[e.source];
        var tgt = nodes_index[e.target];
        if (!src || !tgt) return;
        edge_list.push({ source: e.source, target: e.target, src: src, tgt: tgt, weight: e.weight });
        if (src === tgt) has_self_loops = true;
        adj_out[e.source].add(e.target);
        adj_in[e.target].add(e.source);
    });

    // Each edge is a quadratic Bézier approximated with CURVE_SEGMENTS line
    // segments, each an instance of the fat line: 2 vertices (6 floats) of position
    // and one colour per segment.
    var n_segments = edge_list.length * CURVE_SEGMENTS;
    var positions = new Float32Array(n_segments * 6);
    _write_edge_positions(positions);
    edge_colors = new Float32Array(n_segments * 3);
    edge_segments = _build_edge_object(positions, edge_colors, n_segments, edge_opacity_3d);
    scene.add(edge_segments);
    apply_edge_widths_3d();
    if (show_edge_arrows) _build_arrow_mesh();
}

function _dispose_edges() {
    if (edge_segments) {
        scene.remove(edge_segments);
        edge_segments.geometry.dispose();
        edge_segments.material.dispose();
        edge_segments = null;
        edge_colors = null;
    }
    _dispose_arrow_mesh();
}

// The Bézier weights of the CURVE_SEGMENTS + 1 points of an edge: the same
// arithmetic, in the same order, as THREE.QuadraticBezierCurve3.getPoints().
var _BEZIER = (function() {
    var out = [];
    for (var i = 0; i <= CURVE_SEGMENTS; i++) {
        var t = i / CURVE_SEGMENTS;
        var k = 1 - t;
        out.push([k * k, 2 * (1 - t) * t, t * t]);
    }
    return out;
})();

// Write every edge's line segments into `arr` (6 floats per segment: start, end),
// from the nodes' current positions and sizes. No object is allocated per edge:
// a layout animation calls this at every frame.
function _write_edge_positions(arr) {
    var curved = _edge_curves();
    for (var n = 0, count = edge_list.length; n < count; n++) {
        var e = edge_list[n];
        var src = e.src,
            tgt = e.tgt;
        var sx, sy, sz, tx, ty, tz, cx, cy, cz;
        if (src === tgt) {
            var arm = src.size * SELF_LOOP_ARM,
                peak = src.size * SELF_LOOP_HEIGHT;
            sx = src.x - arm;
            sy = src.y;
            sz = src.z;
            tx = src.x + arm;
            ty = src.y;
            tz = src.z;
            cx = src.x;
            cy = src.y + peak;
            cz = src.z;
        } else {
            _ar_sp.set(src.x, src.y, src.z);
            _ar_tp.set(tgt.x, tgt.y, tgt.z);
            _control_point(_ar_sp, _ar_tp, curved, _ar_cp);
            sx = src.x;
            sy = src.y;
            sz = src.z;
            tx = tgt.x;
            ty = tgt.y;
            tz = tgt.z;
            cx = _ar_cp.x;
            cy = _ar_cp.y;
            cz = _ar_cp.z;
        }
        var o = n * CURVE_SEGMENTS * 6;
        var px = sx,
            py = sy,
            pz = sz;
        for (var i = 1; i <= CURVE_SEGMENTS; i++) {
            var w = _BEZIER[i];
            var qx = w[0] * sx + w[1] * cx + w[2] * tx,
                qy = w[0] * sy + w[1] * cy + w[2] * ty,
                qz = w[0] * sz + w[1] * cz + w[2] * tz;
            arr[o] = px;
            arr[o + 1] = py;
            arr[o + 2] = pz;
            arr[o + 3] = qx;
            arr[o + 4] = qy;
            arr[o + 5] = qz;
            o += 6;
            px = qx;
            py = qy;
            pz = qz;
        }
    }
}

// =============================================================================
// Fat-line edges (variable thickness)
// =============================================================================
// WebGL ignores LineBasicMaterial.linewidth, so variable-width edges use the
// "fat lines" addon (LineSegments2 + LineMaterial): every line segment is an
// instance, its two ends in one interleaved buffer (`instanceStart.data`). A
// segment has one colour, so both of the addon's colour attributes read the same
// r,g,b of `edge_colors`. Per-segment width is carried by an extra `instanceWidth`
// instanced attribute that a tiny onBeforeCompile patch multiplies into the line
// half-width.

function _make_edge_material(opacity) {
    var mat = new LineMaterial({
        vertexColors: true,
        transparent: true,
        opacity: opacity,
        linewidth: 1, // base; per-instance instanceWidth carries the actual px width
        worldUnits: false, // linewidth is in screen pixels (zoom-independent)
    });
    var container = el('canvas-container');
    // Fat-line width divides by resolution in the shader; fall back to the window
    // size if the container reports 0 (e.g. built while the tab is backgrounded),
    // so edges never collapse to a zero-width / NaN line. on_resize keeps it current.
    var rw = container.clientWidth || window.innerWidth || 1;
    var rh = container.clientHeight || window.innerHeight || 1;
    mat.resolution.set(rw, rh);
    mat.onBeforeCompile = function(shader) {
        shader.vertexShader = shader.vertexShader
            .replace(
                'attribute vec3 instanceStart;',
                'attribute vec3 instanceStart;\nattribute float instanceWidth;')
            .replace('offset *= linewidth;', 'offset *= linewidth * instanceWidth;')
            .replace('float hw = linewidth * 0.5;', 'float hw = linewidth * instanceWidth * 0.5;');
    };
    // All edge materials share the identical patch, so they can share one program.
    mat.customProgramCacheKey = function() { return 'pulpit-edge-width'; };
    return mat;
}

// Build the single LineSegments2 carrying every edge. `positions` is the flat
// [x,y,z, x,y,z, …] array (2 vertices per segment), `colors` the [r,g,b, …] one
// (one colour per segment); `n_instances` is the segment count.
function _build_edge_object(positions, colors, n_instances, opacity) {
    var geom = new LineSegmentsGeometry();
    geom.setPositions(positions);
    var color_buffer = new THREE.InstancedInterleavedBuffer(colors, 3, 1);
    geom.setAttribute('instanceColorStart', new THREE.InterleavedBufferAttribute(color_buffer, 3, 0));
    geom.setAttribute('instanceColorEnd', new THREE.InterleavedBufferAttribute(color_buffer, 3, 0));
    // Per-segment width; filled by apply_edge_widths_3d() before first paint.
    var widths = new Float32Array(n_instances);
    widths.fill(EDGE_WEIGHT_BASE_PX);
    geom.setAttribute('instanceWidth', new THREE.InstancedBufferAttribute(widths, 1));
    var obj = new LineSegments2(geom, _make_edge_material(opacity));
    // Positions are rewritten in place during layout/year animations without
    // recomputing the bounding sphere; skip culling so edges never blink out.
    obj.frustumCulled = false;
    return obj;
}

// Set each edge's instanceWidth from its weight when the "show edge weight"
// toggle is on; otherwise a uniform thin base width. One width value per segment
// (CURVE_SEGMENTS segments per edge, contiguous).
function apply_edge_widths_3d() {
    if (!edge_segments) return;
    var wattr = edge_segments.geometry.getAttribute('instanceWidth');
    if (!wattr) return;
    var arr = wattr.array;
    if (!show_edge_weight) {
        arr.fill(EDGE_WEIGHT_BASE_PX);
    } else {
        var weights = edge_list.map(function(e) { return e.weight || 0; });
        var scale = makeEdgeWidthScale(weights, EDGE_WEIGHT_MIN_PX, EDGE_WEIGHT_MAX_PX, EDGE_WEIGHT_BASE_PX);
        edge_list.forEach(function(e, n) {
            var px = scale(e.weight || 0);
            var seg0 = n * CURVE_SEGMENTS;
            for (var i = 0; i < CURVE_SEGMENTS; i++) arr[seg0 + i] = px;
        });
    }
    wattr.needsUpdate = true;
    request_render();
}

// =============================================================================
// Cone arrowheads (one InstancedMesh instance per edge)
// =============================================================================

// Compose the world matrix for an edge's arrowhead: a cone whose tip sits on the
// target node's surface and points along the curve's tangent at the target.
// Returns false for self-loops / degenerate edges (which get no arrow).
function _edge_arrow_transform(e, curved, outMatrix) {
    var src = e.src,
        tgt = e.tgt;
    if (src === tgt) return false;
    _ar_sp.set(src.x, src.y, src.z || 0);
    _ar_tp.set(tgt.x, tgt.y, tgt.z || 0);
    _control_point(_ar_sp, _ar_tp, curved, _ar_cp);
    _ar_dir.subVectors(_ar_tp, _ar_cp); // curve tangent at the target end
    if (_ar_dir.lengthSq() < 1e-12) _ar_dir.subVectors(_ar_tp, _ar_sp);
    if (_ar_dir.lengthSq() < 1e-12) return false;
    _ar_dir.normalize();
    var len = tgt.size * ARROW_LEN_FACTOR;
    var rad = tgt.size * ARROW_RADIUS_FACTOR;
    // Cone apex (local +len/2 after scaling) should land on the node surface, i.e.
    // at tp - dir*radius; so the cone centre sits a further len/2 back along dir.
    _ar_pos.copy(_ar_tp).addScaledVector(_ar_dir, -(tgt.size + len / 2));
    _ar_q.setFromUnitVectors(_AR_UP, _ar_dir);
    _ar_scl.set(rad, len, rad);
    outMatrix.compose(_ar_pos, _ar_q, _ar_scl);
    return true;
}

function _dispose_arrow_mesh() {
    if (!arrow_mesh) return;
    scene.remove(arrow_mesh);
    arrow_mesh.dispose(); // frees the per-instance matrix/color buffers
    arrow_mesh.material.dispose(); // cone_geom is shared — never disposed here
    arrow_mesh = null;
}

// (Re)create the arrowhead InstancedMesh for the current edge_list, disposing any
// previous one. Only called while arrows are shown: a map that never shows them
// never pays for one cone per edge. The caller paints it (_paint_edges).
function _build_arrow_mesh() {
    _dispose_arrow_mesh();
    var n = edge_list.length;
    if (!n) return;
    var mat = new THREE.MeshBasicMaterial({ transparent: true, opacity: ARROW_OPACITY });
    arrow_mesh = new THREE.InstancedMesh(cone_geom, mat, n);
    arrow_mesh.instanceColor = new THREE.InstancedBufferAttribute(new Float32Array(n * 3), 3);
    arrow_mesh.frustumCulled = false;
    arrow_mesh.visible = show_edge_arrows;
    _update_arrow_matrices();
    scene.add(arrow_mesh);
}

// Recompute every arrowhead's transform (after node positions move).
function _update_arrow_matrices() {
    if (!arrow_mesh) return;
    var m = new THREE.Matrix4();
    var curved = _edge_curves();
    for (var i = 0, n = edge_list.length; i < n; i++) {
        arrow_mesh.setMatrixAt(i, _edge_arrow_transform(edge_list[i], curved, m) ? m : _ar_zero);
    }
    arrow_mesh.instanceMatrix.needsUpdate = true;
    request_render();
}

// =============================================================================
// Edge colours
// =============================================================================

// Paint every edge (and its arrowhead, when there is one): with a selection
// (edge_focus) the edges between two of its channels keep the average of their
// colours and the others fade; without, every edge has its base colour.
function _paint_edges() {
    var arr = edge_segments ? edge_colors : null;
    var arrows = arrow_mesh ? arrow_mesh.instanceColor.array : null;
    var r, g, b;
    for (var n = 0, count = edge_list.length; n < count; n++) {
        var e = edge_list[n];
        if (edge_focus ? (edge_focus.has(e.source) && edge_focus.has(e.target)) : colored_edges) {
            var c = avg_darken(e.src.orig_color, e.tgt.orig_color);
            r = c[0];
            g = c[1];
            b = c[2];
        } else {
            var flat = edge_focus ? fade_color : _GRAY3;
            r = flat.r;
            g = flat.g;
            b = flat.b;
        }
        if (arr) {
            var o = n * CURVE_SEGMENTS * 3;
            for (var i = 0; i < CURVE_SEGMENTS; i++) {
                arr[o] = r;
                arr[o + 1] = g;
                arr[o + 2] = b;
                o += 3;
            }
        }
        if (arrows) {
            arrows[n * 3] = r;
            arrows[n * 3 + 1] = g;
            arrows[n * 3 + 2] = b;
        }
    }
    if (arr) edge_segments.geometry.attributes.instanceColorStart.data.needsUpdate = true;
    if (arrows) arrow_mesh.instanceColor.needsUpdate = true;
    request_render();
}

// Every edge back to its base colour (called after node colour changes).
function rebuild_edge_colors() {
    edge_focus = null;
    if (!edge_list.length) return;
    _paint_edges();
}

function _rebuild_edge_positions() {
    if (!edge_segments || !edge_list.length) return;
    var posBuf = edge_segments.geometry.attributes.instanceStart.data;
    _write_edge_positions(posBuf.array);
    posBuf.needsUpdate = true;
    _update_arrow_matrices();
    request_render();
}

// =============================================================================
// Themes, layout switching
// =============================================================================

// Hex CSS string of the active theme's canvas — what the environment-depth palette contrasts against.
function _current_bg_hex() {
    var t = THEMES_3D[active_theme_3d] || THEMES_3D.dark;
    return '#' + t.bg.toString(16).padStart(6, '0');
}

function apply_theme_3d(theme) {
    var t = THEMES_3D[theme] || THEMES_3D.dark;
    var prev_curve_edges = (THEMES_3D[active_theme_3d] || THEMES_3D.dark).curve_edges;
    active_theme_3d = theme;
    if (scene) scene.background.setHex(t.bg);
    fade_color.setHex(t.fade);
    // Edge opacity re-syncs to the style's tuned value; the slider re-defaults to it.
    edge_opacity_3d = t.edge_opacity;
    var op_slider = el('edge-opacity-slider');
    if (op_slider) op_slider.value = edge_opacity_3d;
    if (edge_segments) edge_segments.material.opacity = edge_opacity_3d;
    // Edges curve in dark/light but are straight in minimal/print; when that flips,
    // rebuild the edge geometry (and arrowheads) to match.
    if (t.curve_edges !== prev_curve_edges) _rebuild_edge_positions();
    // What is dimmed takes the new theme's fade colour.
    _paint_nodes();
    if (edge_focus) _paint_edges();
    document.body.setAttribute('data-theme3d', theme);
    var bgHex = '#' + t.bg.toString(16).padStart(6, '0');
    document.documentElement.style.backgroundColor = bgHex;
    // The environment-depth colours are derived from the canvas colour: re-derive them for the new
    // theme and repaint + re-legend when that colouring is the active one.
    if (community_payload) {
        community_strategy_data = mergeColorings(community_payload, bgHex);
        community_color_maps = buildCommunityColorMaps(community_strategy_data);
        if (active_strategy === ENV_DEPTH_KEY) {
            build_legend(community_strategy_data[active_strategy]);
            if (Object.keys(nodes_index).length) apply_strategy_colors(active_strategy);
        }
    }
    if (renderer) update_focus_ring();
    request_render();
}

// The theme a map starts in, and the one it remembers, are shared with the 2D map: utils.js initialMapTheme /
// rememberMapTheme.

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

    chips.push(THEME_LABELS[active_theme_3d] || active_theme_3d);
    chips.push(LABELS_MODE_LABELS[labels_mode] || labels_mode);
    chips.push(colored_edges ? 'Colored edges' : 'Plain edges');
    if (show_edge_weight) chips.push('Weighted width');
    if (show_edge_arrows) chips.push('Arrows');

    var html = chips.map(function(t) { return '<span class="info-chip">' + escHtml(t) + '</span>'; }).join('');
    if (current_group) {
        // The chosen group as the selector words it (a group without ties is not named by its label).
        var group_sel = el('group-select');
        var group_text = (group_sel && group_sel.selectedIndex >= 0) ? group_sel.options[group_sel.selectedIndex].text : current_group;
        html += '<span class="info-chip info-chip--filter">' + escHtml(group_text) + '</span>';
    }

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

function build_layout_selector() {
    var layouts = window.EXTRA_LAYOUTS_3D || [];
    if (!layouts.length) return;
    var sel = el('layout-select');
    sel.innerHTML = layouts.map(function(l) {
        return '<option value="' + escHtml(l) + '">' + escHtml(layout_long_label(l)) + '</option>';
    }).join('');
    el('layout-select-group').style.display = '';
}

function _rescale_to_fa2(pos_data) {
    if (!_layout_bbox) return pos_data;
    var nodes = pos_data.nodes;
    var nx0 = Infinity,
        nx1 = -Infinity,
        ny0 = Infinity,
        ny1 = -Infinity,
        nz0 = Infinity,
        nz1 = -Infinity;
    nodes.forEach(function(n) {
        if (n.x < nx0) nx0 = n.x;
        if (n.x > nx1) nx1 = n.x;
        if (n.y < ny0) ny0 = n.y;
        if (n.y > ny1) ny1 = n.y;
        var z = n.z || 0;
        if (z < nz0) nz0 = z;
        if (z > nz1) nz1 = z;
    });
    var src_w = nx1 - nx0 || 1,
        src_h = ny1 - ny0 || 1,
        src_d = nz1 - nz0 || 1;
    var scale = Math.min(_layout_bbox.w / src_w, _layout_bbox.h / src_h, _layout_bbox.d / src_d);
    var src_cx = (nx0 + nx1) / 2,
        src_cy = (ny0 + ny1) / 2,
        src_cz = (nz0 + nz1) / 2;
    return {
        nodes: nodes.map(function(n) {
            return {
                id: n.id,
                x: _layout_bbox.cx + (n.x - src_cx) * scale,
                y: _layout_bbox.cy + (n.y - src_cy) * scale,
                z: _layout_bbox.cz + ((n.z || 0) - src_cz) * scale,
            };
        }),
    };
}

function switch_layout_3d(algo) {
    active_layout = algo;
    var filename = algo === 'fa2' ? 'channel_position_3d.json' : 'channel_position_3d_' + algo + '.json';
    var key = current_data_dir + filename;
    if (layout_cache_3d[key]) { _animate_layout_3d(layout_cache_3d[key]); return; }
    fetchJson(current_data_dir + filename)
        .then(function(data) {
            var display = algo === 'fa2' ? data : _rescale_to_fa2(data);
            layout_cache_3d[key] = display;
            _animate_layout_3d(display);
        })
        .catch(function(err) {
            console.error('Failed to load layout', algo, err);
            active_layout = 'fa2';
            if (el('layout-select')) el('layout-select').value = 'fa2';
        });
}

function _animate_layout_3d(pos_data) {
    var moves = [];
    pos_data.nodes.forEach(function(np) {
        var node = nodes_index[np.id];
        if (node) moves.push({ node: node, x0: node.x, y0: node.y, z0: node.z, x1: np.x, y1: np.y, z1: np.z || 0 });
    });
    if (layout_anim_id !== null) {
        cancelAnimationFrame(layout_anim_id);
        layout_anim_id = null;
    }
    var start = performance.now(),
        DURATION = motion_ms(600);

    function step(now) {
        var raw = DURATION ? Math.min((now - start) / DURATION, 1.0) : 1.0;
        var e = raw < 0.5 ? 2 * raw * raw : -1 + (4 - 2 * raw) * raw;
        for (var i = 0; i < moves.length; i++) {
            var mv = moves[i];
            mv.node.x = mv.x0 + (mv.x1 - mv.x0) * e;
            mv.node.y = mv.y0 + (mv.y1 - mv.y0) * e;
            mv.node.z = mv.z0 + (mv.z1 - mv.z0) * e;
        }
        _write_node_transforms();
        _rebuild_edge_positions();
        update_label_positions();
        layout_anim_id = raw < 1.0 ? requestAnimationFrame(step) : null;
        if (layout_anim_id === null && labels_by_view && !labels_frozen) select_labels();
    }
    layout_anim_id = requestAnimationFrame(step);
}

// =============================================================================
// Community coloring
// =============================================================================

function apply_strategy_colors(strategy) {
    var colorMap = community_color_maps[strategy] || {};
    node_list.forEach(function(node) {
        var label = groupLabelOf(node, strategy);
        node.orig_color = (label && colorMap[label]) ?
            new THREE.Color(colorMap[label]) :
            new THREE.Color(0.8, 0.8, 0.8);
        node.dim = false;
    });
    _paint_nodes();
    rebuild_edge_colors();
}

// =============================================================================
// Node sizing
// =============================================================================

function apply_node_size(metric) {
    current_size_key = metric;
    var vals = node_list.map(function(n) { return n[metric] || 0; });
    var minV = arrMin(vals);
    var range = (arrMax(vals) - minV) || 1;
    node_list.forEach(function(node) {
        node.size = node_size_from_metric((node[metric] || 0), minV, range);
    });
    key_order = null;
    _write_node_transforms();
    // A self-loop and an arrowhead are drawn from their channel's radius.
    if (has_self_loops || arrow_mesh) _rebuild_edge_positions();
    refresh_labels();
}

// =============================================================================
// Labels
// =============================================================================
// A label is an element of the page (CSS2DRenderer places it at every frame), and
// the page holds one only for the channels whose label is shown: never more than
// LABEL_MAX_DOM, plus the one under the pointer.

function label_default_visible(node) {
    if (labels_mode === 'always') return true;
    if (labels_mode === 'never') return false;
    return node.size >= g_label_threshold;
}

function _place_label(obj, node) {
    obj.position.set(node.x, node.y + LABEL_OFFSET * node.size, node.z);
}

// Show exactly the labels of `nodes`, and the hovered channel's: the ones already
// in the page stay, the others are created or removed.
function _set_labels(nodes) {
    label_selection = nodes;
    var keep = new Set();
    for (var i = 0; i < nodes.length; i++) keep.add(nodes[i].id);
    if (hovered_node_id !== null) keep.add(hovered_node_id);
    active_labels.forEach(function(obj, id) {
        if (keep.has(id) && nodes_index[id]) return;
        labels_group.remove(obj); // the CSS2DObject takes its element out of the page
        active_labels.delete(id);
    });
    keep.forEach(function(id) {
        var node = nodes_index[id];
        if (!node) return;
        var obj = active_labels.get(id);
        if (!obj) {
            var div = document.createElement('div');
            div.className = 'node-label';
            div.textContent = node.label || id;
            obj = new CSS2DObject(div);
            active_labels.set(id, obj);
            labels_group.add(obj);
        }
        _place_label(obj, node);
    });
    request_render();
}

// The labels the mode asks for changed (the mode itself, the sizes, the channels).
function refresh_labels() {
    if (labels_frozen) return;
    label_candidates = labels_mode === 'never' ? [] : node_list.filter(label_default_visible);
    labels_by_view = label_candidates.length > LABEL_MAX_DOM;
    select_labels();
}

// Which candidates are shown: all of them when they fit in LABEL_MAX_DOM; else
// the ones in view whose sphere is drawn largest (radius ÷ depth), up to that many.
function select_labels() {
    last_label_select = performance.now();
    if (!labels_by_view) {
        _set_labels(label_candidates);
        return;
    }
    camera.updateMatrixWorld();
    _view_proj.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse);
    var m = _view_proj.elements;
    var count = label_candidates.length;
    if (label_drawn.length < count) label_drawn = new Float64Array(count);
    var in_view = 0;
    var i, node;
    for (i = 0; i < count; i++) {
        node = label_candidates[i];
        var x = node.x,
            y = node.y + LABEL_OFFSET * node.size,
            z = node.z;
        var w = m[3] * x + m[7] * y + m[11] * z + m[15];
        var sx = m[0] * x + m[4] * y + m[8] * z + m[12];
        var sy = m[1] * x + m[5] * y + m[9] * z + m[13];
        // Behind the camera or outside the frame: not drawn.
        var drawn = (w <= 0 || sx < -w || sx > w || sy < -w || sy > w) ? 0 : node.size / w;
        label_drawn[i] = drawn;
        if (drawn > 0) in_view++;
    }
    // The smallest size on screen that still gets a label: the LABEL_MAX_DOM-th largest.
    var least = 0;
    if (in_view > LABEL_MAX_DOM) least = label_drawn.slice(0, count).sort()[count - LABEL_MAX_DOM];
    var shown = [];
    for (i = 0; i < count && shown.length < LABEL_MAX_DOM; i++) {
        if (label_drawn[i] > 0 && label_drawn[i] >= least) shown.push(label_candidates[i]);
    }
    _set_labels(shown);
}

// The labels follow their channels (after positions or sizes changed).
function update_label_positions() {
    active_labels.forEach(function(obj, id) {
        var node = nodes_index[id];
        if (node) _place_label(obj, node);
    });
}

// =============================================================================
// Selection / highlight
// =============================================================================

function neighbors_of(id) {
    var ns = new Set([id]);
    (adj_out[id] || new Set()).forEach(function(t) { ns.add(t); });
    (adj_in[id] || new Set()).forEach(function(s) { ns.add(s); });
    return ns;
}

function reset_colors() {
    var was_selected = selected_node_id !== null;
    if (current_group) {
        // Keep the active group-filter dimming in sync with #group-select and the
        // info-chip instead of un-fading every node back to full colour.
        apply_group_filter(current_group);
    } else {
        node_list.forEach(function(node) { node.dim = false; });
        _paint_nodes();
        rebuild_edge_colors();
    }
    selected_node_id = null;
    el('infobar').style.display = 'none';
    if (was_selected) announce('Selection cleared.');
}

function select_node(id) {
    selected_node_id = id;
    var ns = neighbors_of(id);
    node_list.forEach(function(node) { node.dim = !ns.has(node.id); });
    _paint_nodes();
    // Dim non-incident edges (and their arrowheads)
    edge_focus = ns;
    _paint_edges();
    var shown = show_node_info(id);
    if (shown) {
        selection_announcement = shown.label + ' selected. Channel details: mutual ties ' + shown.mutual +
            ', cited by ' + shown.cited_by + ', cites ' + shown.cites + '.';
        announce(selection_announcement);
    }
}

// Select a channel and turn the camera to it (a search result, a neighbour in the panel, the keyboard).
function focus_node(id) {
    select_node(id);
    var node = nodes_index[id];
    if (node) {
        controls.target.set(node.x, node.y, node.z);
        controls.update();
    }
}

// A transition's duration: none for a reader who asked for reduced motion.
function motion_ms(ms) {
    var a11y = window.PulpitA11y;
    return (a11y && a11y.prefersReducedMotion && a11y.prefersReducedMotion()) ? 0 : ms;
}

// Tell a screen reader what a sighted reader sees change (js/a11y.js, loaded by the page).
function announce(text) {
    if (window.PulpitA11y && window.PulpitA11y.announce) window.PulpitA11y.announce(text);
}

// The browser fires a click at the end of a drag too, so rotating the map would
// select the node that ends up under the pointer, or clear the selection over
// empty space. The furthest point counts, not the last: a drag can come back to
// where it began. Touch needs none of this: there only a tap fires a click, and
// a finger moves more than a mouse during one.
function on_canvas_pointerdown(event) {
    press_touch = event.pointerType === 'touch';
    press_start = press_touch ? null : { x: event.clientX, y: event.clientY };
    press_dragged = false;
}

function on_canvas_pointermove(event) {
    if (!press_start || press_dragged || !event.buttons) return;
    press_dragged = Math.hypot(event.clientX - press_start.x, event.clientY - press_start.y) > CLICK_MOVE_TOLERANCE;
}

function on_canvas_click(event) {
    if (press_dragged) return;
    // Skip clicks while a year/layout transition is animating; selection mutates
    // the same instance attributes the animation is sweeping, so a click mid-frame
    // produces inconsistent visuals.
    if (animation_frame_id_3d !== null || layout_anim_id !== null) return;
    var hit = node_at(event.clientX, event.clientY);
    if (!hit && press_touch) hit = node_near(event.clientX, event.clientY, TOUCH_PICK_RADIUS_PX);
    if (hit) {
        if (hit.id === selected_node_id) reset_colors();
        else select_node(hit.id);
    } else if (selected_node_id) {
        reset_colors();
    }
}

// The pointer can move many times between two repaints: the channel under it is
// looked for once per repaint, where it last was.
function on_canvas_mousemove(event) {
    hover_x = event.clientX;
    hover_y = event.clientY;
    if (hover_frame_id === null) hover_frame_id = requestAnimationFrame(update_hover);
}

function update_hover() {
    hover_frame_id = null;
    var hit = node_at(hover_x, hover_y);
    var new_hover = hit ? hit.id : null;
    if (new_hover === hovered_node_id) return;
    hovered_node_id = new_hover;
    _set_labels(label_selection); // the hovered channel's label shows whatever the mode
}

// =============================================================================
// Keyboard
// =============================================================================
// The canvas takes the keyboard focus (Tab) and answers the keys CANVAS_LABEL
// names; the panel a selection opens is announced by select_node.

function init_canvas_keyboard(canvas) {
    canvas.tabIndex = 0;
    canvas.setAttribute('role', 'application');
    canvas.setAttribute('aria-label', CANVAS_LABEL);
    canvas.addEventListener('keydown', on_canvas_keydown);
    canvas.addEventListener('focus', update_focus_ring);
    canvas.addEventListener('blur', update_focus_ring);
    // Escape clears the selection from the canvas and from the panel it opened
    // (not from a dialog or a menu, which Escape closes).
    document.addEventListener('keydown', function(event) {
        if (event.key !== 'Escape' || selected_node_id === null) return;
        var active = document.activeElement;
        var in_panel = !!active && el('infobar').contains(active);
        if (active && active !== document.body && active !== canvas && !in_panel) return;
        if (document.querySelector('.modal.show')) return;
        reset_colors();
        if (in_panel) canvas.focus();
    });
}

// The focus ring: an outline inside the canvas, which fills the window, in a
// colour that shows on the theme's background; only when the focus came from
// the keyboard.
function update_focus_ring() {
    var canvas = renderer.domElement;
    var on = document.activeElement === canvas && canvas.matches(':focus-visible');
    canvas.style.outline = on ? FOCUS_RING_PX + 'px solid ' + (THEMES_3D[active_theme_3d] || THEMES_3D.dark).focus_ring : '';
    canvas.style.outlineOffset = on ? '-' + FOCUS_RING_PX + 'px' : '';
}

function on_canvas_keydown(event) {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    switch (event.key) {
        case 'ArrowLeft':
            if (event.shiftKey) pan_by(-1, 0);
            else orbit_by(-KEY_ORBIT_STEP, 0);
            break;
        case 'ArrowRight':
            if (event.shiftKey) pan_by(1, 0);
            else orbit_by(KEY_ORBIT_STEP, 0);
            break;
        case 'ArrowUp':
            if (event.shiftKey) pan_by(0, 1);
            else orbit_by(0, -KEY_ORBIT_STEP);
            break;
        case 'ArrowDown':
            if (event.shiftKey) pan_by(0, -1);
            else orbit_by(0, KEY_ORBIT_STEP);
            break;
        case '+':
        case '=':
            zoom_by(ZOOM_STEP);
            break;
        case '-':
        case '_':
            zoom_by(1 / ZOOM_STEP);
            break;
        case '0':
            reset_camera();
            break;
        case 'PageDown':
            step_selection(1);
            break;
        case 'PageUp':
            step_selection(-1);
            break;
        default:
            return;
    }
    event.preventDefault();
}

// Turn the camera around the orbit centre: `d_theta` around the vertical axis,
// `d_phi` from the pole (the angles of the controls' own drag).
function orbit_by(d_theta, d_phi) {
    _key_offset.copy(camera.position).sub(controls.target);
    _key_sph.setFromVector3(_key_offset);
    _key_sph.theta += d_theta;
    _key_sph.phi += d_phi;
    _key_sph.makeSafe(); // never over a pole
    _key_offset.setFromSpherical(_key_sph);
    camera.position.copy(controls.target).add(_key_offset);
    controls.update();
}

// Move the camera and the orbit centre together: `right` along the screen's
// horizontal, `forward` along the ground plane, as a drag with the right button does.
function pan_by(right, forward) {
    var distance = camera.position.distanceTo(controls.target) * KEY_PAN_FRAC;
    _key_move.setFromMatrixColumn(camera.matrix, 0).multiplyScalar(right * distance);
    _key_offset.setFromMatrixColumn(camera.matrix, 0);
    _key_offset.crossVectors(camera.up, _key_offset).multiplyScalar(forward * distance);
    _key_move.add(_key_offset);
    camera.position.add(_key_move);
    controls.target.add(_key_move);
    controls.update();
}

// Select the next (+1) or the previous (−1) channel, largest first, names breaking
// ties; from no selection, the largest (or the smallest, going back).
function step_selection(direction) {
    if (!node_list.length || animation_frame_id_3d !== null || layout_anim_id !== null) return;
    if (!key_order) {
        key_order = node_list.slice().sort(function(a, b) {
            return (b.size - a.size) || String(a.label || a.id).localeCompare(String(b.label || b.id));
        });
    }
    var at = selected_node_id !== null ? key_order.indexOf(nodes_index[selected_node_id]) : -1;
    var next = at < 0 ? (direction > 0 ? 0 : key_order.length - 1) : (at + direction + key_order.length) % key_order.length;
    focus_node(key_order[next].id);
}

// =============================================================================
// Infobar
// =============================================================================

function node_anchor(id) {
    var node = nodes_index[id];
    if (!node) return '';
    var color = '#' + node.orig_color.getHexString();
    var label = active_strategy ? groupLabelOf(node, active_strategy) : '';
    // A button, not a link: choosing it selects the channel on the map. The colour's group is said in words too.
    return '<button type="button" class="node-link" data-node-id="' + escHtml(id) + '">' +
        '<i class="bi bi-circle-fill" aria-hidden="true" style="color:' + color + '" title="' + escHtml(label) + '"></i> ' +
        escHtml(node.label || id) + (label ? '<span class="sr-only">, ' + escHtml(label) + '</span>' : '') + '</button>';
}

function get_group_html(id) {
    var node = nodes_index[id];
    if (!node) return '';
    var parts = [];
    for (var strategy in (node.communities || {})) {
        var lbl = node.communities[strategy] || '';
        var colorMap = community_color_maps[strategy] || {};
        var color = (lbl && colorMap[lbl]) ? colorMap[lbl] : '#ccc';
        var name = strategy.charAt(0).toUpperCase() + strategy.slice(1);
        parts.push('<i class="bi bi-circle-fill" aria-hidden="true" style="color:' + escHtml(color) + '"></i> <b>' + escHtml(name) + ':</b> ' + escHtml(lbl));
    }
    // Environment depth rides along when the export offers that colouring (0 = in target).
    if (community_strategy_data && community_strategy_data[ENV_DEPTH_KEY] &&
        node.environment_depth !== null && node.environment_depth !== undefined) {
        var dLabel = envDepthLabel(node.environment_depth);
        var dMap = community_color_maps[ENV_DEPTH_KEY] || {};
        parts.push('<i class="bi bi-circle-fill" aria-hidden="true" style="color:' + escHtml(dMap[dLabel] || '#ccc') + '"></i> <b>' +
            escHtml(strategy_label(ENV_DEPTH_KEY)) + ':</b> ' + escHtml(dLabel));
    }
    return parts.join('<br>');
}

// Fill and open the channel panel. Returns what it shows, for the announcement:
// {label, mutual, cited_by, cites}; null for an unknown channel.
function show_node_info(id) {
    var node = nodes_index[id];
    if (!node) return null;
    var tg_match = node.url ? /^https?:\/\/t\.me\/(.+)$/.exec(node.url) : null;
    var key = tg_match ? tg_match[1] : '';
    el('node_label').textContent = node.label || id;
    var url_el = el('node_url');
    url_el.textContent = key ? '@' + key : '';
    url_el.href = (node.url && /^https?:\/\//.test(node.url)) ? node.url : '#';
    url_el.hidden = !key; // no handle to show: an empty link would still take the keyboard's focus
    el('node_picture').innerHTML = node.pic ? "<img src='" + escHtml(node.pic) + "' alt='' style='max-width:60px'>" : '';
    el('node_group').innerHTML = get_group_html(id);
    el('node_followers_count').textContent = (node.fans != null) ? Number(node.fans).toLocaleString() : '—';
    el('node_messages_count').textContent = (node.messages_count != null) ? Number(node.messages_count).toLocaleString() : '—';
    el('node_activity_period').textContent = node.activity_period || '—';
    el('node_is_lost').style.display = node.is_lost ? '' : 'none';
    el('node_details').style.display = '';

    var mhtml = '';
    if (accessory_data) {
        accessory_data.measures.forEach(function(m) {
            if (BASE_MEASURE_KEYS[m[0]]) return;
            var val = node[m[0]];
            mhtml += '<br><abbr>' + escHtml(measure_label(m[0], m[1])) + '</abbr>: ' + (val != null ? val.toFixed(4) : 'N/A');
        });
    }
    el('node_measures').innerHTML = mhtml;

    var out_ids = Array.from(adj_out[id] || []);
    var in_ids = Array.from(adj_in[id] || []);
    var mut_set = new Set();
    out_ids.forEach(function(t) { if ((adj_in[id] || new Set()).has(t)) mut_set.add(t); });
    var pure_out = out_ids.filter(function(t) { return !mut_set.has(t); });
    var pure_in = in_ids.filter(function(t) { return !mut_set.has(t); });

    function render_list(ids) {
        return ids.sort(function(a, b) {
            return ((nodes_index[a] || {}).label || a).localeCompare((nodes_index[b] || {}).label || b);
        }).map(function(nid) { return '<li>' + node_anchor(nid) + '</li>'; }).join('');
    }
    var mut_arr = Array.from(mut_set);
    el('node_mutual_count').innerHTML = mut_arr.length;
    el('node_mutual_list').innerHTML = render_list(mut_arr);
    el('node_in_count').innerHTML = pure_in.length;
    el('node_in_list').innerHTML = render_list(pure_in);
    el('node_out_count').innerHTML = pure_out.length;
    el('node_out_list').innerHTML = render_list(pure_out);

    el('infobar').style.display = 'block';
    return { label: node.label || id, mutual: mut_arr.length, cited_by: pure_in.length, cites: pure_out.length };
}

// =============================================================================
// Search
// =============================================================================

function search(word, result_el) {
    result_el.innerHTML = '';
    // The modal's hide handler sets #results to display:none; undo that here (as graph.js does) so
    // results stay visible on every reopen, not just the first search after the modal was opened.
    result_el.style.display = '';
    if (word.length <= 2) { result_el.innerHTML = '<i>Search for terms of at least 3 characters.</i>'; return; }
    var escaped = word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    var pattern = new RegExp(escaped, 'i');
    var matches = node_list.filter(function(n) { return pattern.test(n.label || ''); });
    matches.sort(function(a, b) { return (a.label || '').localeCompare(b.label || ''); });
    // As in the 2D map: the count comes first, and is announced, so a reader hears how long the list is.
    var count = matches.length === 1 ? '1 channel' : matches.length + ' channels';
    var html = [];
    if (matches.length > 0) {
        html.push('<p class="search-count"><b>Results:</b> ' + count + '</p><ul class="list-unstyled node-list" role="list">');
        matches.forEach(function(n) { html.push('<li>' + node_anchor(n.id) + '</li>'); });
        html.push('</ul>');
    } else {
        html.push('<p class="search-count"><b>Results:</b> <i>No results.</i></p>');
    }
    result_el.innerHTML = html.join('');
    announce(matches.length > 0 ? count + ' found. Choose one to select it on the map.' : 'No channel found.');
}

// =============================================================================
// Camera helpers
// =============================================================================

function zoom_by(factor) {
    camera.position.lerp(controls.target, 1 - factor);
    controls.update();
}

function reset_camera() {
    if (node_list.length === 0) return;
    // The box around every sphere.
    var min_x = Infinity,
        max_x = -Infinity,
        min_y = Infinity,
        max_y = -Infinity,
        min_z = Infinity,
        max_z = -Infinity;
    node_list.forEach(function(n) {
        if (n.x - n.size < min_x) min_x = n.x - n.size;
        if (n.x + n.size > max_x) max_x = n.x + n.size;
        if (n.y - n.size < min_y) min_y = n.y - n.size;
        if (n.y + n.size > max_y) max_y = n.y + n.size;
        if (n.z - n.size < min_z) min_z = n.z - n.size;
        if (n.z + n.size > max_z) max_z = n.z + n.size;
    });
    var cx = (min_x + max_x) * 0.5,
        cy = (min_y + max_y) * 0.5,
        cz = (min_z + max_z) * 0.5;
    var maxDim = Math.max(max_x - min_x, max_y - min_y, max_z - min_z);
    var dist = maxDim / (2 * Math.tan(camera.fov * Math.PI / 360)) * 1.5;
    camera.position.set(cx, cy, cz + dist);
    controls.target.set(cx, cy, cz);
    controls.update();
    request_render();
}

// =============================================================================
// UI builders
// =============================================================================


function build_strategy_selector(communities) {
    var strategies = Object.keys(communities);
    if (strategies.length <= 1) { el('community-strategy-group').style.display = 'none'; return; }
    el('community-strategy-select').innerHTML = strategies.map(function(s) {
        // A label group's strategy is labelled with the group's name: escaped like every other name.
        return '<option value="' + escHtml(s) + '">' + escHtml(strategy_label(s)) + '</option>';
    }).join('');
    el('community-strategy-group').style.display = '';
}

function build_legend(strategyData) {
    var legend_items = [],
        group_items = ['<option value="" selected>All nodes</option>'];
    legendGroups(strategyData).forEach(function(group) {
        var color = escHtml(group.color);
        legend_items.push('<li style="padding-bottom:.75em"><i class="bi bi-circle-fill" aria-hidden="true" style="color:' + color + '"></i> ' + escHtml(group.text) + ', ' + escHtml(group.count) + ' channels</li>');
        group_items.push('<option value="' + escHtml(group.value) + '">' + escHtml(group.text) + '</option>');
    });
    el('legend').innerHTML = legend_items.join('');
    el('group-select').innerHTML = group_items.join('');
}

// =============================================================================
// Group filter
// =============================================================================

function apply_group_filter(group) {
    current_group = group;
    node_list.forEach(function(node) {
        if (!group) {
            node.dim = false;
            return;
        }
        var label = active_strategy ? groupLabelOf(node, active_strategy) : '';
        node.dim = !inFilterGroup(community_strategy_data[active_strategy], label, group);
    });
    _paint_nodes();
    rebuild_edge_colors();
}

// =============================================================================
// Data loading
// =============================================================================

function get_data() {
    return Promise.all([
        fetchJson(current_data_dir + 'channel_position_3d.json'),
        fetchJson(current_data_dir + 'channels.json'),
        fetchJson(current_data_dir + 'communities.json'),
    ]).then(function(results) {
        var pos_data = results[0];
        var ch_data = results[1];
        var comm_data = results[2];

        accessory_data = ch_data;
        community_payload = comm_data;
        community_strategy_data = mergeColorings(comm_data, _current_bg_hex());
        community_color_maps = buildCommunityColorMaps(community_strategy_data);

        var strategies = Object.keys(community_strategy_data);
        active_strategy = strategies[0] || null;

        build_strategy_selector(community_strategy_data);
        if (active_strategy) build_legend(community_strategy_data[active_strategy]);

        el('size-select').innerHTML = ch_data.measures.map(function(m) {
            return '<option value="' + escHtml(m[0]) + '">' + escHtml(measure_label(m[0], m[1])) + '</option>';
        }).join('');

        el('loading_message').innerHTML = 'Building 3D graph…';
        build_graph(pos_data, ch_data);
        if (active_strategy) apply_strategy_colors(active_strategy);
        else rebuild_edge_colors();

        el('about_graph_stats').innerHTML =
            node_list.length + ' channels, ' + edge_list.length + ' connections';
        reset_camera();
        update_info_bar();
    }).catch(function(err) {
        // textContent: a parser's message quotes the start of the file it could not read.
        el('loading_message').textContent = 'Error: ' + err.message;
        console.error(err);
    });
}

// =============================================================================
// Year switching
// =============================================================================

function preload_year_3d(data_dir) {
    if (year_cache[data_dir] || year_cache_pend[data_dir]) return Promise.resolve();
    year_cache_pend[data_dir] = true;
    return Promise.all([
        fetchJson(data_dir + 'channel_position_3d.json'),
        fetchJson(data_dir + 'channels.json'),
        fetchJson(data_dir + 'communities.json'),
    ]).then(function(results) {
        delete year_cache_pend[data_dir];
        year_cache[data_dir] = { pos: results[0], ch: results[1], comm: results[2] };
    }).catch(function(err) {
        delete year_cache_pend[data_dir];
        console.warn('preload_year_3d failed for', data_dir, err);
    });
}

function _apply_accessory_3d(ch_data, comm_data) {
    var prev_strategy = active_strategy;
    var prev_size = el('size-select') ? el('size-select').value : current_size_key;

    accessory_data = ch_data;
    community_strategy_data = comm_data.strategies;
    community_payload = comm_data;
    community_strategy_data = mergeColorings(comm_data, _current_bg_hex());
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

    el('size-select').innerHTML = ch_data.measures.map(function(m) {
        return '<option value="' + escHtml(m[0]) + '">' + escHtml(measure_label(m[0], m[1])) + '</option>';
    }).join('');
    var found = false;
    if (prev_size) {
        var opts = el('size-select').options;
        for (var i = 0; i < opts.length; i++) {
            if (opts[i].value === prev_size) {
                el('size-select').value = prev_size;
                current_size_key = prev_size;
                found = true;
                break;
            }
        }
    }
    if (!found && el('size-select').options.length > 0) current_size_key = el('size-select').value;

    // Group filter is per-year; reset so a stale label from the previous year
    // does not silently fade every node.
    var group_sel = el('group-select');
    if (group_sel) group_sel.value = '';
    current_group = '';

    update_info_bar();
}

function animate_year_transition_3d(new_pos_data, new_ch_data, duration_ms) {
    if (animation_frame_id_3d !== null) {
        cancelAnimationFrame(animation_frame_id_3d);
        animation_frame_id_3d = null;
        controls.enabled = true; // restore if previous animation was interrupted
    }

    if (edge_segments) edge_segments.visible = false;
    if (arrow_mesh) arrow_mesh.visible = false;

    var new_pos_map = {},
        new_ch_map = {};
    new_pos_data.nodes.forEach(function(n) { new_pos_map[n.id] = n; });
    new_ch_data.nodes.forEach(function(n) { new_ch_map[n.id] = n; });

    var old_nodes = node_list;
    var staying = old_nodes.filter(function(n) { return !!new_pos_map[n.id]; });
    var leaving = old_nodes.filter(function(n) { return !new_pos_map[n.id]; });
    var new_only = new_pos_data.nodes.map(function(n) { return n.id; })
        .filter(function(id) { return !nodes_index[id]; });

    var cx = 0,
        cy = 0,
        cz = 0;
    if (old_nodes.length) {
        old_nodes.forEach(function(n) {
            cx += n.x;
            cy += n.y;
            cz += (n.z || 0);
        });
        cx /= old_nodes.length;
        cy /= old_nodes.length;
        cz /= old_nodes.length;
    }

    // Departing nodes go at once (edges are hidden), their labels with them; the
    // labels of the others stay as they are until the transition ends.
    labels_frozen = true;
    leaving.forEach(function(node) {
        if (node.id === selected_node_id) {
            selected_node_id = null;
            el('infobar').style.display = 'none';
            el('node_details').style.display = 'none';
        }
        // Hover label survived: clear it so the next mousemove starts from a
        // clean state instead of a now-deleted node id.
        if (node.id === hovered_node_id) hovered_node_id = null;
        delete nodes_index[node.id];
        delete adj_out[node.id];
        delete adj_in[node.id];
    });

    // New size bounds
    var bx0 = Infinity,
        bx1 = -Infinity,
        by0 = Infinity,
        by1 = -Infinity,
        bz0 = Infinity,
        bz1 = -Infinity;
    new_pos_data.nodes.forEach(function(p) {
        if (p.x < bx0) bx0 = p.x;
        if (p.x > bx1) bx1 = p.x;
        if (p.y < by0) by0 = p.y;
        if (p.y > by1) by1 = p.y;
        var pz = p.z || 0;
        if (pz < bz0) bz0 = pz;
        if (pz > bz1) bz1 = pz;
    });
    if (!isFinite(bx0)) {
        bx0 = 0;
        bx1 = 1;
        by0 = 0;
        by1 = 1;
        bz0 = 0;
        bz1 = 1;
    }
    var new_diam = Math.sqrt(Math.pow(bx1 - bx0, 2) + Math.pow(by1 - by0, 2) + Math.pow(bz1 - bz0, 2)) || 1;
    var new_size_min = new_diam * SIZE_MIN_FRAC;
    var new_size_max = new_diam * SIZE_MAX_FRAC;

    var sv = new_pos_data.nodes.map(function(n) { return (new_ch_map[n.id] || {})[current_size_key] || 0; });
    var sv_min = sv.length ? arrMin(sv) : 0;
    var sv_rng = ((sv.length ? arrMax(sv) : 0) - sv_min) || 1;
    var target_sizes = {};
    new_pos_data.nodes.forEach(function(n) {
        var v = (new_ch_map[n.id] || {})[current_size_key] || 0;
        target_sizes[n.id] = new_size_min + ((v - sv_min) / sv_rng) * (new_size_max - new_size_min);
    });

    // Where each node starts and where it goes: the ones that stay from where they
    // are, the new ones from the centroid of the old map, growing from nothing.
    var moves = staying.map(function(node) {
        var np = new_pos_map[node.id];
        return { node: node, x0: node.x, y0: node.y, z0: node.z || 0, s0: node.size, x1: np.x, y1: np.y, z1: np.z || 0, s1: target_sizes[node.id] };
    });
    new_only.forEach(function(id) {
        var m = new_ch_map[id] || {};
        var np = new_pos_map[id];
        var color = m.color ? parse_color(m.color) : new THREE.Color(0.5, 0.5, 0.5);
        var node = Object.assign({}, m, { id: id, x: cx, y: cy, z: cz, size: 0, orig_color: color, dim: false, idx: 0 });
        nodes_index[id] = node;
        adj_out[id] = new Set();
        adj_in[id] = new Set();
        moves.push({ node: node, x0: cx, y0: cy, z0: cz, s0: 0, x1: np.x, y1: np.y, z1: np.z || 0, s1: target_sizes[id] || 0 });
    });
    node_list = moves.map(function(mv) { return mv.node; });
    _sync_node_mesh();
    _set_labels(label_selection.filter(function(n) { return nodes_index[n.id] === n; }));

    // Pre-compute target camera from the new year's bounding box so we can
    // animate the camera smoothly instead of letting OrbitControls hold still
    // while nodes cluster and then snapping with reset_camera() at the end.
    var new_box = new THREE.Box3();
    new_pos_data.nodes.forEach(function(p) {
        new_box.expandByPoint(new THREE.Vector3(p.x, p.y, p.z || 0));
    });
    var new_center = new THREE.Vector3(),
        new_size_v = new THREE.Vector3();
    new_box.getCenter(new_center);
    new_box.getSize(new_size_v);
    var new_max_dim = Math.max(new_size_v.x, new_size_v.y, new_size_v.z) || 1;
    var new_cam_dist = new_max_dim / (2 * Math.tan(camera.fov * Math.PI / 360)) * 1.5;
    var target_cam_pos = new THREE.Vector3(new_center.x, new_center.y, new_center.z + new_cam_dist);
    var target_cam_tgt = new_center.clone();

    var start_cam_pos = camera.position.clone();
    var start_cam_tgt = controls.target.clone();
    controls.enabled = false;

    function _lerp(a, b, t) { return a + (b - a) * t; }

    function _ease(t) { return t < 0.5 ? 2 * t * t : -1 + (4 - 2 * t) * t; }
    var start_ts = null;

    function step(ts) {
        if (!start_ts) start_ts = ts;
        var raw = duration_ms ? Math.min((ts - start_ts) / duration_ms, 1) : 1;
        var e = _ease(raw);

        for (var i = 0; i < moves.length; i++) {
            var mv = moves[i];
            mv.node.x = _lerp(mv.x0, mv.x1, e);
            mv.node.y = _lerp(mv.y0, mv.y1, e);
            mv.node.z = _lerp(mv.z0, mv.z1, e);
            mv.node.size = _lerp(mv.s0, mv.s1, e);
        }
        _write_node_transforms();
        update_label_positions();

        camera.position.lerpVectors(start_cam_pos, target_cam_pos, e);
        controls.target.lerpVectors(start_cam_tgt, target_cam_tgt, e);
        controls.update();

        if (raw < 1) {
            animation_frame_id_3d = requestAnimationFrame(step);
        } else {
            animation_frame_id_3d = null;
            _finalize_year_3d(new_pos_data, new_ch_map, target_sizes, new_size_min, new_size_max,
                target_cam_pos, target_cam_tgt);
        }
    }
    animation_frame_id_3d = requestAnimationFrame(step);
}

function _finalize_year_3d(new_pos_data, new_ch_map, target_sizes, new_size_min, new_size_max,
    target_cam_pos, target_cam_tgt) {
    var SKIP = { x: 1, y: 1, z: 1, size: 1, orig_color: 1, dim: 1, idx: 1 };
    new_pos_data.nodes.forEach(function(np) {
        var node = nodes_index[np.id];
        if (!node) return;
        var sz = target_sizes[np.id] !== undefined ? target_sizes[np.id] : node.size;
        node.x = np.x;
        node.y = np.y;
        node.z = np.z || 0;
        node.size = sz;
        var m = new_ch_map[np.id];
        if (m) Object.keys(m).forEach(function(k) { if (!SKIP[k]) node[k] = m[k]; });
    });

    g_size_min = new_size_min;
    g_size_max = new_size_max;
    g_label_threshold = g_size_min + LABEL_SIZE_FRAC * (g_size_max - g_size_min);

    _write_node_transforms();
    _build_edges(new_pos_data.edges); // disposes the previous period's edges and arrowheads

    active_layout = 'fa2';
    if (el('layout-select')) el('layout-select').value = 'fa2';

    if (active_strategy) apply_strategy_colors(active_strategy);
    else rebuild_edge_colors();
    // The labels are made again: a channel's name can differ from a period to the next.
    labels_frozen = false;
    active_labels.forEach(function(obj) { labels_group.remove(obj); });
    active_labels.clear();
    apply_node_size(current_size_key);
    el('about_graph_stats').innerHTML = node_list.length + ' channels, ' + edge_list.length + ' connections';
    announce((active_year === 'all' || active_year === null ? 'All periods' : (_period_labels[active_year] || active_year)) +
        ': ' + node_list.length + ' channels, ' + edge_list.length + ' connections.');

    // Snap camera to the pre-computed target and restore user controls.
    camera.position.copy(target_cam_pos);
    controls.target.copy(target_cam_tgt);
    controls.update();
    controls.enabled = true;
    request_render();
}

function reload_graph_3d(data_dir) {
    if (animation_frame_id_3d !== null) {
        cancelAnimationFrame(animation_frame_id_3d);
        animation_frame_id_3d = null;
    }
    current_data_dir = data_dir;
    el('infobar').style.display = 'none';
    el('node_details').style.display = 'none';
    selected_node_id = null;

    var c = year_cache[data_dir];
    if (c) {
        _apply_accessory_3d(c.ch, c.comm);
        animate_year_transition_3d(c.pos, c.ch, motion_ms(700));
    } else {
        Promise.all([
            fetchJson(data_dir + 'channel_position_3d.json'),
            fetchJson(data_dir + 'channels.json'),
            fetchJson(data_dir + 'communities.json'),
        ]).then(function(results) {
            _apply_accessory_3d(results[1], results[2]);
            animate_year_transition_3d(results[0], results[1], motion_ms(700));
        }).catch(function(err) {
            controls.enabled = true;
            console.error('reload_graph_3d fetch failed for', data_dir, err);
        });
    }
}

function update_year_buttons_active(year_str) {
    active_year = String(year_str);
    var container = el('year-switcher');
    if (!container) return;
    var all_btn = container.querySelector('.year-btn--all');
    if (all_btn) {
        all_btn.classList.toggle('active', active_year === 'all');
        all_btn.setAttribute('aria-pressed', String(active_year === 'all'));
    }
    var lbl = el('year-drop-label');
    if (lbl) lbl.textContent = (active_year === 'all') ? '—' : (_period_labels[active_year] || active_year);
    var drop_btn = el('year-drop-btn');
    if (drop_btn) drop_btn.setAttribute('aria-label', 'Choose a period' + (active_year === 'all' ? '' : ', now ' + (_period_labels[active_year] || active_year)));
    container.querySelectorAll('.year-drop-item').forEach(function(btn) {
        btn.classList.toggle('active', btn.dataset.year === active_year);
        btn.setAttribute('aria-pressed', String(btn.dataset.year === active_year));
    });
    var idx = year_sequence.indexOf(active_year);
    var prev = el('year-prev');
    var next = el('year-next');
    if (prev) prev.disabled = (idx <= 0);
    if (next) next.disabled = (idx < 0 || idx >= year_sequence.length - 1);
}

function _go_year_3d(year) {
    if (year === active_year) return;
    update_year_buttons_active(year);
    // Lazy timeline (more periods than PRELOAD_LIMIT): warm the neighbouring periods for prev / next.
    var idx = year_sequence.indexOf(String(year));
    [idx - 1, idx + 1].forEach(function(i) {
        if (i > 0 && i < year_sequence.length) preload_year_3d(year_data_dir(year_sequence[i]));
    });
    reload_graph_3d(year_data_dir(year));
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
            '<i class="bi bi-chevron-up year-chevron" aria-hidden="true"></i></button>',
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
            _go_year_3d('all');
            _year_drop_close();
        });
        el('year-prev').addEventListener('click', function() {
            var idx = year_sequence.indexOf(active_year);
            if (idx > 0) {
                _go_year_3d(year_sequence[idx - 1]);
                _year_drop_close();
            }
        });
        el('year-next').addEventListener('click', function() {
            var idx = year_sequence.indexOf(active_year);
            if (idx >= 0 && idx < year_sequence.length - 1) {
                _go_year_3d(year_sequence[idx + 1]);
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
            e.stopPropagation();
            var btn = e.target.closest('.year-drop-item');
            if (!btn) return;
            _go_year_3d(btn.dataset.year);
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

// =============================================================================
// DOMContentLoaded
// =============================================================================

document.addEventListener('DOMContentLoaded', function() {
    if (!window.VERTICAL_LAYOUT) el('menu_container').classList.add('menu--lateral');

    init_three();

    var start_theme = initialMapTheme();
    el('theme-select').value = start_theme;
    apply_theme_3d(start_theme);

    build_layout_selector();

    var loading_el = el('loading_modal');
    var loading_modal_bs = new bootstrap.Modal(loading_el, { backdrop: 'static', keyboard: false });

    var graph_promise = new Promise(function(resolve) {
        loading_el.addEventListener('shown.bs.modal', function() {
            get_data().then(resolve);
        }, { once: true });
    });

    loading_modal_bs.show();
    el('loading_message').innerHTML = 'Loading…<br>Please wait.';

    // Resolved against the page's data directory: alternate-layer pages
    // (window.DATA_DIR, e.g. the coordination map's data_coordination/) carry
    // no timeline.json, so their year switcher stays hidden instead of
    // driving the main graph's years.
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
                return preload_year_3d(dir).then(function() {
                    done++;
                    el('loading_message').textContent = (labels[dir] || 'All periods') + ' (' + done + ' / ' + total + ')';
                });
            }));
        });

    Promise.all([graph_promise, years_promise])
        .then(function() { loading_modal_bs.hide(); });

    el('layout-select').addEventListener('change', function() {
        switch_layout_3d(this.value);
        update_info_bar();
    });

    el('theme-select').addEventListener('change', function() {
        apply_theme_3d(this.value);
        rememberMapTheme(this.value);
        update_info_bar();
    });

    el('colored-edges-toggle').addEventListener('change', function() {
        colored_edges = this.checked;
        rebuild_edge_colors();
        update_info_bar();
    });

    el('edge-weight-toggle').addEventListener('change', function() {
        show_edge_weight = this.checked;
        apply_edge_widths_3d();
        update_info_bar();
    });

    el('edge-arrows-toggle').addEventListener('change', function() {
        show_edge_arrows = this.checked;
        // The arrowheads are built the first time they are asked for, in the colours the edges have now.
        if (show_edge_arrows && !arrow_mesh) {
            _build_arrow_mesh();
            _paint_edges();
        }
        if (arrow_mesh) arrow_mesh.visible = show_edge_arrows;
        request_render();
        update_info_bar();
    });

    el('edge-opacity-slider').addEventListener('input', function() {
        edge_opacity_3d = parseFloat(this.value);
        if (edge_segments) edge_segments.material.opacity = edge_opacity_3d;
        request_render();
    });

    el('community-strategy-select').addEventListener('change', function() {
        active_strategy = this.value;
        if (community_strategy_data) build_legend(community_strategy_data[active_strategy]);
        apply_strategy_colors(active_strategy);
        el('group-select').value = '';
        current_group = '';
        update_info_bar();
    });

    el('size-select').addEventListener('change', function() {
        apply_node_size(this.value);
        update_info_bar();
    });

    el('labels-select').addEventListener('change', function() {
        labels_mode = this.value;
        refresh_labels();
        update_info_bar();
    });

    el('group-select').addEventListener('change', function() {
        apply_group_filter(this.value);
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

    // A channel chosen in a list: a neighbour in the panel, or a search result (the
    // search dialog closes). The keyboard lands on the panel's heading: the button
    // chosen is gone with the list it was in, and a closing dialog would send the
    // focus back to the button that opened it.
    document.addEventListener('click', function(e) {
        var link = e.target.closest('.node-link');
        if (!link) return;
        e.preventDefault();
        var id = link.dataset.nodeId;
        var dialog = link.closest('#search_modal');
        focus_node(id);
        if (!dialog) {
            if (selected_node_id === id) el('node_label').focus();
            return;
        }
        // Said again once the dialog is gone, as on the 2D map: what is announced under an open dialog
        // may not be read.
        dialog.addEventListener('hidden.bs.modal', function() {
            setTimeout(function() {
                if (selected_node_id !== id) return;
                announce(selection_announcement);
                el('node_label').focus();
            }, 0);
        }, { once: true });
        bootstrap.Modal.getOrCreateInstance(dialog).hide();
    });

    document.querySelectorAll('.infobar-toggle').forEach(function(btn) {
        btn.addEventListener('click', function() {
            var infobar = el('infobar');
            var had_focus = infobar.contains(document.activeElement);
            infobar.style.display = infobar.style.display === 'none' ? 'block' : 'none';
            if (selected_node_id) reset_colors();
            if (had_focus) renderer.domElement.focus(); // not lost with the panel that held it
        });
    });

    el('zoom_in').addEventListener('click', function() { zoom_by(ZOOM_STEP); });
    el('zoom_out').addEventListener('click', function() { zoom_by(1 / ZOOM_STEP); });
    el('zoom_reset').addEventListener('click', function() { reset_camera(); });
});
