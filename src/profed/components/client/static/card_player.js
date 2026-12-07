// Copyright (C) 2026 Christof Donat
// SPDX-License-Identifier: AGPL-3.0-or-later

(function () {
  document.addEventListener("click", function (event) {
    function player(source, title) {
      var frame = document.createElement("iframe");
      frame.className = "card-frame";
      frame.setAttribute("src", source);
      frame.setAttribute("title", title || "Embedded player");
      frame.setAttribute("referrerpolicy", "no-referrer");
      frame.setAttribute("allow", "fullscreen");
      frame.setAttribute("allowfullscreen", "");
      frame.setAttribute("loading", "lazy");
      return frame;
    }

    var button = event.target.closest && event.target.closest("[data-card-player]");
    if ( !button || !button.getAttribute("data-card-player") ) { return; }

    event.preventDefault();
    button.replaceWith(player(button.getAttribute("data-card-player"),
                              button.getAttribute("data-card-title")));
  });
})();
