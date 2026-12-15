// Copyright (C) 2026 Christof Donat
// SPDX-License-Identifier: AGPL-3.0-or-later

(function () {
    var INTERACTIVE = "a, button, input, textarea, select, summary, label, video, audio, iframe, dialog, " +
                      "[popover], .media-block, .card";

    function open(event) {
        var entry = event.target.closest("[data-href]");
        if ( !entry || event.target.closest(INTERACTIVE) || String(window.getSelection()).length > 0 )
            return;
        if ( event.button === 1 || event.ctrlKey || event.metaKey )
            window.open(entry.dataset.href, "_blank", "noopener");
        else if ( event.button === 0 )
            window.location.assign(entry.dataset.href);
    }

    document.addEventListener("click", open);
    document.addEventListener("auxclick", open);
})();
