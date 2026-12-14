// "Notify me when the run ends": the option of each task of the Operations panel. A desktop notification,
// shown by this browser when the page sees the run end; nothing is sent by the server, so the page has to stay
// open, in the background or not. The choice is this browser's own (localStorage, one key a task), off until
// ticked, and is read when the run ends: it can be changed while the task runs.
//
//   var option = PulpitNotify.option(checkbox, hint, "crawl_channels");
//   option.wanted();                                  ticked, and the browser still allows notifications
//   PulpitNotify.show(title, { body, tag, icon, onOpen });   true when the notification was handed over
//
// The browser asks its own question the first time a box is ticked; refused or left unanswered, the box goes
// back to unticked and the hint under it says why. Two pages open on the panel show one notification, not two:
// the tag is the run's.
(function() {
    "use strict";

    var KEY = "pulpit.notify.";

    function supported() {
        return "Notification" in window;
    }

    function granted() {
        return supported() && Notification.permission === "granted";
    }

    function stored(key) {
        try { return window.localStorage.getItem(key) === "1"; } catch (e) { return false; }
    }

    function store(key, on) {
        try {
            if (on) window.localStorage.setItem(key, "1");
            else window.localStorage.removeItem(key);
        } catch (e) {}
    }

    // Why this page cannot notify, in words.
    function refusal(permission) {
        if (window.isSecureContext === false) {
            return "Browsers only show notifications from a secure page: open Pulpit over HTTPS, or as localhost " +
                "on the machine it runs on.";
        }
        if (permission === "denied") {
            return "This browser blocks notifications from this site. Allow them in the site's settings, then " +
                "tick the box again.";
        }
        return "Notifications were not allowed. Tick the box again to be asked once more.";
    }

    // The browser's own question. Older Safari answers through a callback and returns nothing.
    function ask() {
        return new Promise(function(resolve) {
            var answered = false;

            function answer(permission) {
                if (answered) return;
                answered = true;
                resolve(permission || Notification.permission);
            }
            try {
                var asked = Notification.requestPermission(answer);
                if (asked && asked.then) asked.then(answer, function() { answer("denied"); });
            } catch (e) {
                answer("denied");
            }
        });
    }

    function option(checkbox, hint, task) {
        var key = KEY + task;

        function say(text) {
            if (!hint) return;
            hint.textContent = text || "";
            hint.hidden = !text;
        }

        if (!checkbox) return { wanted: function() { return false; } };
        if (!supported()) {
            checkbox.checked = false;
            checkbox.disabled = true;
            say(window.isSecureContext === false ? refusal("denied") : "This browser has no desktop notifications.");
            return { wanted: function() { return false; } };
        }

        // A choice kept from a time the browser allowed notifications is not shown as on once it no longer does.
        checkbox.checked = stored(key) && granted();

        checkbox.addEventListener("change", function() {
            if (!checkbox.checked) {
                store(key, false);
                say("");
                return;
            }
            if (granted()) {
                store(key, true);
                say("");
                return;
            }
            ask().then(function(permission) {
                // Unticked again while the browser was asking: the answer changes nothing.
                if (!checkbox.checked) return;
                if (permission === "granted") {
                    store(key, true);
                    say("");
                } else {
                    checkbox.checked = false;
                    store(key, false);
                    say(refusal(permission));
                }
            });
        });

        // Ticked or unticked in another page of this browser.
        window.addEventListener("storage", function(event) {
            if (event.key === key) checkbox.checked = event.newValue === "1" && granted();
        });

        return {
            wanted: function() { return checkbox.checked && granted(); },
        };
    }

    function show(title, details) {
        details = details || {};
        if (!granted()) return false;
        var options = { body: details.body || "" };
        if (details.tag) options.tag = details.tag;
        if (details.icon) options.icon = details.icon;
        try {
            var note = new Notification(title, options);
            note.onclick = function() {
                window.focus();
                if (details.onOpen) details.onOpen();
                note.close();
            };
            return true;
        } catch (e) {
            // Chrome on Android only notifies through a service worker, which Pulpit does not have.
            return false;
        }
    }

    window.PulpitNotify = { option: option, show: show };
})();
