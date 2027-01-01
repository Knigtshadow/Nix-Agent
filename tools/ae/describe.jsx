orionRun(function () {
    var comp = app.project.items.addComp("probe", 100, 100, 1, 1, 30);
    var fx = comp.layers.addSolid([0, 0, 0], "s", 100, 100, 1).property("ADBE Effect Parade").addProperty(ARGS.match);
    var settings = [];
    for (var i = 1; i <= fx.numProperties; i++) {
        var p = fx.property(i);
        if (p.propertyType !== PropertyType.PROPERTY || p.propertyValueType === PropertyValueType.NO_VALUE || p.propertyValueType === PropertyValueType.CUSTOM_VALUE) continue;
        var item = { name: p.name };
        try { item["default"] = p.value; } catch (e) {}
        if (p.hasMin) item.min = p.minValue;
        if (p.hasMax) item.max = p.maxValue;
        settings.push(item);
    }
    return { name: fx.name, match: fx.matchName, settings: settings };
});
