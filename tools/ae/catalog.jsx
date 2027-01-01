orionRun(function () {
    var out = [];
    for (var i = 0; i < app.effects.length; i++) {
        var e = app.effects[i];
        if (e.category === "_Obsolete" || e.displayName === "") continue;
        out.push({ name: e.displayName, match: e.matchName, category: e.category });
    }
    return { effects: out };
});
