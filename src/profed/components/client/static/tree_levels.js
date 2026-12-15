// Copyright (C) 2026 Christof Donat
// SPDX-License-Identifier: AGPL-3.0-or-later

(function () {
    var COOKIE = "profed_tree_levels";
    var pending = null;

    function levels() {
        var probe = document.querySelector("main.column > *");
        return probe ? parseInt(getComputedStyle(probe).getPropertyValue("--tree-levels"), 10) : NaN;
    }

    function remember(value) {
        document.cookie = COOKIE + "=" + value + "; path=/; max-age=31536000; SameSite=Lax" +
                          (location.protocol === "https:" ? "; Secure" : "");
    }

    function deepen(value) {
        document.querySelectorAll(".subtree[data-level]").forEach(function (marker) {
            if ( Number(marker.dataset.level) < value ) {
                delete marker.dataset.level;
                htmx.trigger(marker, "deeper");
            }
        });
    }

    function refresh() {
        var value = levels();
        if ( isNaN(value) )
            return;
        remember(value);
        deepen(value);
    }

    window.addEventListener("resize", function () {
        clearTimeout(pending);
        pending = setTimeout(refresh, 150);
    });
    window.addEventListener("focus", refresh);
    htmx.onLoad(refresh);
})();
