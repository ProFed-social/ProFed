// Copyright (C) 2026 Christof Donat
// SPDX-License-Identifier: AGPL-3.0-or-later

(function () {
  function region() {
    return document.querySelector("[data-client-error]");
  }

  function show(message) {
    var box = region();
    var text = box && box.querySelector("[data-client-error-text]");
    if ( !text ) { return; }

    text.textContent = message;
    box.hidden = false;
  }

  function hide() {
    var box = region();
    if ( box ) { box.hidden = true; }
  }

  function reported(status) {
    return (status === 401 || status === 403 ? "You are not allowed to do that." :
            status === 404 ? "That is not here any more." :
            status === 409 ? "Somebody changed this in the meantime. Please reload." :
            status === 429 ? "Too many requests. Please wait a moment and try again." :
            status >= 500 ? "The server had a problem. Please try again." :
            "The request failed. Please try again.");
  }

  document.addEventListener("htmx:responseError", function (event) {
    show(reported(event.detail.xhr.status));
  });
  document.addEventListener("htmx:sendError", function () {
    show("The server could not be reached. Please check your connection.");
  });
  document.addEventListener("htmx:timeout", function () {
    show("The server took too long to answer. Please try again.");
  });
  document.addEventListener("htmx:afterRequest", function (event) {
    if ( event.detail.successful ) { hide(); }
  });
  document.addEventListener("click", function (event) {
    if ( event.target.closest && event.target.closest("[data-client-error-close]") ) { hide(); }
  });
})();
