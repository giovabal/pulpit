// A page opened straight from a folder (file://): browsers block the scripts that read the page's data, so it
// would stay on "Loading…" with nothing said. This script is a classic one, which still runs there, so it says it.
// Only on the pages that read data (they load a module script); a page that already carries the notice keeps it.
(function() {
    if (window.location.protocol !== "file:") return;
    var main = document.getElementById("main-content");
    if (!main || document.getElementById("export-file-notice")) return;
    if (!document.querySelector("script[type=\"module\"]")) return;
    var notice = document.createElement("p");
    notice.id = "export-file-notice";
    notice.className = "export-notice";
    notice.setAttribute("role", "alert");
    notice.textContent = "This page reads its data through scripts that browsers block when a page is opened straight " +
        "from a folder. Serve the folder over HTTP — for instance run \"python3 -m http.server\" inside it and open " +
        "http://localhost:8000 — or publish it on a web server.";
    main.insertBefore(notice, main.firstChild);
    // Nothing will load: the "Loading…" placeholders would wait for ever.
    Array.prototype.forEach.call(main.querySelectorAll("p, span, div, td"), function(el) {
        if (el.children.length === 0 && el.textContent.trim() === "Loading…") el.textContent = "";
    });
})();

// "On this page": the section headings (h2) of the page as links, in #export-toc when the page has one.
// Page scripts draw most sections after the data arrive, so the list follows the page as it fills in.
(function() {
    var toc = document.getElementById("export-toc");
    var main = document.getElementById("main-content");
    if (!toc || !main) return;

    function slug(text) {
        return "section-" + text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
    }

    function headings() {
        return Array.prototype.filter.call(main.querySelectorAll("h2"), function(h) {
            if (h.closest(".export-page-head, .modal, .dropdown-menu, [hidden], .d-none")) return false;
            return h.textContent.trim() !== "";
        });
    }

    function refresh() {
        var list = headings();
        var signature = list.map(function(h) {
            return h.textContent.trim();
        }).join("\u0000");
        if (toc.getAttribute("data-signature") === signature) return;
        toc.setAttribute("data-signature", signature);
        toc.textContent = "";
        if (list.length < 2) return;
        var label = document.createElement("span");
        label.className = "export-toc-label";
        label.textContent = "On this page";
        toc.appendChild(label);
        list.forEach(function(h) {
            if (!h.id) h.id = slug(h.textContent.trim());
            var a = document.createElement("a");
            a.href = "#" + h.id;
            a.textContent = h.textContent.trim();
            toc.appendChild(a);
        });
    }

    var pending = null;
    new MutationObserver(function() {
        if (pending) clearTimeout(pending);
        pending = setTimeout(refresh, 150);
    }).observe(main, { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "hidden"] });
    refresh();
})();

// A box that scrolls (a wide table on a phone, a long list) can only be moved with a mouse or a finger unless
// something in it takes the keyboard's focus. Each scrolling box of the page with nothing focusable inside
// becomes a focusable group, named after its table or the heading above it, and stops being one when it no
// longer overflows (a wider window) or gains a control. Page scripts fill the page after the data arrive and a
// window can be resized, so the boxes are looked at again after each.
(function() {
    var main = document.getElementById("main-content");
    if (!main) return;
    var MARK = "data-scroll-region";
    var FOCUSABLE = "a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex=\"-1\"])";

    function overflows(box) {
        if (box.scrollWidth <= box.clientWidth + 1 && box.scrollHeight <= box.clientHeight + 1) return false;
        var style = window.getComputedStyle(box);
        var x = style.overflowX,
            y = style.overflowY;
        return ((x === "auto" || x === "scroll") && box.scrollWidth > box.clientWidth + 1) ||
            ((y === "auto" || y === "scroll") && box.scrollHeight > box.clientHeight + 1);
    }

    // The table's own name, else the nearest heading before the box.
    function nameOf(box) {
        var table = box.querySelector("table");
        var label = table && (table.getAttribute("aria-label") || (table.caption && table.caption.textContent));
        for (var node = box; !label && node && node !== main; node = node.parentElement) {
            for (var prev = node.previousElementSibling; prev && !label; prev = prev.previousElementSibling) {
                if (/^H[1-6]$/.test(prev.tagName)) label = prev.textContent;
            }
        }
        label = (label || "").replace(/\s+/g, " ").trim();
        return label ? label + " (scrolls)" : "Scrolling content";
    }

    function refresh() {
        Array.prototype.forEach.call(main.querySelectorAll("div, pre, figure, section, ul, ol, nav"), function(box) {
            var marked = box.hasAttribute(MARK);
            // A box inside a table cell is the table's own business; a marked one is always looked at again.
            if (!marked && box.closest("table")) return;
            var needed = overflows(box) && !box.querySelector(FOCUSABLE);
            if (needed && !marked && !box.hasAttribute("tabindex")) {
                box.setAttribute(MARK, "");
                box.setAttribute("tabindex", "0");
                if (!box.hasAttribute("role")) {
                    box.setAttribute("role", "group");
                    box.setAttribute(MARK, "role");
                }
                if (!box.hasAttribute("aria-label") && !box.hasAttribute("aria-labelledby")) {
                    box.setAttribute("aria-label", nameOf(box));
                    box.setAttribute(MARK, box.getAttribute(MARK) + " label");
                }
            } else if (!needed && marked && document.activeElement !== box) {
                var added = box.getAttribute(MARK);
                box.removeAttribute("tabindex");
                if (added.indexOf("role") !== -1) box.removeAttribute("role");
                if (added.indexOf("label") !== -1) box.removeAttribute("aria-label");
                box.removeAttribute(MARK);
            }
        });
    }

    var pending = null;

    function later() {
        if (pending) clearTimeout(pending);
        pending = setTimeout(refresh, 300);
    }
    new MutationObserver(later).observe(main, { childList: true, subtree: true });
    window.addEventListener("resize", later);
    later();
})();

// The theme switch says which theme is on, not only shows it.
(function() {
    Array.prototype.forEach.call(document.querySelectorAll("[data-theme-set]"), function(button) {
        button.setAttribute("aria-pressed", button.classList.contains("active") ? "true" : "false");
    });
})();
