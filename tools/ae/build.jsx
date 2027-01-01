orionRun(function () {
    var s = ARGS.scene, W = s.width || 1080, H = s.height || 1920, fps = s.fps || 30, dur = s.seconds || 6;
    var skipped = [], made = {}, mattes = [];
    var SPIN = ["ADBE Rotate X", "ADBE Rotate Y", "ADBE Rotate Z"];
    var LIGHTS = { point: LightType.POINT, sun: LightType.PARALLEL, spot: LightType.SPOT, ambient: LightType.AMBIENT };
    var TRANSFORM = { position: "ADBE Position", scale: "ADBE Scale", rotation: "ADBE Rotate Z", opacity: "ADBE Opacity" };
    var BLENDS = { add: BlendingMode.ADD, screen: BlendingMode.SCREEN, multiply: BlendingMode.MULTIPLY,
        overlay: BlendingMode.OVERLAY, softlight: BlendingMode.SOFT_LIGHT, difference: BlendingMode.DIFFERENCE,
        darken: BlendingMode.DARKEN, lighten: BlendingMode.LIGHTEN };

    function rgb(hex, fallback) {
        var h = /^#?([0-9a-fA-F]{6})$/.exec(hex || "");
        if (!h) return fallback;
        var n = parseInt(h[1], 16);
        return [(n >> 16 & 255) / 255, (n >> 8 & 255) / 255, (n & 255) / 255];
    }
    function animate(prop, keys) {
        var i, n, ease, dims;
        if (keys.length && keys[0].length > 2) return curves(prop, keys);
        for (i = 0; i < keys.length; i++) prop.setValueAtTime(keys[i][0], fit(prop, keys[i][1]));
        dims = prop.propertyValueType === PropertyValueType.TwoD ? 2 : prop.propertyValueType === PropertyValueType.ThreeD ? 3 : 1;
        for (n = 1; n <= prop.numKeys; n++) {
            ease = [];
            for (i = 0; i < dims; i++) ease.push(new KeyframeEase(0, 75));
            try { prop.setTemporalEaseAtKey(n, ease, ease); } catch (e) {}
        }
    }
    // keys with their own ease: four Bezier numbers, or "hold". Influence is the handle's length, speed its slope.
    function curves(prop, keys) {
        var i, d, at, a, b, c, dt, gap, before, after, flat = prop.isSpatial, dims, v = [];
        for (i = 0; i < keys.length; i++) { prop.setValueAtTime(keys[i][0], fit(prop, keys[i][1])); v.push(fit(prop, keys[i][1])); }
        dims = flat || !(v[0] instanceof Array) ? 1 : v[0].length;
        function side(k, which, d) {   // which: 0 leaves key k, 1 arrives at key k + 1
            var x, y;
            if (k < 0 || k >= keys.length - 1 || keys[k][2] === "hold") return new KeyframeEase(0, 33.333);
            c = keys[k][2]; dt = Math.max(keys[k + 1][0] - keys[k][0], .0001); a = v[k]; b = v[k + 1];
            if (flat) { gap = 0; for (var n = 0; n < a.length; n++) gap += Math.pow(b[n] - a[n], 2); gap = Math.sqrt(gap); }
            else gap = a instanceof Array ? b[d] - a[d] : b - a;
            x = which ? 1 - c[2] : c[0]; y = which ? 1 - c[3] : c[1]; x = Math.max(x, .001);
            return new KeyframeEase(y / x * gap / dt, Math.min(100, Math.max(.1, x * 100)));
        }
        for (i = 0; i < keys.length; i++) {
            at = prop.nearestKeyIndex(keys[i][0]); before = []; after = [];
            for (d = 0; d < dims; d++) { before.push(side(i - 1, 1, d)); after.push(side(i, 0, d)); }
            if (flat) { var still = []; for (d = 0; d < v[i].length; d++) still.push(0); prop.setSpatialTangentsAtKey(at, still, still); }
            prop.setTemporalEaseAtKey(at, before, after);
            if (keys[i][2] === "hold") prop.setInterpolationTypeAtKey(at, KeyframeInterpolationType.BEZIER, KeyframeInterpolationType.HOLD);
        }
    }
    function fit(prop, value) {   // one number for scale means every axis
        if (typeof value === "string") { var c = rgb(value, null); return c ? [c[0], c[1], c[2], 1] : value; }
        if (typeof value === "number" && prop.matchName === "ADBE Scale") return [value, value, value];
        return value;
    }

    // a vector shape layer: rectangle, ellipse, polygon, star or a drawn path
    function shape(d) {
        var made = comp.layers.addShape(), group = made.property("ADBE Root Vectors Group").addProperty("ADBE Vector Group").property("ADBE Vectors Group");
        var part, i, path, w = d.width || 300, h = d.height || 300;
        if (d.points && d.points.length) {
            path = new Shape(); path.vertices = d.points; path.closed = !!d.closed;
            group.addProperty("ADBE Vector Shape - Group").property("ADBE Vector Shape").setValue(path);
        } else if (d.kind === "ellipse") {
            group.addProperty("ADBE Vector Shape - Ellipse").property("ADBE Vector Ellipse Size").setValue([w, h]);
        } else if (d.kind === "polygon" || d.kind === "star") {
            part = group.addProperty("ADBE Vector Shape - Star");
            part.property("ADBE Vector Star Type").setValue(d.kind === "star" ? 1 : 2);
            part.property("ADBE Vector Star Points").setValue(d.sides || 5);
            part.property("ADBE Vector Star Outer Radius").setValue(w / 2);
            if (d.kind === "star") part.property("ADBE Vector Star Inner Radius").setValue(w / 4);
        } else {
            part = group.addProperty("ADBE Vector Shape - Rect");
            part.property("ADBE Vector Rect Size").setValue([w, h]);
            part.property("ADBE Vector Rect Roundness").setValue(d.radius || 0);
        }
        if (d.strokeWidth && d.stroke) {
            part = group.addProperty("ADBE Vector Graphic - Stroke");
            part.property("ADBE Vector Stroke Color").setValue(rgb(d.stroke, [1, 1, 1]));
            part.property("ADBE Vector Stroke Width").setValue(d.strokeWidth);
        }
        if (!(d.points && !d.closed)) group.addProperty("ADBE Vector Graphic - Fill").property("ADBE Vector Fill Color").setValue(rgb(d.color, [1, 1, 1]));
        return made;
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
            var strong = /[A-Za-z\u00C0-\u08FF\u0900-\u1FFF\u200F\uFB1D-\uFDFF\uFE70-\uFEFC]/.exec(String(d.text || ""));
            if (strong && /[\u0590-\u08FF\u200F\uFB1D-\uFDFF\uFE70-\uFEFC]/.test(strong[0])) {   // Arabic, Hebrew: needs After Effects 24
                try { doc.direction = ParagraphDirection.DIRECTION_RIGHT_TO_LEFT; } catch (eWay) { skipped.push("right-to-left text direction"); }
            }
            source.setValue(doc);
            layer.property("ADBE Transform Group").property("ADBE Position").setValue([W / 2, H / 2]);
        } else if (d.type === "shape") {
            layer = shape(d);
        } else if (d.type === "null") {
            layer = comp.layers.addNull(dur);
        } else if (d.type === "camera") {
            layer = comp.layers.addCamera("camera", [W / 2, H / 2]);
            layer.autoOrient = AutoOrientType.NO_AUTO_ORIENT;
            layer.property("ADBE Camera Options Group").property("ADBE Camera Zoom").setValue(d.lens || 1000);
        } else if (d.type === "light") {
            layer = comp.layers.addLight("light", [W / 2, H / 2]);
            layer.lightType = LIGHTS[d.light] || LightType.POINT;
            layer.property("ADBE Light Options Group").property("ADBE Light Intensity").setValue(d.intensity || 100);
            layer.property("ADBE Light Options Group").property("ADBE Light Color").setValue(rgb(d.color, [1, 1, 1]));
        } else if (d.type === "image" || d.type === "video" || d.type === "audio") {
            layer = comp.layers.add(app.project.importFile(new ImportOptions(new File(d.src))));
        } else {
            layer = comp.layers.addSolid(rgb(d.color, [1, 1, 1]), d.type || "solid", W, H, 1, dur);
            if (d.type === "adjustment") layer.adjustmentLayer = true;
        }
        var start = d.start || 0;
        if (d.type === "video" || d.type === "image" || d.type === "audio") {
            layer.startTime = start - (d["in"] || 0);
            if (d.fit) d.scale = Math.min(W / layer.width, H / layer.height) * 100;
            if (d.width && d.type === "image") d.widthPx = d.width * (d.scale === undefined ? 100 : d.scale) / 100;
            if (d.widthPx) d.scale = d.widthPx / layer.width * 100;
        }
        layer.inPoint = start;
        layer.outPoint = Math.min(dur, d.end || dur);
        if (d.name) layer.name = d.name;
        if (d.id) made[d.id] = layer;
        if (d.matte) mattes.push({ layer: layer, matte: d.matte, by: d.matteBy || "alpha" });
        if (d.type === "audio") continue;
        if (d.three && d.type !== "camera" && d.type !== "light") layer.threeDLayer = true;
        var t = layer.property("ADBE Transform Group"), key;
        for (var axis = 0; d.spin && axis < 3; axis++) {
            if (!d.three && axis < 2) continue;
            var turn = t.property(SPIN[axis]), spins = d.keys && d.keys.spin, one = [];
            if (!turn || d.type === "light") continue;
            if (spins) { for (var a = 0; a < spins.length; a++) one.push([spins[a][0], spins[a][1][axis]]); animate(turn, one); }
            else turn.setValue(d.spin[axis]);
        }
        for (key in TRANSFORM) {
            var prop = t.property(TRANSFORM[key]);
            if (!prop || ((d.type === "camera" || d.type === "light") && key !== "position")) continue;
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
    for (var q = 0; q < mattes.length; q++) {
        var cutter = made[mattes[q].matte];
        try { mattes[q].layer.setTrackMatte(cutter, { "alpha": TrackMatteType.ALPHA, "alpha-out": TrackMatteType.ALPHA_INVERTED, "luma": TrackMatteType.LUMA, "luma-out": TrackMatteType.LUMA_INVERTED }[mattes[q].by]); }
        catch (e3) { skipped.push("matte of " + mattes[q].layer.name + ": " + e3.toString()); }
    }
    if (s.blur) { comp.motionBlur = true; comp.shutterAngle = s.blur; }
    app.project.save(new File(ARGS.project));
    return { skipped: skipped };
});
