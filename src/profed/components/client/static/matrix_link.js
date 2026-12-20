// Copyright (C) 2026 Christof Donat
// SPDX-License-Identifier: AGPL-3.0-or-later

(function () {
    function stayed() {
        return document.visibilityState === "visible" && document.hasFocus();
    }

    function offered(event) {
        var link = event.target.closest && event.target.closest("a.u-impp[href^='matrix:']");
        var fallback = link && link.parentElement.querySelector(".matrix-fallback");
        if ( fallback ) {
            window.setTimeout(function () {
                fallback.hidden = fallback.hidden && !stayed();
            }, 1500);
        }
    }

    document.addEventListener("click", offered);
})();
