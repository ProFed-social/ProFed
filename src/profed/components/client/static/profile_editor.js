// Copyright (C) 2026 Christof Donat
// SPDX-License-Identifier: AGPL-3.0-or-later

(function () {
    function removed(event) {
        var button = event.target.closest && event.target.closest("[data-remove-entry]");
        var entry = button && button.closest(".editor-entry");
        if ( entry ) { entry.remove(); }
    }

    function answered(event) {
        function editor() {
            return event.detail.target && event.detail.target.matches && event.detail.target.matches("[data-profile-editor]");
        }
        function form() {
            return String(event.detail.serverResponse || "").trim().indexOf("<form") === 0;
        }
        if ( event.detail.xhr.status >= 400 && editor() && form() ) {
            event.detail.shouldSwap = true;
            event.detail.isError = false;
        }
    }

    document.addEventListener("click", removed);
    document.addEventListener("htmx:beforeSwap", answered);
})();
