// shared by every Orion script: ARGS is set above this text. ExtendScript has no JSON in old hosts.
function orionWrite(value) {
    var file = new File(ARGS.result);
    file.encoding = "UTF-8";
    file.open("w");
    file.write(orionJson(value));
    file.close();
}
function orionJson(v) {
    if (v === null || v === undefined) return "null";
    if (typeof v === "number") return isFinite(v) ? String(v) : "null";
    if (typeof v === "boolean") return String(v);
    if (typeof v === "string") {
        return '"' + v.replace(/\\/g, "\\\\").replace(/"/g, '\\"').replace(/\n/g, "\\n").replace(/\r/g, "\\r").replace(/\t/g, "\\t").replace(/[\x00-\x1f]/g, "") + '"';
    }
    var parts = [], i, k;
    if (v instanceof Array) {
        for (i = 0; i < v.length; i++) parts.push(orionJson(v[i]));
        return "[" + parts.join(",") + "]";
    }
    for (k in v) if (v.hasOwnProperty(k)) parts.push(orionJson(String(k)) + ":" + orionJson(v[k]));
    return "{" + parts.join(",") + "}";
}
function orionRun(job) {
    app.beginSuppressDialogs();
    try { orionWrite(job()); }
    catch (e) { orionWrite({ error: e.toString() + " (line " + e.line + ")" }); }
    app.endSuppressDialogs(false);
    if (app.project) app.project.close(CloseOptions.DO_NOT_SAVE_CHANGES);
    app.quit();
}
