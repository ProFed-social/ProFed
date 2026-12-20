// Copyright (C) 2026 Christof Donat
// SPDX-License-Identifier: AGPL-3.0-or-later

(function () {
    function shown(choice, query) {
        var checked = choice.querySelector("input:checked") !== null;
        choice.hidden = query !== "" && !checked && choice.getAttribute("data-choice").indexOf(query) < 0;
    }

    function filtered(event) {
        var input = event.target.closest && event.target.closest("[data-choice-filter]");
        var list = input && document.getElementById(input.getAttribute("data-choice-filter"));
        var query = input ? input.value.trim().toLowerCase() : "";
        if ( list ) {
            Array.prototype.forEach.call(list.querySelectorAll(".listed-choice"), function (choice) {
                shown(choice, query);
            });
        }
    }

    document.addEventListener("input", filtered);
})();
