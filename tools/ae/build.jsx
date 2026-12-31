orionRun(function () {
    var s = ARGS.scene, W = s.width || 1080, H = s.height || 1920, fps = s.fps || 30, dur = s.seconds || 6;
    var skipped = [];
    var TRANSFORM = { position: "ADBE Position", scale: "ADBE Scale", rotation: "ADBE Rotate Z", opacity: "ADBE Opacity" };
    var BLENDS = { add: BlendingMode.ADD, screen: BlendingMode.SCREEN, multiply: BlendingMode.MULTIPLY };

    function rgb(hex, fallback) {
        var h = /^#?([0-9a-fA-F]{6})$/.exec(hex || "");
        if (!h) return fallback;
        var n = parseInt(h[1], 16);
        return [(n >> 16 & 255) / 255, (n >> 8 & 255) / 255, (n & 255) / 255];
    }
    function animate(prop, keys) {
        var i, n, ease, dims;
        for (i = 0; i < keys.length; i++) prop.setValueAtTime(keys[i][0], fit(prop, keys[i][1]));
        dims = prop.propertyValueType === PropertyValueType.TwoD ? 2 : prop.propertyValueType === PropertyValueType.ThreeD ? 3 : 1;
        for (n = 1; n <= prop.numKeys; n++) {
            ease = [];
            for (i = 0; i < dims; i++) ease.push(new KeyframeEase(0, 75));
            try { prop.setTemporalEaseAtKey(n, ease, ease); } catch (e) {}
        }
    }
    function fit(prop, value) {   // one number for scale means every axis
        if (typeof value === "string") { var c = rgb(value, null); return c ? [c[0], c[1], c[2], 1] : value; }
        if (typeof value === "number" && prop.matchName === "ADBE Scale") return [value, value, value];
        return value;
    }

    var comp = app.project.items.addComp("orion", W, H, 1, dur, fps);
    comp.layers.addSolid(rgb(s.background, [0, 0, 0]), "background", W, H, 1, dur);
    var layers = s.layers || [];
    for (var n = 0; n < layers.length; n++) {
        var d = layers[n], layer;
        if (d.type === "text") {
            layer = comp.layers.addText(String(d.text || ""));
            var source = layer.property("ADBE Text Properties").property("ADBE Text Document"), doc = source.value;
            doc.resetCharStyle();
            doc.fontSize = d.size || 96;
            doc.fillColor = rgb(d.color, [1, 1, 1]);
            doc.justification = ParagraphJustification.CENTER_JUSTIFY;
            try { doc.font = d.font || "SegoeUI-Bold"; } catch (eFont) { skipped.push("font " + d.font); }
            source.setValue(doc);
            layer.property("ADBE Transform Group").property("ADBE Position").setValue([W / 2, H / 2]);
        } else if (d.type === "image" || d.type === "video") {
            layer = comp.layers.add(app.project.importFile(new ImportOptions(new File(d.src))));
        } else {
            layer = comp.layers.addSolid(rgb(d.color, [1, 1, 1]), d.type || "solid", W, H, 1, dur);
            if (d.type === "adjustment") layer.adjustmentLayer = true;
        }
        var start = d.start || 0;
        if (d.type === "video" || d.type === "image") {
            layer.startTime = start - (d["in"] || 0);
            if (d.fit) d.scale = Math.min(W / layer.width, H / layer.height) * 100;
            if (d.widthPx) d.scale = d.widthPx / layer.width * 100;
        }
        layer.inPoint = start;
        layer.outPoint = Math.min(dur, d.end || dur);
        var t = layer.property("ADBE Transform Group"), key;
        for (key in TRANSFORM) {
            var prop = t.property(TRANSFORM[key]);
            if (d[key] !== undefined) prop.setValue(fit(prop, d[key]));
            if (d.keys && d.keys[key]) animate(prop, d.keys[key]);
        }
        if (d.blend && BLENDS[d.blend]) layer.blendingMode = BLENDS[d.blend];
        if (d.motionBlur) { layer.motionBlur = true; comp.motionBlur = true; }
        var effects = d.effects || [];
        for (var f = 0; f < effects.length; f++) {
            var want = effects[f], stack = layer.property("ADBE Effect Parade"), fx, name;
            if (!stack.canAddProperty(want.match)) { skipped.push("unknown effect " + want.match); continue; }
            fx = stack.addProperty(want.match);
            for (name in want.set || {}) {
                try { fx.property(name).setValue(fit(fx.property(name), want.set[name])); }
                catch (e) { skipped.push(want.match + " / " + name + ": " + e.toString()); }
            }
            for (name in want.keys || {}) {
                try { animate(stack.property(fx.propertyIndex || stack.numProperties).property(name), want.keys[name]); }
                catch (e2) { skipped.push(want.match + " / " + name + ": " + e2.toString()); }
            }
        }
    }
    app.project.save(new File(ARGS.project));
    return { skipped: skipped };
});
