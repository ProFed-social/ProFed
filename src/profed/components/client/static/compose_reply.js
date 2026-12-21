// Copyright (C) 2026 Christof Donat
// SPDX-License-Identifier: AGPL-3.0-or-later

(function () {
    function dialog() {
        return document.querySelector(".compose-dialog");
    }

    function compose() {
        var box = dialog();
        return box && box.querySelector(".compose");
    }

    function clearTarget(form) {
        form.querySelector("[name=in_reply_to_id]").value = "";
        form.querySelector(".compose-reply-target").hidden = true;
        form.querySelector(".compose-heading").textContent = "New post";
    }

    function open(form) {
        dialog().showModal();
        form.dispatchEvent(new CustomEvent("compose:opened"));
        form.querySelector("textarea").focus();
    }

    function bindTriggers(root) {
        function replyTo(form, button) {
            form.querySelector("[name=in_reply_to_id]").value = button.dataset.replyId;
            form.querySelector(".compose-reply-target-name").textContent = button.dataset.replyName;
            form.querySelector(".compose-reply-target-text").textContent = button.dataset.replyText;
            form.querySelector(".compose-reply-target").hidden = false;
            form.querySelector(".compose-heading").textContent = "Reply";
        }

        root.querySelectorAll(".reply-trigger").forEach(function (button) {
            button.addEventListener("click", function () {
                var form = compose();
                if ( !form )
                    return;
                replyTo(form, button);
                open(form);
            });
        });
    }

    function bindCompose() {
        function show(markup) {
            var posts = document.querySelector("[data-new-posts]");
            if ( !posts )
                return;

            var before = Array.prototype.slice.call(posts.children);
            posts.insertAdjacentHTML("afterbegin", markup);
            Array.prototype.forEach.call(posts.children, function (child) {
                if ( before.indexOf(child) !== -1 )
                    return;
                if ( window.htmx )
                    window.htmx.process(child);
                bindTriggers(child);
            });
        }

        function expect(replied, posted) {
            function listOf(holder, place) {
                var existing = place === "focus" ?
                               document.getElementById("replies-" + holder.dataset.unit) :
                               holder.querySelector(":scope > ul.tree-replies");
                if ( existing )
                    return existing;

                var created = document.createElement("ul");
                created.className = "tree-replies";
                created.id = "replies-" + holder.dataset.unit;
                created.dataset.depth = place === "focus" ? 1 : Number(holder.parentElement.dataset.depth) + 1;
                created.dataset.created = "";
                holder.insertAdjacentElement(place === "focus" ? "afterend" : "beforeend", created);
                return created;
            }

            function pending(holder, listed, place) {
                var element = document.createElement(listed ? "li" : "div");
                var focus = document.querySelector(".focus");
                element.className = (listed ? "tree-node " : "") + "reply-pending";
                element.dataset.posted = "";
                element.dataset.holder = holder.dataset.unit;
                element.hidden = !listed;
                element.setAttribute("hx-get",
                                     "/arrival?uri=" + encodeURIComponent(posted) +
                                     "&holder=" + holder.dataset.unit +
                                     "&place=" + place +
                                     "&listed=" + (listed ? 1 : 0) +
                                     "&selected=" + (focus ? focus.id.replace("status-", "") : "") +
                                     "&attempt=0");
                element.setAttribute("hx-trigger", "load");
                element.setAttribute("hx-swap", "outerHTML");
                element.innerHTML = listed ?
                                    '<span class="more-hint" role="status"><span class="spinner" aria-hidden="true">' +
                                    '</span></span>' :
                                    "";
                return element;
            }

            var target = document.getElementById("status-" + replied);
            var holder = target && target.closest("[data-unit]");
            if ( !holder || !posted )
                return;

            var place = holder.classList.contains("focus") ? "focus" :
                        holder.classList.contains("tree-node") ? "tree" :
                        "ancestor";
            var listed = place !== "ancestor" && !holder.querySelector(":scope > .subtree[data-level]");
            var element = pending(holder, listed, place);
            if ( listed )
                listOf(holder, place).appendChild(element);
            else
                holder.appendChild(element);
            if ( window.htmx )
                window.htmx.process(element);
        }

        function done(form) {
            form.reset();
            clearTarget(form);
            form.dispatchEvent(new CustomEvent("compose:reset"));
            dialog().close();
        }

        var form = compose();
        if ( !form )
            return;
        document.querySelector(".compose-open").addEventListener("click", function () {
            clearTarget(form);
            open(form);
        });
        form.querySelector(".compose-close").addEventListener("click", function () { dialog().close(); });
        form.querySelector(".compose-reply-clear").addEventListener("click", function () { clearTarget(form); });
        form.addEventListener("htmx:afterRequest", function (event) {
            if ( event.detail.elt !== form || !event.detail.successful )
                return;
            var replied = form.querySelector("[name=in_reply_to_id]").value;
            if ( replied && document.querySelector(".discussion") )
                expect(replied, event.detail.xhr.getResponseHeader("Profed-Posted"));
            else
                show(event.detail.xhr.responseText);
            done(form);
        });
    }

    document.addEventListener("DOMContentLoaded", function () {
        bindTriggers(document);
        bindCompose();
    });
    document.addEventListener("htmx:afterSwap", function (event) { bindTriggers(event.target); });
    document.addEventListener("htmx:afterRequest", function (event) {
        function counted(holder) {
            function relabel(marker, count) {
                var replies = count === 1 ? "reply" : "replies";
                marker.textContent = "+ " + count;
                marker.title = count + " more " + replies + " - open this post in the center";
                marker.setAttribute("aria-label", count + " more " + replies + ", open this post in the center");
            }

            function markerOf(node, cut) {
                var marker = node.querySelector(":scope > .subtree");
                if ( marker || cut === null )
                    return marker;

                marker = document.createElement("a");
                marker.className = cut ? "subtree cut" : "subtree";
                marker.href = node.querySelector("[data-href]").getAttribute("data-href");
                marker.textContent = "+ 0";
                node.appendChild(marker);
                return marker;
            }

            function bump(marker) {
                if ( marker )
                    relabel(marker, Number(marker.textContent.replace(/[^0-9]/g, "")) + 1);
            }

            if ( holder.classList.contains("focus") )
                return;
            bump(markerOf(holder, holder.classList.contains("tree-node")));
            var node = holder.parentElement.closest("li.tree-node");
            while ( node ) {
                bump(markerOf(node, null));
                node = node.parentElement.closest("li.tree-node");
            }
        }

        if ( event.detail.xhr.getResponseHeader("Profed-Arrived") !== "unit" )
            return;

        var asked = new URL(event.detail.xhr.responseURL);
        var holder = document.querySelector("[data-unit='" + asked.searchParams.get("holder") + "']");
        if ( holder )
            counted(holder);
    });
    document.addEventListener("htmx:afterSettle", function () {
        document.querySelectorAll("li[data-posted]").forEach(function (posted) {
            var anchor = posted.querySelector("[id^='status-']");
            if ( anchor && document.querySelectorAll("[id='" + anchor.id + "']").length > 1 )
                posted.remove();
        });
        document.querySelectorAll("ul.tree-replies[data-created]:empty").forEach(function (list) { list.remove(); });
    });
})();
