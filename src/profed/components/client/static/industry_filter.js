// Copyright (C) 2026 Christof Donat
// SPDX-License-Identifier: AGPL-3.0-or-later

(function () {
    function shown(node, query) {
        var own = node.getAttribute("data-industry").indexOf(query) >= 0;
        var inner = node.querySelector(".industry-node:not([hidden])") !== null;
        var details = node.querySelector(":scope > details");
        node.hidden = query !== "" && !own && !inner;
        if ( details ) {
            details.open = query !== "" ? inner : details.querySelector(".industry-level input:checked") !== null;
        }
    }

    function filtered(event) {
        var input = event.target.closest && event.target.closest("[data-industry-filter]");
        var tree = input && document.getElementById(input.getAttribute("data-industry-filter"));
        var query = input ? input.value.trim().toLowerCase() : "";
        if ( tree ) {
            Array.prototype.slice.call(tree.querySelectorAll(".industry-node")).reverse().forEach(function (node) {
                shown(node, query);
            });
        }
    }

    document.addEventListener("input", filtered);
})();
