/* Manage → Calibration: the parameters that can be calibrated, the command's run and log, the results kept,
   and the calibrations saved (a named set of values, chosen in Operations → Structural Analysis).
   The server sends every table ready to draw (network.calibration.tables); this file lays them out. */
(function() {
    "use strict";
    var API = "/manage/api/calibration/";
    var POLL_MS = 2000;
    // The network the Structural Analysis form was set to when "Calibrate these settings" was pressed there:
    // kept by the browser, offered here as a choice of its own.
    var FORM_KEY = "pulpit.calibration.form";
    var FORM_CHOICE = "__form__";

    var $parameters = document.getElementById("bo-calib-parameters");
    var $parametersOf = document.getElementById("bo-calib-parameters-of");
    var $hereHeading = document.getElementById("bo-calib-here-heading");
    var $checks = document.getElementById("bo-calib-checks");
    var $effort = document.getElementById("bo-calib-effort");
    var $effortHint = document.getElementById("bo-calib-effort-hint");
    var $export = document.getElementById("bo-calib-export");
    var $exportHint = document.getElementById("bo-calib-export-hint");
    var $step = document.getElementById("bo-calib-step");
    var $stepHint = document.getElementById("bo-calib-step-hint");
    var $window = document.getElementById("bo-calib-window");
    var $values = document.getElementById("bo-calib-values");
    var $valuesHint = document.getElementById("bo-calib-values-hint");
    var $jobs = document.getElementById("bo-calib-jobs");
    var $jobsHint = document.getElementById("bo-calib-jobs-hint");
    var $classes = document.getElementById("bo-calib-classes");
    var $louvain = document.getElementById("bo-calib-louvain");
    var $blockModels = document.getElementById("bo-calib-block-models");
    var $run = document.getElementById("bo-calib-run");
    var $stop = document.getElementById("bo-calib-stop");
    var $state = document.getElementById("bo-calib-state");
    var $logWrap = document.getElementById("bo-calib-log-wrap");
    var $log = document.getElementById("bo-calib-log");
    // The graphs under the log: what the run takes of the machine (runner/static/runner/js/resources.js).
    var $resources = document.getElementById("bo-calib-resources");
    var resources = $resources && window.PulpitResources ? PulpitResources.mount($resources, $resources.dataset.url) : null;
    var $resultTitle = document.getElementById("bo-calib-result-title");
    var $resultOf = document.getElementById("bo-calib-result-of");
    var $result = document.getElementById("bo-calib-result");
    var $overview = document.getElementById("bo-calib-overview");
    var $networkWrap = document.getElementById("bo-calib-network-wrap");
    var $network = document.getElementById("bo-calib-network");
    var $networkHint = document.getElementById("bo-calib-network-hint");
    var $runs = document.getElementById("bo-calib-runs");
    var $saved = document.getElementById("bo-calib-saved");
    var $saveForm = document.getElementById("bo-calib-save");
    var $saveTitle = document.getElementById("bo-calib-save-title");
    var $saveName = document.getElementById("bo-calib-name");
    var $saveDescription = document.getElementById("bo-calib-description");
    var $saveStep = document.getElementById("bo-calib-save-step");
    var $saveStepHint = document.getElementById("bo-calib-save-step-hint");
    var $saveWindow = document.getElementById("bo-calib-save-window");
    var $saveValues = document.getElementById("bo-calib-save-values");
    var $saveButton = document.getElementById("bo-calib-save-button");
    var $saveTake = document.getElementById("bo-calib-save-take");
    var $saveCancel = document.getElementById("bo-calib-save-cancel");
    var $saveState = document.getElementById("bo-calib-save-state");
    var $shownHeading = document.getElementById("bo-calib-shown-heading");

    var info = null; // the last answer of the info endpoint
    var shown = null; // the calibration whose result is on the page
    var offset = 0; // bytes of the log already read
    var since = null; // the run the offset belongs to
    var timer = null;
    var wasRunning = false;
    var editing = null; // the saved calibration in the form, when one is being changed
    var valuesFrom = null; // the run the form's values were taken from

    // The verdicts that are bad news, good news, or neither.
    var VERDICT_CLASS = {
        holds: "ok",
        calibrated: "ok",
        raise: "off",
        liberal: "off",
        limit: "note",
        cautious: "note",
        unclear: "none",
        skipped: "none"
    };

    function formSettings() {
        try {
            var kept = JSON.parse(window.localStorage.getItem(FORM_KEY) || "null");
            return kept && kept.network && typeof kept.network === "object" ? kept : null;
        } catch (_) {
            return null;
        }
    }

    // A network's options in words: the ones in use. The parameters of the near-copies and of the image copies
    // say nothing while their edges are off, and a zero elsewhere is an option left off.
    function optionsInWords(options) {
        return Object.keys(options).filter(function(key) {
            var value = options[key];
            if (value === false || value === "" || value === null || value === undefined) return false;
            if (/^near_copy_(?!edges)/.test(key)) return !!options.near_copy_edges;
            if (key === "image_copy_distance") return !!options.image_copy_edges;
            return value !== 0;
        }).map(function(key) {
            return key.replace(/_/g, " ") + (options[key] === true ? "" : " " + options[key]);
        });
    }

    function el(tag, className, text) {
        var node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined && text !== null) node.textContent = text;
        return node;
    }

    function badge(verdict) {
        var label = (info && info.verdicts[verdict]) || verdict;
        return el("span", "bo-calib-verdict bo-calib-verdict--" + (VERDICT_CLASS[verdict] || "none"), label);
    }

    function fmtWhen(iso) {
        if (!iso) return "–";
        var d = new Date(iso);
        return d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) +
            ", " + d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
    }

    function fmtDuration(seconds) {
        if (seconds === null || seconds === undefined) return "";
        if (seconds < 90) return Math.round(seconds) + " s";
        if (seconds < 5400) return Math.round(seconds / 60) + " min";
        return (seconds / 3600).toFixed(1) + " h";
    }

    function checkTitle(key) {
        var found = (info.checks || []).filter(function(check) { return check.key === key; })[0];
        return found ? found.title : key;
    }

    // ── A timeline's networks ───────────────────────────────────────────────

    // The networks a timeline stands for, in words. An analysis with a timeline computes on the whole range and
    // on every period, so a calibration with it checks them all and its one set of values is read on all of
    // them: a timeline adds its periods to the whole range, it never stands in for it.
    function networksOf(step, months) {
        if (!step || step === "none") return "the whole range only";
        return "the whole range and every " + (Number(months) > 0 ? months + "-month window (one per " + step + ")" : step);
    }

    // The window of a form's timeline, in months: none without a step.
    function monthsOf($stepChoice, $months) {
        return $stepChoice.value !== "none" && Number($months.value) > 0 ? Number($months.value) : null;
    }

    function capitalised(text) {
        return text ? text.charAt(0).toUpperCase() + text.slice(1) : "";
    }

    // Under the Timeline of a run: which networks it will check.
    function showStep() {
        $stepHint.textContent = $step.value === "none" ?
            "Checks the whole range only, the one network an analysis without a timeline computes on. " +
            "An analysis with a timeline also computes on every period: choose its timeline to check those too." :
            "As in Structural Analysis. This one run checks " + networksOf($step.value, monthsOf($step, $window)) +
            ", each as a network of its own: a value is too low when it is too low on any of them.";
    }

    // Under the Timeline a calibration is saved for: where its values are read.
    function showSaveStep() {
        $saveStepHint.textContent = $saveStep.value === "none" ?
            "For an analysis without a timeline, which computes on the whole range only. An analysis with a " +
            "timeline asks before using it: its periods are networks these values were not checked on." :
            "For an analysis with this timeline: it reads these same values on " +
            networksOf($saveStep.value, monthsOf($saveStep, $saveWindow)) + ", the networks they were checked on. " +
            "An analysis with another timeline asks before using it.";
    }

    // ── Parameters ──────────────────────────────────────────────────────────

    function renderParameters(run) {
        var found = {};
        ((run && run.parameters) || []).forEach(function(row) { found[row.key] = row; });
        $parameters.replaceChildren();
        info.parameters.forEach(function(parameter) {
            var tr = document.createElement("tr");
            var name = el("td", "bo-calib-parameter-name");
            name.appendChild(el("span", "bo-calib-parameter-title", parameter.name));
            parameter.source.split(": ").forEach(function(part) {
                name.appendChild(el("code", "bo-calib-source", part));
            });
            tr.appendChild(name);
            tr.appendChild(el("td", "bo-calib-value", String(parameter.value)));
            var what = el("td", "bo-calib-what");
            what.appendChild(el("p", null, parameter.function));
            what.appendChild(el("p", "bo-calib-depends", parameter.depends));
            what.appendChild(el("p", "bo-calib-checked", "Checked by: " + checkTitle(parameter.check)));
            tr.appendChild(what);
            var here = el("td", "bo-calib-here");
            var row = found[parameter.key];
            if (row) {
                here.appendChild(badge(row.verdict));
                if (row.suggested !== null && row.suggested !== undefined) {
                    here.appendChild(el("span", "bo-calib-suggested", "Suggested: " + row.suggested));
                }
                here.appendChild(el("p", "bo-calib-detail", row.detail));
                if (String(row.value) !== String(parameter.value)) {
                    here.appendChild(el("p", "bo-calib-detail", "Checked when the value was " + row.value + "."));
                }
            } else {
                here.appendChild(badge("skipped"));
            }
            tr.appendChild(here);
            $parameters.appendChild(tr);
        });
        var timeline = !!run && run.timeline_step !== "none";
        $hereHeading.textContent = timeline ? "On these networks" : "On this network";
        $parametersOf.textContent = run ?
            "What each value does, why its right size depends on the network, and what the calibration of " +
            fmtWhen(run.started) + " found on " + networksOf(run.timeline_step, run.timeline_window) +
            (timeline ? ", taken together: a value is too low when it is too low on any of them." : ".") :
            "What each value does and why its right size depends on the network. No calibration has checked them yet.";
    }

    // ── The form ────────────────────────────────────────────────────────────

    function renderForm() {
        $checks.replaceChildren();
        info.checks.forEach(function(check) {
            var row = el("label", "bo-maint-strategy");
            var box = document.createElement("input");
            box.type = "checkbox";
            box.value = check.key;
            box.checked = true;
            var body = el("div", "bo-maint-strategy-body");
            body.appendChild(el("span", "bo-maint-strategy-label", check.title));
            body.appendChild(el("span", "bo-maint-strategy-desc", check.question + " " + check.method));
            row.appendChild(box);
            row.appendChild(body);
            $checks.appendChild(row);
        });

        $effort.replaceChildren();
        info.efforts.forEach(function(effort) {
            var option = el("option", null, effort.label);
            option.value = effort.key;
            option.selected = effort.key === info.default_effort;
            $effort.appendChild(option);
        });
        showEffort();

        $export.replaceChildren();
        var kept = formSettings();
        if (kept) {
            var current = el("option", null, "The Structural Analysis form, as set " + fmtWhen(kept.saved_at));
            current.value = FORM_CHOICE;
            $export.appendChild(current);
        }
        var panel = el("option", null, "The Operations panel's defaults");
        panel.value = "";
        $export.appendChild(panel);
        info.exports.forEach(function(entry) {
            var label = entry.name + (entry.nodes ? " (" + entry.nodes + " channels, " + entry.edges + " ties)" : "");
            var option = el("option", null, "The export " + label);
            option.value = entry.name;
            $export.appendChild(option);
        });
        // Which to start on: the form's settings when the page was opened from it, the export named in the
        // address (the Analysis page's "Calibrate" link), else the latest export.
        var named = new URLSearchParams(window.location.search).get("export");
        if (kept && window.location.hash === "#form") {
            $export.value = FORM_CHOICE;
        } else if (named && info.exports.some(function(entry) { return entry.name === named; })) {
            $export.value = named;
        } else if (info.exports.length) {
            $export.value = info.exports[0].name;
        }
        takeNetwork();

        $jobs.max = info.max_jobs;
        $jobs.value = info.default_jobs;
        $jobsHint.textContent = "This machine has " + info.max_jobs + " processor" + (info.max_jobs === 1 ? "" : "s") + ".";
    }

    function showEffort() {
        var chosen = info.efforts.filter(function(effort) { return effort.key === $effort.value; })[0];
        $effortHint.textContent = chosen ? chosen.summary : "";
    }

    // The options of the network chosen, whichever it is.
    function chosenNetwork() {
        if ($export.value === FORM_CHOICE) {
            var kept = formSettings();
            return kept ? { options: kept.network, calibration: kept.calibration || "", form: true } : null;
        }
        var entry = info.exports.filter(function(candidate) { return candidate.name === $export.value; })[0];
        return entry ? { options: entry.options, calibration: "", form: false } : null;
    }

    function showExport() {
        var chosen = chosenNetwork();
        if (!chosen) {
            $exportHint.textContent = "Today's data with the form's defaults: what an analysis run from the panel " +
                "with an untouched form would read.";
            return;
        }
        var options = optionsInWords(chosen.options);
        var lead = chosen.form ?
            "Today's data with the settings of the Structural Analysis form" :
            "Today's data with the options that analysis was made with";
        $exportHint.textContent = lead + (options.length ? ": " + options.join(", ") + "." : ".");
    }

    // A network is chosen: its timeline comes with it (it can still be changed below), and from the form the
    // calibration chosen there too.
    function takeNetwork() {
        var chosen = chosenNetwork();
        if (chosen) {
            $step.value = chosen.options.timeline_step || "none";
            $window.value = chosen.options.timeline_window || "";
            if (chosen.form && info.saved.some(function(saved) { return saved.name === chosen.calibration; })) {
                $values.value = chosen.calibration;
                showValuesChoice();
            }
        }
        showStep();
        showExport();
    }

    // Which values a run checks: Pulpit's own, or a saved calibration's.
    function renderValuesChoice() {
        var chosen = $values.value;
        $values.replaceChildren();
        var own = el("option", null, "Pulpit's own values");
        own.value = "";
        $values.appendChild(own);
        info.saved.forEach(function(saved) {
            var option = el("option", null, "The calibration " + saved.name);
            option.value = saved.name;
            $values.appendChild(option);
        });
        $values.value = info.saved.some(function(saved) { return saved.name === chosen; }) ? chosen : "";
        showValuesChoice();
    }

    function showValuesChoice() {
        var chosen = info.saved.filter(function(saved) { return saved.name === $values.value; })[0];
        $valuesHint.textContent = chosen ? "Sets " + chosen.summary + "." : "The values every analysis uses unless a calibration is chosen.";
    }

    function request() {
        var checks = Array.prototype.slice.call($checks.querySelectorAll("input:checked")).map(function(box) {
            return box.value;
        });
        var body = { checks: checks, effort: $effort.value, calibration: $values.value };
        var chosen = chosenNetwork();
        if (chosen && chosen.form) {
            // Option by option; the timeline is the one set on this page.
            body.network = {};
            Object.keys(chosen.options).forEach(function(key) {
                if (key !== "timeline_step" && key !== "timeline_window") body.network[key] = chosen.options[key];
            });
        } else {
            body.like_export = $export.value;
        }
        body.timeline_step = $step.value;
        body.timeline_window = monthsOf($step, $window);
        if ($jobs.value) body.jobs = Number($jobs.value);
        if ($classes.value.trim()) body.weight_classes = $classes.value.trim();
        if ($louvain.checked) body.optimisers = Object.keys(info.optimisers);
        if ($blockModels.checked) body.block_models = true;
        return body;
    }

    // ── The run and its log ─────────────────────────────────────────────────

    function setRunning(running, text) {
        $run.disabled = running || !info;
        $stop.classList.toggle("d-none", !running);
        $state.textContent = text || "";
    }

    function appendLines(lines) {
        if (!lines.length) return;
        var atBottom = $log.scrollTop + $log.clientHeight >= $log.scrollHeight - 8;
        lines.forEach(function(line) {
            $log.appendChild(el("span", line.cls || null, line.text + "\n"));
        });
        if (atBottom) $log.scrollTop = $log.scrollHeight;
    }

    async function poll() {
        timer = null;
        var state;
        try {
            var query = "?offset=" + offset + (since ? "&since=" + encodeURIComponent(since) : "");
            state = await apiFetch(API + "status/" + query);
        } catch (_) {
            timer = setTimeout(poll, POLL_MS * 2);
            return;
        }
        if (state.start_time !== since) {
            // Another run than the one whose lines are shown.
            since = state.start_time;
            $log.replaceChildren();
            if (resources) resources.clear();
        }
        offset = state.next_offset;
        appendLines(state.lines);
        if (state.lines.length || state.status !== "idle") $logWrap.classList.remove("d-none");
        if (state.status === "running") {
            wasRunning = true;
            setRunning(true, "Running since " + fmtWhen(state.start_time) + ".");
            if (resources) resources.follow();
            timer = setTimeout(poll, POLL_MS);
            return;
        }
        setRunning(false, state.status === "failed" ? "The last run stopped before the end." : "");
        // What the last run took, whole: the graphs of a run that ended stay under its log.
        if (resources && state.status !== "idle") resources.refresh();
        if (wasRunning) {
            wasRunning = false;
            await load(false);
        }
    }

    function startPolling() {
        if (timer === null) poll();
    }

    // ── Results ─────────────────────────────────────────────────────────────

    function verdictTable(table) {
        var wrap = el("div", "bo-calib-table");
        wrap.appendChild(el("h3", "bo-maint-result-title", table.title));
        var scroll = el("div", "bo-calib-scroll");
        var node = el("table", "bo-table");
        var head = document.createElement("tr");
        table.headers.forEach(function(header) {
            var th = el("th", null, header);
            th.scope = "col";
            head.appendChild(th);
        });
        var thead = document.createElement("thead");
        thead.appendChild(head);
        node.appendChild(thead);
        var body = document.createElement("tbody");
        table.rows.forEach(function(cells, index) {
            var tr = document.createElement("tr");
            var verdict = table.verdicts[index];
            cells.forEach(function(cell, column) {
                var td = el("td");
                if (verdict && column === cells.length - 1 && info.verdicts[verdict] === cell) {
                    td.appendChild(badge(verdict));
                } else {
                    td.textContent = cell === null ? "–" : cell;
                }
                tr.appendChild(td);
            });
            if (verdict) tr.className = "bo-calib-row--" + (VERDICT_CLASS[verdict] || "none");
            body.appendChild(tr);
        });
        node.appendChild(body);
        scroll.appendChild(node);
        wrap.appendChild(scroll);
        if (table.note) wrap.appendChild(el("p", "bo-maint-result-summary", table.note));
        return wrap;
    }

    // The tests and tables of one network: the whole range's (the run itself) or a period's.
    function renderNetwork(view) {
        $result.replaceChildren();
        if (view.skipped_reason) {
            $result.appendChild(el("p", "bo-empty", view.skipped_reason));
            return;
        }
        if (view.tests && view.tests.length) {
            var tests = {
                title: "Tests on graphs without structure",
                note: "A calibrated test reads nothing where there is nothing. One that reads high flags " +
                    "structure that is not there: take its borderline results as not significant. One that " +
                    "reads low misses some: what the modularity test flags stands, but a baseline or a " +
                    "robustness z, read on both sides, then flags too much below random.",
                headers: ["Test", "Figures", "Reading"],
                rows: view.tests.map(function(row) { return [row.test, row.detail, info.verdicts[row.verdict]]; }),
                verdicts: view.tests.map(function(row) { return row.verdict; })
            };
            $result.appendChild(verdictTable(tests));
        }
        (view.tables || []).forEach(function(table) {
            $result.appendChild(verdictTable(table));
        });
        if (view.outdated) {
            $result.appendChild(el("p", "bo-maint-result-summary",
                "This calibration was kept by another version of Pulpit: its tables are not shown."));
        }
        Object.keys(view.skipped || {}).forEach(function(key) {
            $result.appendChild(el("p", "bo-maint-result-summary", checkTitle(key) + " was not checked: " + view.skipped[key]));
        });
        if (!$result.children.length) {
            $result.appendChild(el("p", "bo-empty", "No check has ended yet."));
        }
    }

    // A timeline's networks: the whole range, then every period that was checked.
    function renderNetworkChoice(run) {
        var periods = (run && run.periods) || [];
        $networkWrap.classList.toggle("d-none", !periods.length);
        $network.replaceChildren();
        $networkHint.textContent = "";
        if (!periods.length) return;
        var whole = el("option", null, "Whole range");
        whole.value = "";
        $network.appendChild(whole);
        periods.forEach(function(period) {
            var option = el("option", null, period.label + (period.checked ? "" : " (not checked)"));
            option.value = period.key;
            $network.appendChild(option);
        });
    }

    async function showNetwork() {
        if (!shown) return;
        if (!$network.value) {
            $networkHint.textContent = "";
            renderNetwork(shown);
            return;
        }
        try {
            var view = await apiFetch(API + "runs/" + shown.id + "/?period=" + encodeURIComponent($network.value));
            $networkHint.textContent = view.network || "";
            renderNetwork(view);
        } catch (error) {
            $networkHint.textContent = error.message;
        }
    }

    function renderResult(run) {
        shown = run;
        $result.replaceChildren();
        $overview.replaceChildren();
        renderNetworkChoice(run);
        if (!run) {
            $resultTitle.textContent = "Result";
            $resultOf.textContent = "No calibration has been run on this project yet.";
            return;
        }
        $resultTitle.textContent = "Result of " + fmtWhen(run.started);
        var states = {
            running: "Still running: the checks that have ended are shown.",
            stopped: "Stopped before the end: the checks that had ended are shown.",
            interrupted: "Interrupted: the checks that had ended are shown.",
            failed: "Failed" + (run.error ? " (" + run.error + ")" : "") + ": the checks that had ended are shown."
        };
        var parts = [];
        if (run.network) parts.push(run.network);
        parts.push("effort " + run.effort);
        parts.push(run.timeline + " (" + networksOf(run.timeline_step, run.timeline_window) + ")");
        if (run.options && run.options.like_export) parts.push("network as in the export " + run.options.like_export);
        if (run.options && run.options.calibration) parts.push("values of the calibration " + run.options.calibration);
        if (run.seconds) parts.push(fmtDuration(run.seconds));
        if (run.pulpit_version) parts.push("Pulpit " + run.pulpit_version);
        $resultOf.textContent = parts.join(" · ") + "." + (states[run.status] ? " " + states[run.status] : "");
        if (run.networks) $overview.appendChild(verdictTable(run.networks));
        renderNetwork(run);
    }

    function renderRuns() {
        $runs.replaceChildren();
        if (!info.runs.length) {
            var empty = document.createElement("tr");
            var cell = el("td", "bo-empty", "None yet.");
            cell.colSpan = 7;
            empty.appendChild(cell);
            $runs.appendChild(empty);
            return;
        }
        info.runs.forEach(function(run) {
            var tr = document.createElement("tr");
            if (shown && shown.id === run.id) tr.className = "bo-calib-run--shown";
            tr.appendChild(el("td", null, fmtWhen(run.started)));
            tr.appendChild(el("td", null, run.network || "–"));
            tr.appendChild(el("td", null, run.effort + (run.timeline_step !== "none" ? ", " + run.timeline : "")));
            tr.appendChild(el("td", null, run.checks.map(checkTitle).join(", ")));
            tr.appendChild(el("td", null, run.status));
            var summary = [];
            if (run.summary.holds) summary.push(run.summary.holds + " hold");
            if (run.summary.off) summary.push(run.summary.off + " do not");
            if (run.summary.unclear) summary.push(run.summary.unclear + " unclear");
            tr.appendChild(el("td", null, summary.join(", ") || "–"));
            var actions = el("td", "bo-calib-actions");
            var view = el("button", "bo-btn bo-btn--sm", "Show");
            view.type = "button";
            view.addEventListener("click", function() { show(run.id); });
            var remove = el("button", "bo-btn bo-btn--sm bo-btn--danger", "Delete");
            remove.type = "button";
            remove.setAttribute("aria-label", "Delete the calibration of " + fmtWhen(run.started));
            remove.addEventListener("click", function() { removeRun(run); });
            actions.appendChild(view);
            actions.appendChild(remove);
            tr.appendChild(actions);
            $runs.appendChild(tr);
        });
    }

    // ── Saved calibrations ──────────────────────────────────────────────────

    function renderSaved() {
        $saved.replaceChildren();
        if (!info.saved.length) {
            var empty = document.createElement("tr");
            var cell = el("td", "bo-empty", "None yet. Analyses use Pulpit's own values.");
            cell.colSpan = 6;
            empty.appendChild(cell);
            $saved.appendChild(empty);
            return;
        }
        info.saved.forEach(function(saved) {
            var tr = document.createElement("tr");
            if (editing === saved.id) tr.className = "bo-calib-run--shown";
            tr.appendChild(el("td", "bo-calib-parameter-title", saved.name));
            tr.appendChild(el("td", "bo-calib-description", saved.description || "–"));
            tr.appendChild(el("td", null, saved.summary));
            tr.appendChild(el("td", null,
                capitalised(saved.timeline) + ": " + networksOf(saved.timeline_step, saved.timeline_window)));
            tr.appendChild(el("td", null, saved.run_started ? "the run of " + fmtWhen(saved.run_started) : "–"));
            var actions = el("td", "bo-calib-actions");
            var edit = el("button", "bo-btn bo-btn--sm", "Edit");
            edit.type = "button";
            edit.setAttribute("aria-label", "Edit the calibration " + saved.name);
            edit.addEventListener("click", function() { editSaved(saved); });
            var remove = el("button", "bo-btn bo-btn--sm bo-btn--danger", "Delete");
            remove.type = "button";
            remove.setAttribute("aria-label", "Delete the calibration " + saved.name);
            remove.addEventListener("click", function() { removeSaved(saved); });
            actions.appendChild(edit);
            actions.appendChild(remove);
            tr.appendChild(actions);
            $saved.appendChild(tr);
        });
    }

    // One row per parameter: Pulpit's value, what the result shown found, and the value to save.
    function renderSaveValues(values) {
        var found = {};
        ((shown && shown.parameters) || []).forEach(function(row) { found[row.key] = row; });
        $shownHeading.textContent = shown ? "Result of " + fmtWhen(shown.started) : "Result shown";
        $saveValues.replaceChildren();
        info.parameters.forEach(function(parameter) {
            var tr = document.createElement("tr");
            var name = el("td");
            var label = el("label", "bo-calib-parameter-title", parameter.name);
            label.htmlFor = "bo-calib-value-" + parameter.key;
            name.appendChild(label);
            tr.appendChild(name);
            tr.appendChild(el("td", "bo-calib-value", String(parameter["default"])));
            var result = el("td");
            var row = found[parameter.key];
            if (row && row.verdict !== "skipped") {
                result.appendChild(badge(row.verdict));
                var read = "checked at " + row.value;
                if (row.suggested !== null && row.suggested !== undefined) read += ", suggests " + row.suggested;
                result.appendChild(el("span", "bo-calib-suggested-note", read));
            } else {
                result.appendChild(el("span", "bo-calib-suggested-note", "not checked"));
            }
            tr.appendChild(result);
            var cell = el("td");
            var input = document.createElement("input");
            input.type = "number";
            input.id = "bo-calib-value-" + parameter.key;
            input.className = "form-control form-control-sm bo-calib-value-input";
            input.min = parameter.minimum;
            input.max = parameter.maximum;
            input.step = 1;
            input.required = true;
            input.value = values[parameter.key] !== undefined ? values[parameter.key] : parameter["default"];
            input.setAttribute("data-key", parameter.key);
            input.addEventListener("input", function() { markChanged(input, parameter); });
            cell.appendChild(input);
            tr.appendChild(cell);
            $saveValues.appendChild(tr);
            markChanged(input, parameter);
        });
        $saveTake.disabled = !(shown && shown.proposed);
    }

    function markChanged(input, parameter) {
        input.classList.toggle("bo-calib-value-input--changed", String(input.value) !== String(parameter["default"]));
    }

    function setSaveTimeline(step, months) {
        $saveStep.value = step || "none";
        $saveWindow.value = months || "";
        showSaveStep();
    }

    function formValues() {
        var values = {};
        Array.prototype.forEach.call($saveValues.querySelectorAll("input"), function(input) {
            values[input.getAttribute("data-key")] = input.value;
        });
        return values;
    }

    function resetSaveForm() {
        editing = null;
        valuesFrom = null;
        $saveTitle.textContent = "Save a calibration";
        $saveButton.lastChild.textContent = "Save calibration";
        $saveCancel.classList.add("d-none");
        $saveName.value = "";
        $saveDescription.value = "";
        setSaveTimeline("none", null);
        renderSaveValues(info.defaults);
        renderSaved();
    }

    function editSaved(saved) {
        editing = saved.id;
        valuesFrom = saved.run;
        $saveTitle.textContent = "Change the calibration " + saved.name;
        $saveButton.lastChild.textContent = "Save changes";
        $saveCancel.classList.remove("d-none");
        $saveName.value = saved.name;
        $saveDescription.value = saved.description;
        setSaveTimeline(saved.timeline_step, saved.timeline_window);
        $saveState.textContent = "";
        renderSaveValues(saved.values);
        renderSaved();
        $saveForm.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }

    async function removeSaved(saved) {
        var warning = "Delete the calibration " + saved.name + "? Exports made with it keep their own record of its values.";
        if (!window.confirm(warning)) return;
        try {
            await apiFetch(API + "saved/" + saved.id + "/", { method: "DELETE" });
            if (editing === saved.id) editing = null;
            await load(false);
        } catch (error) {
            $saveState.textContent = error.message;
        }
    }

    async function show(id) {
        try {
            var run = await apiFetch(API + "runs/" + id + "/");
            renderResult(run);
            renderParameters(run);
            renderRuns();
            renderSaveValues(formValues());
            document.getElementById("bo-calib-result-panel").scrollIntoView({ behavior: "smooth", block: "start" });
        } catch (error) {
            $state.textContent = error.message;
        }
    }

    async function removeRun(run) {
        if (!window.confirm("Delete the calibration of " + fmtWhen(run.started) + "?")) return;
        try {
            await apiFetch(API + "runs/" + run.id + "/", { method: "DELETE" });
            await load(false);
        } catch (error) {
            $state.textContent = error.message;
        }
    }

    // ── Loading ─────────────────────────────────────────────────────────────

    async function load(first) {
        try {
            info = await apiFetch(API);
        } catch (error) {
            $state.textContent = "Could not load: " + error.message;
            return;
        }
        if (first) {
            renderValuesChoice();
            renderForm();
        } else {
            renderValuesChoice();
        }
        renderResult(info.latest);
        renderParameters(info.latest);
        renderRuns();
        if (first || editing === null) resetSaveForm();
        else renderSaved();
        if (info.task.status === "running") {
            startPolling();
        } else {
            setRunning(false, info.task.status === "failed" ? "The last run stopped before the end." : "");
            if (first && info.task.status !== "idle") startPolling(); // the last run's log
        }
    }

    $effort.addEventListener("change", showEffort);
    $export.addEventListener("change", takeNetwork);
    $step.addEventListener("change", showStep);
    $window.addEventListener("input", showStep);
    $saveStep.addEventListener("change", showSaveStep);
    $saveWindow.addEventListener("input", showSaveStep);
    $values.addEventListener("change", showValuesChoice);
    $network.addEventListener("change", showNetwork);

    $saveTake.addEventListener("click", function() {
        if (!shown || !shown.proposed) return;
        valuesFrom = shown.id;
        renderSaveValues(shown.proposed);
        setSaveTimeline(shown.timeline_step, shown.timeline_window);
        $saveState.textContent = "Values and timeline of the result of " + fmtWhen(shown.started) +
            ": the suggested value where one was too low" +
            (shown.timeline_step !== "none" ? ", the largest that the whole range or any period suggests." : ".");
    });

    $saveCancel.addEventListener("click", function() {
        $saveState.textContent = "";
        resetSaveForm();
    });

    $saveForm.addEventListener("submit", async function(event) {
        event.preventDefault();
        var body = { name: $saveName.value, description: $saveDescription.value, values: formValues(), run: valuesFrom };
        body.timeline_step = $saveStep.value;
        body.timeline_window = monthsOf($saveStep, $saveWindow);
        $saveButton.disabled = true;
        try {
            var kept = editing === null ?
                await apiFetch(API + "saved/", { method: "POST", body: body }) :
                await apiFetch(API + "saved/" + editing + "/", { method: "PATCH", body: body });
            editing = null;
            await load(false);
            $saveState.textContent = "Saved as " + kept.name + ". Choose it in Operations → Structural Analysis.";
        } catch (error) {
            $saveState.textContent = error.message;
        } finally {
            $saveButton.disabled = false;
        }
    });

    $run.addEventListener("click", async function() {
        var body = request();
        if (!body.checks.length) {
            $state.textContent = "Choose at least one check.";
            return;
        }
        setRunning(true, "Starting…");
        try {
            await apiFetch(API + "run/", { method: "POST", body: body });
        } catch (error) {
            setRunning(false, error.message);
            return;
        }
        offset = 0;
        since = null;
        $log.replaceChildren();
        $logWrap.classList.remove("d-none");
        wasRunning = true;
        startPolling();
    });

    $stop.addEventListener("click", async function() {
        if (!window.confirm("Stop the calibration? The checks it finished are kept.")) return;
        $stop.disabled = true;
        try {
            await apiFetch(API + "abort/", { method: "POST" });
            $state.textContent = "Stopping…";
        } catch (error) {
            $state.textContent = error.message;
        } finally {
            $stop.disabled = false;
        }
    });

    load(true);
})();
