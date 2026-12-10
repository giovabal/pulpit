// What a running task costs the machine, drawn under its log: graphs over the run's time. Processor and
// memory, each with the task's own line and the whole machine's; where the readings carry it, the disk (what
// the task itself reads from and writes to storage) and, for the tasks that talk to Telegram, the network
// (what the machine receives and sends). The room left on the disks the task writes to is told in words, and
// on the handle when a disk is nearly full. The readings come from the task's wrapper (runner/resources.py)
// through /operations/resources/<task>/; this file only draws them.
//
//   var monitor = PulpitResources.mount(container, url);
//   monitor.follow();    a run is going on: read now, then every POLL_MS until it ends
//   monitor.refresh();   read once (the last run's graphs, on a page opened after it ended)
//   monitor.clear();     a new run starts: forget what is drawn
//
// The container stays hidden until there is a reading (no run yet, or no psutil on the server). Then all it
// shows is a small handle under the log, with the task's last figures: the graphs are folded away until the
// handle is pressed, and pressing it again folds them back. They are drawn only while open.
// Measures on different scales make separate graphs, never one graph with two axes. No library: inline SVG, the
// colours from the theme's tokens, so both themes and a theme switch need nothing here.
(function() {
    "use strict";

    var POLL_MS = 3000;
    var SVG = "http://www.w3.org/2000/svg";
    var HEIGHT = 132;
    var MARGIN = { left: 46, right: 12, top: 8, bottom: 20 };
    // The shortest stretch of time a graph shows: a run's first seconds do not fill its whole width.
    var MIN_SPAN = 60;
    var TIME_STEPS = [10, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800, 604800];

    function el(tag, className, text) {
        var node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined && text !== null) node.textContent = text;
        return node;
    }

    function svg(tag, attributes) {
        var node = document.createElementNS(SVG, tag);
        Object.keys(attributes || {}).forEach(function(key) { node.setAttribute(key, attributes[key]); });
        return node;
    }

    // ── figures in words ────────────────────────────────────────────────────────────────────────────────

    function fmtElapsed(seconds) {
        seconds = Math.round(seconds);
        if (seconds < 60) return seconds + " s";
        if (seconds < 3600) {
            return Math.floor(seconds / 60) + " min" + (seconds % 60 ? " " + (seconds % 60) + " s" : "");
        }
        if (seconds < 86400) {
            var minutes = Math.floor((seconds % 3600) / 60);
            return Math.floor(seconds / 3600) + " h" + (minutes ? " " + minutes + " min" : "");
        }
        var hours = Math.floor((seconds % 86400) / 3600);
        return Math.floor(seconds / 86400) + " d" + (hours ? " " + hours + " h" : "");
    }

    // One decimal, two under a tenth of a core, as the server's closing line writes them: a task that mostly
    // waits would otherwise read "0.0" whatever it took.
    function fmtCores(value) {
        return value < 0.095 ? value.toFixed(2) : value.toFixed(1);
    }

    // 1 GB = 1024 MB, as the server's closing line counts; a disk's room may be in TB.
    function fmtBytes(value) {
        var megabytes = value / 1048576;
        if (megabytes < 1000) return Math.round(megabytes) + " MB";
        var gigabytes = megabytes / 1024;
        return gigabytes < 1000 ? gigabytes.toFixed(1) + " GB" : (gigabytes / 1024).toFixed(2) + " TB";
    }

    // A value of the memory scale: round figures lose their decimal, and nothing is "0".
    function fmtBytesTick(value) {
        if (!value) return "0";
        var megabytes = value / 1048576;
        if (megabytes < 1000) return Math.round(megabytes) + " MB";
        var gigabytes = megabytes / 1024;
        return (Math.abs(gigabytes - Math.round(gigabytes)) < 0.05 ? Math.round(gigabytes) : gigabytes.toFixed(1)) + " GB";
    }

    // An amount of traffic or of disk activity: small ones in KB, where a run's memory never goes.
    function fmtAmount(value) {
        // By what is written: an amount a hair under 1 MB is "1 MB", not "1024 KB".
        return Math.round(value / 1024) < 1024 ? Math.round(value / 1024) + " KB" : fmtBytes(value);
    }

    // Bytes a second.
    function fmtRate(value) {
        var kilobytes = value / 1024;
        return kilobytes < 1000 ? Math.round(kilobytes) + " KB/s" : (kilobytes / 1024).toFixed(1) + " MB/s";
    }

    function fmtRateTick(value) {
        if (!value) return "0";
        var kilobytes = value / 1024;
        if (kilobytes < 1000) return Math.round(kilobytes) + " KB/s";
        var megabytes = kilobytes / 1024;
        return (Math.abs(megabytes - Math.round(megabytes)) < 0.05 ? Math.round(megabytes) : megabytes.toFixed(1)) + " MB/s";
    }

    // The cores the task took on average: its processor time over the run's length, as the log's closing
    // line counts it.
    function taskCores(data) {
        return data.elapsed > 0 ? (data.cpu_seconds || 0) / data.elapsed : 0;
    }

    // The mean of one column of the readings, each weighing the time it covers.
    function meanReading(samples, column) {
        var sum = 0;
        var before = 0;
        samples.forEach(function(sample) {
            sum += (sample[column] || 0) * (sample[0] - before);
            before = sample[0];
        });
        return before > 0 ? sum / before : 0;
    }

    // The task's processor use over the run in words. The highest reading alone misleads: every command
    // starts with a burst over several cores, so a task that then waits would read as a heavy one.
    function coresOverRun(data) {
        return "on average " + fmtCores(taskCores(data)) + " cores, at most " + fmtCores(data.peak.cpu);
    }

    // "the media", "the media and the database", "the media, the exports and the database".
    function listed(names) {
        return names.length < 2 ? names.join("") : names.slice(0, -1).join(", ") + " and " + names[names.length - 1];
    }

    // The room left on the disks the task writes to, as the log's closing line words it: each disk's free
    // room, what it gained or lost since the run began (whoever wrote or deleted it), and what the disk
    // holds when the task writes to several.
    function spaceWords(data) {
        var volumes = data.space || [];
        return volumes.map(function(volume) {
            var text = fmtBytes(volume.free) + " free " + (volumes.length > 1 ? "for " + listed(volume.names) : "on the disk");
            var change = volume.free - volume.before;
            if (Math.abs(change) >= 1048576) {
                text += " (" + fmtAmount(Math.abs(change)) + (change < 0 ? " less" : " more") + " than before the run)";
            }
            return text;
        });
    }

    // The disks that are nearly full, in words for the handle: what must be seen without unfolding anything.
    function fullDisks(data) {
        var volumes = data.space || [];
        return volumes.filter(function(volume) { return volume.low; }).map(function(volume) {
            return "the disk" + (volumes.length > 1 ? " of " + listed(volume.names) : "") + " is nearly full: " + fmtBytes(volume.free) + " free";
        });
    }

    // The smallest of 1, 2, 5 × a power of ten that is not below the value.
    function niceCeiling(value) {
        var power = Math.pow(10, Math.floor(Math.log10(value)));
        var lead = value / power;
        return (lead <= 1 ? 1 : lead <= 2 ? 2 : lead <= 5 ? 5 : 10) * power;
    }

    // ── the graphs ──────────────────────────────────────────────────────────────────────────────────────

    // A sample is [seconds, task cores, task bytes, machine cores, machine bytes], then, where they are read,
    // [bytes a second received, sent] for the machine's network and after them [bytes a second read, written]
    // for the task's disk (a column means the same in every file: the network's two are zeros where only the
    // disk is read). Each graph draws two of those columns as its two lines: `column` is where a line's
    // figure is, `peak` its highest in data.peak, `tone` its colour (a line keeps its colour: the task's and
    // the machine's on the first two graphs, a pair of their own for the disk's two and for the network's
    // two). The first line of a graph is the one with a wash under it. `unit` is what the scale is
    // rounded in, `capacity` where it stops, `wanted` whether the readings have the graph at all. A line with
    // an `average` is summed up, once the run is over, by its average before its highest reading.
    var CHARTS = [{
        key: "cpu",
        title: "Processor",
        series: [
            { name: "This task", tone: "task", column: 1, peak: "cpu", average: taskCores }, {
                name: "Whole machine",
                tone: "machine",
                column: 3,
                peak: "machine_cpu",
                average: function(data) { return meanReading(data.samples, 3); },
            },
        ],
        capacity: function(data) { return data.cores; },
        floor: 1,
        value: fmtCores,
        tick: function(value) { return value >= 10 || value === Math.round(value) ? String(Math.round(value)) : value.toFixed(1); },
        now: function(value, data, index) { return fmtCores(value) + (index ? " of " + data.cores : "") + " cores"; },
    }, {
        key: "memory",
        title: "Memory",
        series: [
            { name: "This task", tone: "task", column: 2, peak: "memory" },
            { name: "Whole machine", tone: "machine", column: 4, peak: "machine_memory" },
        ],
        capacity: function(data) { return data.memory_total; },
        floor: 256 * 1048576,
        unit: function(highest) { return highest >= 1000 * 1048576 ? 1073741824 : 1048576; },
        value: fmtBytes,
        tick: fmtBytesTick,
        now: function(value, data, index) { return fmtBytes(value) + (index ? " of " + fmtBytes(data.memory_total) : ""); },
    }, {
        key: "disk",
        // The system counts this per process: both lines are the task's own, all its processes together.
        title: "Disk, this task",
        wanted: function(data) { return !!data.disk; },
        series: [
            { name: "Read", tone: "read", column: 7, peak: "read" },
            { name: "Written", tone: "written", column: 8, peak: "written" },
        ],
        capacity: function() { return Infinity; },
        // A database's small, steady writing should read as little.
        floor: 100 * 1024,
        unit: function(highest) { return highest >= 1000 * 1024 ? 1048576 : 1024; },
        value: fmtRate,
        tick: fmtRateTick,
        now: function(value) { return fmtRate(value); },
    }, {
        key: "network",
        // The system counts traffic per interface, not per process: both lines are the whole machine's.
        title: "Network, whole machine",
        wanted: function(data) { return !!data.network; },
        series: [
            { name: "Received", tone: "received", column: 5, peak: "received" },
            { name: "Sent", tone: "sent", column: 6, peak: "sent" },
        ],
        capacity: function() { return Infinity; },
        // Below this the line is the machine's idle chatter, and should look like nothing.
        floor: 10 * 1024,
        unit: function(highest) { return highest >= 1000 * 1024 ? 1048576 : 1024; },
        value: fmtRate,
        tick: fmtRateTick,
        now: function(value) { return fmtRate(value); },
    }];

    // The top of a graph's scale: the machine's whole capacity once use comes near it, else a round figure
    // above the highest reading, so that one busy core on a machine of many still draws a readable line.
    function scaleTop(spec, data) {
        var highest = spec.floor;
        data.samples.forEach(function(sample) {
            spec.series.forEach(function(series) { highest = Math.max(highest, sample[series.column] || 0); });
        });
        // Round in the unit the axis is read in.
        var unit = spec.unit ? spec.unit(highest) : 1;
        highest = niceCeiling(highest * 1.1 / unit) * unit;
        var capacity = spec.capacity(data);
        return highest >= capacity * 0.7 ? capacity : highest;
    }

    function timeTicks(span) {
        var step = TIME_STEPS[TIME_STEPS.length - 1];
        for (var i = 0; i < TIME_STEPS.length; i++) {
            if (span / TIME_STEPS[i] <= 5) {
                step = TIME_STEPS[i];
                break;
            }
        }
        var ticks = [];
        for (var at = step; at <= span; at += step) ticks.push(at);
        return ticks;
    }

    function Chart(spec, monitor) {
        this.spec = spec;
        this.monitor = monitor;
        this.figure = el("figure", "res-chart");
        var caption = el("figcaption", "res-chart-head");
        caption.appendChild(el("span", "res-chart-title", spec.title));
        this.legend = el("span", "res-legend");
        caption.appendChild(this.legend);
        this.figure.appendChild(caption);
        this.plot = el("div", "res-plot");
        this.plot.tabIndex = 0;
        this.svg = svg("svg", { "class": "res-svg", role: "img", height: HEIGHT });
        this.plot.appendChild(this.svg);
        this.tip = el("div", "res-tip");
        this.tip.hidden = true;
        this.plot.appendChild(this.tip);
        this.figure.appendChild(this.plot);

        var chart = this;
        this.plot.addEventListener("pointermove", function(event) { monitor.hoverAt(chart, event); });
        this.plot.addEventListener("pointerleave", function() { monitor.setHover(null); });
        this.plot.addEventListener("blur", function() { monitor.setHover(null); });
        this.plot.addEventListener("keydown", function(event) { monitor.key(event); });
    }

    Chart.prototype.legendItem = function(className, name, value) {
        var item = el("span", "res-legend-item");
        item.appendChild(el("span", "res-key " + className));
        item.appendChild(el("span", "res-legend-name", name));
        item.appendChild(el("strong", "res-legend-value", value));
        return item;
    };

    Chart.prototype.draw = function(data, hover) {
        var spec = this.spec;
        var samples = data.samples;
        var width = Math.max(260, Math.floor(this.plot.clientWidth));
        var left = MARGIN.left;
        var right = width - MARGIN.right;
        var top = MARGIN.top;
        var bottom = HEIGHT - MARGIN.bottom;
        var span = Math.max(MIN_SPAN, samples.length ? samples[samples.length - 1][0] : 0);
        var peak = scaleTop(spec, data);
        var x = function(seconds) { return left + (right - left) * seconds / span; };
        var y = function(value) { return bottom - (bottom - top) * Math.min(value, peak) / peak; };
        this.x = x;
        this.span = span;
        this.bounds = { left: left, right: right };

        // Beside each line's key: its last reading while the task runs; once the run is over its highest,
        // after its average where the line has one.
        var last = samples[samples.length - 1];
        var chart = this;
        var words = [];
        this.legend.replaceChildren();
        spec.series.forEach(function(series, index) {
            var value;
            if (!data.ended) {
                value = spec.now(last[series.column] || 0, data, index);
            } else if (series.average) {
                value = "on average " + spec.now(series.average(data), data, index) + ", at most " + spec.value(data.peak[series.peak]);
            } else {
                value = "at most " + spec.now(data.peak[series.peak], data, index);
            }
            chart.legend.appendChild(chart.legendItem("res-key--" + series.tone, series.name, value));
            words.push(series.name + (data.ended ? " " : " now ") + value);
        });

        var root = this.svg;
        root.setAttribute("viewBox", "0 0 " + width + " " + HEIGHT);
        root.setAttribute("width", width);
        root.setAttribute("aria-label", spec.title + " over the run, " + fmtElapsed(span) + " shown. " + words.join(". ") + ".");
        root.replaceChildren();

        // The scale: three hairlines and their values, the baseline among them.
        [0, peak / 2, peak].forEach(function(value) {
            var at = Math.round(y(value)) + 0.5;
            root.appendChild(svg("line", { "class": "res-grid", x1: left, x2: right, y1: at, y2: at }));
            var label = svg("text", { "class": "res-tick", x: left - 6, y: at + 3.5, "text-anchor": "end" });
            label.textContent = spec.tick(value);
            root.appendChild(label);
        });
        var origin = svg("text", { "class": "res-tick", x: left, y: HEIGHT - 5, "text-anchor": "start" });
        origin.textContent = "start";
        root.appendChild(origin);
        timeTicks(span).forEach(function(seconds) {
            var at = x(seconds);
            if (at < left + 44) return; // would run into "start"
            // A value at the right edge is written inwards; one just short of the edge would run past it.
            var atEdge = at > right - 1;
            if (!atEdge && at > right - 44) return;
            root.appendChild(svg("line", { "class": "res-grid", x1: at, x2: at, y1: bottom, y2: bottom + 4 }));
            var label = svg("text", { "class": "res-tick", x: at, y: HEIGHT - 5, "text-anchor": atEdge ? "end" : "middle" });
            label.textContent = fmtElapsed(seconds);
            root.appendChild(label);
        });

        var path = function(column) {
            return samples.map(function(sample, index) {
                return (index ? "L" : "M") + x(sample[0]).toFixed(1) + " " + y(sample[column] || 0).toFixed(1);
            }).join("");
        };
        var first = spec.series[0];
        var firstLine = path(first.column);
        // A wash under the first line: what the task takes, as a surface. The other stays a line, and is
        // drawn before it, so that the first is on top where they meet.
        root.appendChild(svg("path", {
            "class": "res-area res-area--" + first.tone,
            d: firstLine + "L" + x(last[0]).toFixed(1) + " " + bottom + "L" + x(samples[0][0]).toFixed(1) + " " + bottom + "Z",
        }));
        spec.series.slice(1).reverse().forEach(function(series) {
            root.appendChild(svg("path", { "class": "res-line res-line--" + series.tone, d: path(series.column) }));
        });
        root.appendChild(svg("path", { "class": "res-line res-line--" + first.tone, d: firstLine }));

        this.drawHover(data, hover);
    };

    // The reading under the pointer (or the keyboard's): a hairline, a dot on each line, and both values.
    Chart.prototype.drawHover = function(data, hover) {
        var old = this.svg.querySelector(".res-hover");
        if (old) old.remove();
        if (this.figure.hidden || hover === null || hover === undefined || !data.samples[hover]) {
            this.tip.hidden = true;
            return;
        }
        var spec = this.spec;
        var sample = data.samples[hover];
        var peak = scaleTop(spec, data);
        var top = MARGIN.top;
        var bottom = HEIGHT - MARGIN.bottom;
        var y = function(value) { return bottom - (bottom - top) * Math.min(value, peak) / peak; };
        var at = this.x(sample[0]);
        var group = svg("g", { "class": "res-hover" });
        group.appendChild(svg("line", { "class": "res-crosshair", x1: at, x2: at, y1: top, y2: bottom }));
        spec.series.slice().reverse().forEach(function(series) {
            group.appendChild(svg("circle", { "class": "res-dot res-dot--" + series.tone, cx: at, cy: y(sample[series.column] || 0), r: 4 }));
        });
        this.svg.appendChild(group);

        var tip = this.tip;
        tip.replaceChildren(el("div", "res-tip-when", "after " + fmtElapsed(sample[0])));
        spec.series.forEach(function(series) {
            var line = el("div", "res-tip-row");
            line.appendChild(el("span", "res-key res-key--" + series.tone));
            line.appendChild(el("strong", null, spec.value(sample[series.column] || 0)));
            line.appendChild(el("span", "res-tip-name", series.name));
            tip.appendChild(line);
        });
        tip.hidden = false;
        // Beside the hairline, on the side with room.
        var width = tip.offsetWidth;
        var leftEdge = at + 10 + width > this.bounds.right ? at - 10 - width : at + 10;
        tip.style.left = Math.max(0, leftEdge) + "px";
    };

    // ── the monitor: the graphs, the readings as a table, the polling ───────────────────────────────────

    function Monitor(container, url) {
        this.container = container;
        this.url = url;
        this.data = null;
        this.hover = null;
        this.timer = null;
        this.following = false;

        this.open = false;

        container.hidden = true;
        container.classList.add("res-monitor");
        var monitor = this;

        // The handle: all there is to see until it is pressed.
        this.body = el("div", "res-body");
        this.body.id = (container.id || "resources") + "-graphs";
        this.body.hidden = true;
        this.handle = el("button", "res-handle");
        this.handle.type = "button";
        this.handle.setAttribute("aria-expanded", "false");
        this.handle.setAttribute("aria-controls", this.body.id);
        this.handle.title = "Show the graphs of what this run takes of the machine";
        this.handle.appendChild(el("span", "res-handle-grip"));
        this.handle.appendChild(el("span", "res-handle-label", "Resources"));
        this.brief = el("span", "res-handle-now");
        this.handle.appendChild(this.brief);
        // Said on the handle itself, folded or not: a disk the task writes to is nearly full.
        this.alert = el("span", "res-handle-alert");
        this.alert.hidden = true;
        this.handle.appendChild(this.alert);
        this.handle.addEventListener("click", function() { monitor.toggle(); });
        container.appendChild(this.handle);
        container.appendChild(this.body);

        this.summary = el("div", "res-summary");
        this.body.appendChild(this.summary);

        this.charts = CHARTS.map(function(spec) { return new Chart(spec, monitor); });
        var charts = el("div", "res-charts");
        this.charts.forEach(function(chart) { charts.appendChild(chart.figure); });
        this.body.appendChild(charts);
        this.grid = charts;

        // The same readings as a table: for a screen reader, and for copying figures out.
        this.details = el("details", "res-table");
        this.details.appendChild(el("summary", null, "The readings as a table"));
        this.tableWrap = el("div", "res-table-wrap");
        this.details.appendChild(this.tableWrap);
        this.details.addEventListener("toggle", function() { monitor.drawTable(); });
        this.body.appendChild(this.details);

        if (window.ResizeObserver) {
            new ResizeObserver(function() { monitor.draw(); }).observe(charts);
        }
        document.addEventListener("visibilitychange", function() {
            if (!document.hidden && monitor.following) monitor.read();
        });
    }

    Monitor.prototype.draw = function() {
        var data = this.data;
        if (!data || !data.samples.length) {
            this.container.hidden = true;
            return;
        }
        this.container.hidden = false;
        // On the handle: what the task takes now, or took over the run once it is over; with the network,
        // what the machine is receiving, or received in all.
        var brief = data.ended ?
            coresOverRun(data) + " · at most " + fmtBytes(data.peak.memory) :
            data.now ? fmtCores(data.now.cpu) + " cores · " + fmtBytes(data.now.memory) : "";
        if (data.network) {
            brief += " · " + (data.ended ? fmtAmount(data.network.received) : fmtRate(data.now ? data.now.received : 0)) + " received";
        }
        this.brief.textContent = brief;
        var full = fullDisks(data);
        this.alert.hidden = !full.length;
        this.alert.textContent = full.join("; ");
        if (!this.open) return; // folded away: nothing to draw until the handle is pressed
        var hover = this.hover;
        // Which graphs these readings have, before any is drawn: a graph measures the room it is given.
        var shown = 0;
        this.charts.forEach(function(chart) {
            chart.figure.hidden = !!chart.spec.wanted && !chart.spec.wanted(data);
            if (!chart.figure.hidden) shown += 1;
        });
        // How many there are decides how they are laid out (resources.css).
        this.grid.dataset.graphs = shown;
        this.charts.forEach(function(chart) {
            if (!chart.figure.hidden) chart.draw(data, hover);
        });
        var parts = [];
        if (data.ended) {
            parts.push("a run of " + fmtElapsed(data.elapsed));
            parts.push("processor time " + fmtElapsed(data.cpu_seconds || 0));
        } else if (data.now) {
            parts.push(data.now.processes + (data.now.processes === 1 ? " process" : " processes"));
        }
        parts.push(coresOverRun(data));
        parts.push("at most " + fmtBytes(data.peak.memory));
        if (data.disk) {
            parts.push("the task read " + fmtAmount(data.disk.read) + " and wrote " + fmtAmount(data.disk.written));
        }
        if (data.network) {
            parts.push("the machine received " + fmtAmount(data.network.received) + " and sent " + fmtAmount(data.network.sent));
        }
        parts = parts.concat(spaceWords(data));
        if (data.every > 2) parts.push("one point every " + fmtElapsed(data.every));
        this.summary.textContent = parts.join(" · ");
        this.drawTable();
    };

    // The handle is pressed: unfold the graphs, or fold them back.
    Monitor.prototype.toggle = function() {
        this.open = !this.open;
        this.body.hidden = !this.open;
        this.container.classList.toggle("res-monitor--open", this.open);
        this.handle.setAttribute("aria-expanded", this.open ? "true" : "false");
        this.handle.title = (this.open ? "Hide" : "Show") + " the graphs of what this run takes of the machine";
        if (this.open) this.draw();
        else this.setHover(null);
    };

    Monitor.prototype.drawTable = function() {
        if (!this.details.open || !this.data) return;
        var table = el("table", "res-readings");
        var head = el("tr");
        var network = !!this.data.network;
        var disk = !!this.data.disk;
        var names = ["After", "This task: cores", "This task: memory", "Whole machine: cores", "Whole machine: memory"];
        if (disk) names.push("This task: read", "This task: written");
        if (network) names.push("Whole machine: received", "Whole machine: sent");
        names.forEach(function(name) {
            var cell = el("th", null, name);
            cell.scope = "col";
            head.appendChild(cell);
        });
        table.appendChild(el("thead")).appendChild(head);
        var body = table.appendChild(el("tbody"));
        this.data.samples.forEach(function(sample) {
            var row = el("tr");
            var cells = [fmtElapsed(sample[0]), fmtCores(sample[1]), fmtBytes(sample[2]), fmtCores(sample[3]), fmtBytes(sample[4])];
            if (disk) cells.push(fmtRate(sample[7] || 0), fmtRate(sample[8] || 0));
            if (network) cells.push(fmtRate(sample[5] || 0), fmtRate(sample[6] || 0));
            cells.forEach(function(text) {
                row.appendChild(el("td", null, text));
            });
            body.appendChild(row);
        });
        this.tableWrap.replaceChildren(table);
    };

    Monitor.prototype.setHover = function(index) {
        if (index === this.hover) return;
        this.hover = index;
        var data = this.data;
        if (data) this.charts.forEach(function(chart) { chart.drawHover(data, index); });
    };

    // The reading nearest the pointer: the pointer aims at a moment, never at a line.
    Monitor.prototype.hoverAt = function(chart, event) {
        if (!this.data || !chart.bounds) return;
        var box = chart.svg.getBoundingClientRect();
        var seconds = (event.clientX - box.left - chart.bounds.left) / (chart.bounds.right - chart.bounds.left) * chart.span;
        var samples = this.data.samples;
        var low = 0;
        var high = samples.length - 1;
        while (low < high) {
            var middle = (low + high) >> 1;
            if (samples[middle][0] < seconds) low = middle + 1;
            else high = middle;
        }
        if (low > 0 && seconds - samples[low - 1][0] < samples[low][0] - seconds) low -= 1;
        this.setHover(low);
    };

    Monitor.prototype.key = function(event) {
        if (!this.data) return;
        var last = this.data.samples.length - 1;
        var at = this.hover === null ? last : this.hover;
        if (event.key === "ArrowLeft") at = Math.max(0, at - 1);
        else if (event.key === "ArrowRight") at = Math.min(last, at + 1);
        else if (event.key === "Home") at = 0;
        else if (event.key === "End") at = last;
        else if (event.key === "Escape") at = null;
        else return;
        event.preventDefault();
        this.setHover(at);
    };

    Monitor.prototype.read = function() {
        var monitor = this;
        return fetch(this.url, { headers: { Accept: "application/json" } })
            .then(function(response) { return response.ok ? response.json() : null; })
            .then(function(answer) {
                if (!answer) return null;
                if (answer.resources) {
                    // A hover past the end of a shorter series (the points were merged) is dropped.
                    if (monitor.hover !== null && monitor.hover >= answer.resources.samples.length) monitor.hover = null;
                    monitor.data = answer.resources;
                    monitor.draw();
                }
                return answer;
            })
            .catch(function() { return null; });
    };

    Monitor.prototype.follow = function() {
        if (this.following) return;
        this.following = true;
        var monitor = this;
        var tick = function() {
            if (!monitor.following) return;
            // A hidden tab reads nothing; it catches up when it is shown again.
            var reading = document.hidden ? Promise.resolve({ status: "running" }) : monitor.read();
            reading.then(function(answer) {
                if (!monitor.following) return;
                if (answer && answer.status !== "running") {
                    monitor.following = false;
                    return;
                }
                monitor.timer = setTimeout(tick, POLL_MS);
            });
        };
        tick();
    };

    Monitor.prototype.stop = function() {
        this.following = false;
        if (this.timer) clearTimeout(this.timer);
        this.timer = null;
    };

    Monitor.prototype.refresh = function() {
        return this.read();
    };

    Monitor.prototype.clear = function() {
        this.stop();
        this.data = null;
        this.hover = null;
        this.alert.hidden = true;
        this.container.hidden = true;
    };

    window.PulpitResources = {
        mount: function(container, url) { return new Monitor(container, url); },
    };
})();
