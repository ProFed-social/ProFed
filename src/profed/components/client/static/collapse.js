// Copyright (C) 2026 Christof Donat
// SPDX-License-Identifier: AGPL-3.0-or-later

(function () {
    function overflows(content) {
        var max = parseFloat(getComputedStyle(content).maxHeight);
        return isNaN(max) ?
               content.scrollHeight - content.clientHeight > 2 :
               content.scrollHeight > max + 2;
    }

    function measure(root) {
        root.querySelectorAll(".e-content.not-expandable, .thread-body.not-expandable").forEach(function (content) {
            if ( overflows(content) )
                content.classList.replace("not-expandable", "expandable");
        });
        root.querySelectorAll(".e-content.expandable, .thread-body.expandable").forEach(function (content) {
            if ( !overflows(content) )
                content.classList.replace("expandable", "not-expandable");
        });
    }

    function bind(root) {
        root.querySelectorAll(".show-more").forEach(function (more) {
            more.addEventListener("click", function () {
                more.parentElement.querySelector(".thread-body, .e-content")
                    .classList.replace("expandable", "collapsable");
            });
        });
        root.querySelectorAll(".show-less").forEach(function (less) {
            less.addEventListener("click", function () {
                less.parentElement.querySelector(".thread-body, .e-content")
                    .classList.replace("collapsable", "expandable");
            });
        });
        root.querySelectorAll("details.warning").forEach(function (warning) {
            warning.addEventListener("toggle", function () {
                measure(document);
            });
        });
    }

    function start(root) {
        measure(root);
        bind(root);
    }

    if ( document.fonts && document.fonts.ready )
        document.fonts.ready.then(function () { start(document); });
    else
        document.addEventListener("DOMContentLoaded", function () { start(document); });

    document.addEventListener("htmx:afterSwap", function (event) { start(event.target); });
})();

