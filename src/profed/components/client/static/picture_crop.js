// Copyright (C) 2026 Christof Donat
// SPDX-License-Identifier: AGPL-3.0-or-later

(function () {
    function within(value, low, high) {
        return Math.min(Math.max(value, low), high);
    }

    function cropping(dialog) {
        var stage = dialog.querySelector("[data-crop-stage]");
        var image = dialog.querySelector("[data-crop-image]");
        var frame = dialog.querySelector("[data-crop-frame]");
        var slider = dialog.querySelector("[data-crop-zoom]");
        var pointers = new Map();
        var current = null;

        function scale() {
            return frame.offsetWidth / current.area.width;
        }

        function draw() {
            function position() {
                return 100 * Math.log(current.largest / current.area.width) / Math.log(current.largest / current.smallest);
            }

            image.style.width = image.naturalWidth * scale() + "px";
            image.style.transform = "translate(" + (frame.offsetLeft - current.area.left * scale()) + "px, " +
                                    (frame.offsetTop - current.area.top * scale()) + "px)";
            slider.disabled = current.largest === current.smallest;
            slider.value = slider.disabled ? 0 : position();
            slider.setAttribute("aria-valuetext", Math.round(100 * current.largest / current.area.width) + "%");
        }

        function place(left, top, width) {
            current.area = {left: within(left, 0, image.naturalWidth - width),
                            top: within(top, 0, Math.max(0, image.naturalHeight - width / current.ratio)),
                            width: width};
            draw();
        }

        function move(across, down) {
            place(current.area.left - across, current.area.top - down, current.area.width);
        }

        function zoom(wanted, across, down) {
            var width = within(wanted, current.smallest, current.largest);
            place(current.area.left + (current.area.width - width) * across,
                  current.area.top + (current.area.width - width) / current.ratio * down,
                  width);
        }

        function zoomAt(wanted, point) {
            var box = frame.getBoundingClientRect();
            zoom(wanted, (point.x - box.left) / box.width, (point.y - box.top) / box.height);
        }

        function held() {
            var points = Array.from(pointers.values());
            var middle = {x: points.reduce(function (sum, point) { return sum + point.x; }, 0) / points.length,
                          y: points.reduce(function (sum, point) { return sum + point.y; }, 0) / points.length};
            return {middle: middle,
                    spread: points.length > 1 ? Math.hypot(points[0].x - points[1].x, points[0].y - points[1].y) : 0};
        }

        function grab(event) {
            if ( event.button > 0 ) { return; }
            pointers.set(event.pointerId, {x: event.clientX, y: event.clientY});
            stage.setPointerCapture(event.pointerId);
        }

        function drag(event) {
            if ( !current || !pointers.has(event.pointerId) ) { return; }
            var before = held();
            pointers.set(event.pointerId, {x: event.clientX, y: event.clientY});
            var after = held();
            move((after.middle.x - before.middle.x) / scale(), (after.middle.y - before.middle.y) / scale());
            if ( before.spread && after.spread )
                zoomAt(current.area.width * before.spread / after.spread, after.middle);
        }

        function release(event) {
            pointers.delete(event.pointerId);
        }

        function wheel(event) {
            event.preventDefault();
            zoomAt(current.area.width * Math.exp(event.deltaY * (event.deltaMode === 1 ? 16 : 1) * 0.0015),
                   {x: event.clientX, y: event.clientY});
        }

        function key(event) {
            var step = current.area.width * (event.shiftKey ? 0.1 : 0.01);
            var action = {ArrowLeft: function () { move(-step, 0); },
                          ArrowRight: function () { move(step, 0); },
                          ArrowUp: function () { move(0, -step); },
                          ArrowDown: function () { move(0, step); },
                          "+": function () { zoom(current.area.width / 1.05, 0.5, 0.5); },
                          "=": function () { zoom(current.area.width / 1.05, 0.5, 0.5); },
                          "-": function () { zoom(current.area.width * 1.05, 0.5, 0.5); }}[event.key];
            if ( !action || event.ctrlKey || event.metaKey || event.altKey ) { return; }
            event.preventDefault();
            action();
        }

        function slide() {
            zoom(current.largest * Math.pow(current.smallest / current.largest, slider.value / 100), 0.5, 0.5);
        }

        function chosen() {
            var width = Math.round(current.area.width);
            return {left: within(Math.round(current.area.left), 0, image.naturalWidth - width),
                    top: within(Math.round(current.area.top),
                                0,
                                Math.max(0, Math.floor(image.naturalHeight - width / current.ratio))),
                    width: width,
                    seen: [image.naturalWidth, image.naturalHeight]};
        }

        function preview(area) {
            var canvas = document.createElement("canvas");
            canvas.width = current.ratio > 1 ? 1200 : 400;
            canvas.height = canvas.width / current.ratio;
            var context = canvas.getContext("2d");
            context.imageSmoothingQuality = "high";
            context.drawImage(image,
                              area.left,
                              area.top,
                              area.width,
                              area.width / current.ratio,
                              0,
                              0,
                              canvas.width,
                              canvas.height);
            return canvas.toDataURL();
        }

        function accept() {
            var area = chosen();
            current.accepted(area, preview(area));
            dialog.close();
        }

        function forget() {
            if ( current ) { URL.revokeObjectURL(current.address); }
            current = null;
            pointers.clear();
            image.removeAttribute("src");
        }

        stage.addEventListener("pointerdown", grab);
        stage.addEventListener("pointermove", drag);
        stage.addEventListener("pointerup", release);
        stage.addEventListener("pointercancel", release);
        stage.addEventListener("wheel", wheel, {passive: false});
        stage.addEventListener("keydown", key);
        slider.addEventListener("input", slide);
        window.addEventListener("resize", function () { if ( current ) { draw(); } });
        dialog.querySelector("[data-crop-accept]").addEventListener("click", accept);
        dialog.querySelector("[data-crop-cancel]").addEventListener("click", function () { dialog.close(); });
        dialog.addEventListener("close", forget);

        return function (request) {
            function ready() {
                var largest = Math.min(image.naturalWidth, Math.floor(image.naturalHeight * request.ratio));
                current = {address: address,
                           ratio: request.ratio,
                           largest: largest,
                           smallest: Math.min(largest, request.minimum),
                           accepted: request.accepted};
                dialog.dataset.kind = request.kind;
                dialog.showModal();
                if ( request.area )
                    place(request.area.left, request.area.top, request.area.width);
                else
                    place((image.naturalWidth - largest) / 2,
                          (image.naturalHeight - largest / request.ratio) / 2,
                          largest);
                stage.focus();
            }

            function unreadable() {
                URL.revokeObjectURL(address);
                request.refused();
            }

            var address = URL.createObjectURL(request.file);
            image.src = address;
            image.decode().then(ready, unreadable);
        };
    }

    function choices(picker, crop) {
        var choosing = null;

        function part(choice, name) {
            return choice.querySelector("[data-picture-" + name + "]");
        }

        function news(choice, text) {
            part(choice, "news").textContent = text;
        }

        function show(choice, state, address) {
            choice.dataset.state = state;
            if ( address )
                part(choice, "shown").src = address;
            else
                part(choice, "shown").removeAttribute("src");
        }

        function carry(choice, files) {
            var carrier = new DataTransfer();
            files.forEach(function (file) { carrier.items.add(file); });
            part(choice, "file").files = carrier.files;
        }

        function take(choice, file, area) {
            crop({file: file,
                  area: area,
                  kind: choice.dataset.pictureChoice,
                  ratio: Number(choice.dataset.ratio),
                  minimum: Number(choice.dataset.minimum),
                  refused: function () { news(choice, "This browser cannot read the file as a picture."); },
                  accepted: function (chosen, preview) {
                      carry(choice, [file]);
                      part(choice, "area").value = [chosen.left, chosen.top, chosen.width].concat(chosen.seen).join(",");
                      part(choice, "removed").value = "";
                      show(choice, "chosen", preview);
                      news(choice, "Not saved yet.");
                  }});
        }

        function choose(choice) {
            choosing = choice;
            picker.value = "";
            picker.click();
        }

        function picked() {
            function megabytes(size) {
                return (size / 1024 / 1024).toFixed(1).replace(".0", "") + " MB";
            }

            var file = picker.files[0];
            var limit = choosing && Number(choosing.dataset.limit);
            if ( !file || !choosing ) { return; }
            if ( limit && file.size > limit )
                news(choosing, "The file has " + megabytes(file.size) + ". This server takes up to " + megabytes(limit) + ".");
            else
                take(choosing, file, null);
        }

        function recrop(choice) {
            function kept() {
                var numbers = part(choice, "area").value.split(",").map(Number);
                return {left: numbers[0], top: numbers[1], width: numbers[2]};
            }

            take(choice, part(choice, "file").files[0], kept());
        }

        function empty(choice) {
            carry(choice, []);
            part(choice, "area").value = "";
        }

        function remove(choice) {
            empty(choice);
            part(choice, "removed").value = "true";
            show(choice, "removed", "");
            news(choice, "Removed once you save.");
        }

        function undo(choice) {
            empty(choice);
            part(choice, "removed").value = "";
            show(choice, choice.dataset.stored ? "stored" : "empty", choice.dataset.stored);
            news(choice, "");
        }

        function clicked(event) {
            [["choose", choose], ["recrop", recrop], ["remove", remove], ["undo", undo]].forEach(function (action) {
                var button = event.target.closest && event.target.closest("[data-picture-" + action[0] + "]");
                if ( button ) { action[1](button.closest("[data-picture-choice]")); }
            });
        }

        picker.addEventListener("change", picked);
        document.addEventListener("click", clicked);
    }

    document.addEventListener("DOMContentLoaded", function () {
        var picker = document.querySelector("[data-picture-picker]");
        var dialog = document.querySelector("[data-crop-dialog]");
        if ( picker && dialog ) { choices(picker, cropping(dialog)); }
    });
})();

