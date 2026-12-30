"""Video-learning tools: measure (ffmpeg), understand (Gemini native video input), remember (hybrid memory), compare (critique loop)."""
from __future__ import annotations
import json, tempfile
from pathlib import Path
from ..tools import Tool, ToolError
from .. import media

S = "string"
UNDERSTAND_SCHEMA = ('Analyse this short video as a senior editor. Reply ONLY JSON: {"hook":{"type":str,"description":str},"concept":str,"shot_style":[str],"camera_moves":[str],'
                     '"text_style":str,"colour_palette":[str],"audio":{"music":str,"sfx":str,"voice":str},"emotion":str,"why_it_works":str,"reusable_rules":[str]}')


def _path(a, ctx, key="path"):
    p = ctx.path(a[key])
    if not p.is_file():
        raise ToolError(f"no such video: {a[key]}")
    return str(p)


def _media_provider(ctx):
    p = ctx.agent.o.provider
    while hasattr(p, "providers") and not hasattr(p, "generate_media"):
        p = next((x for x in p.providers if hasattr(x, "generate_media")), p.providers[0])
    return p if hasattr(p, "generate_media") else None


def _understand(ctx, path: str, prompt: str) -> str:
    prov = _media_provider(ctx)
    if not prov:
        raise ToolError("the configured model cannot take video input (needs Gemini)")
    with tempfile.TemporaryDirectory() as d:
        proxy = media.proxy_for_inline(path, str(Path(d) / "proxy.mp4"))
        return prov.generate_media(prompt, Path(proxy).read_bytes(), "video/mp4")


def _probe(a, ctx):
    try:
        return json.dumps(media.visual_dna(_path(a, ctx)), indent=1)
    except RuntimeError as e:
        raise ToolError(str(e))


def _understand_tool(a, ctx):
    try:
        return _understand(ctx, _path(a, ctx), a.get("question") or "Describe the hook, pacing, shots, text, colour and audio, and why this works.")
    except RuntimeError as e:
        raise ToolError(str(e))


def _learn(a, ctx):
    mem = ctx.agent.o.memory
    if not mem:
        raise ToolError("memory is not enabled")
    path = _path(a, ctx)
    try:
        dna = {"measured": media.visual_dna(path)}
    except RuntimeError as e:
        raise ToolError(str(e))
    note = a.get("note") or Path(path).name; semantic = None
    if _media_provider(ctx):
        try:
            from orion_core.llm import extract_json
            semantic = extract_json(_understand(ctx, path, UNDERSTAND_SCHEMA)); dna["semantic"] = semantic
        except Exception as e:
            dna["semantic_error"] = str(e)[:160]
    m = dna["measured"]
    body = (f"{note}: {m['duration']}s {m['aspect']}, avg shot {m['avg_shot_sec']}s ({m['pace']}), {m['cuts_per_sec']} cuts/s, hook cut<=2s: {m['hook_cut_within_2s']}, lufs {m['lufs']}."
            + (f" Hook: {semantic.get('hook', {}).get('type')}. Why it works: {semantic.get('why_it_works', '')} Rules: {'; '.join(semantic.get('reusable_rules', [])[:5])}" if isinstance(semantic, dict) else " (semantic analysis unavailable: measured only)"))
    mid = mem.remember("visual_dna", note, body, ["visual", m["pace"], m["aspect"]], dna)
    return f"learned reference #{mid}: {body[:600]}"


def _recall(a, ctx):
    mem = ctx.agent.o.memory
    if not mem:
        raise ToolError("memory is not enabled")
    rows = mem.search(a["query"], kinds=("visual_dna",), limit=int(a.get("limit", 3)))
    ctx.agent.used_memory_ids.extend(r["id"] for r in rows)
    return "\n".join(f"#{r['id']} {r['title']}: {r['body'][:500]}" for r in rows) or "(no learned references match)"


def _compare(a, ctx):
    mem = ctx.agent.o.memory
    if not mem:
        raise ToolError("memory is not enabled")
    rows = mem.search(a["reference_query"], kinds=("visual_dna",), limit=1)
    if not rows:
        raise ToolError("no learned reference matches that query; use LearnFromVideo first")
    ctx.agent.used_memory_ids.append(rows[0]["id"])
    try:
        draft = media.visual_dna(_path(a, ctx, "draft"))
    except RuntimeError as e:
        raise ToolError(str(e))
    res = media.compare_dna(draft, rows[0]["data"]["measured"])
    return f"reference #{rows[0]['id']} {rows[0]['title']}\nmatch score: {res['score']}/100\n" + "\n".join("- " + d for d in res["diffs"])


VIDEO_TOOLS = [
    Tool("VideoProbe", "Measure a video with ffmpeg: duration, resolution, shot cuts, pacing, loudness, silence (no model, exact numbers).", {"type": "object", "properties": {"path": {"type": S, "description": "video file"}}, "required": ["path"]}, _probe),
    Tool("VideoUnderstand", "Ask Gemini to watch the video (native video+audio understanding) and answer a question about it.", {"type": "object", "properties": {"path": {"type": S, "description": "video file"}, "question": {"type": S, "description": "what to analyse"}}, "required": ["path"]}, _understand_tool),
    Tool("LearnFromVideo", "Study a reference video: measure it, have Gemini explain why it works, and save the 'visual DNA' to long-term memory.", {"type": "object", "properties": {"path": {"type": S, "description": "video file"}, "note": {"type": S, "description": "short name/source note"}}, "required": ["path"]}, _learn, "write", False),
    Tool("RecallStyles", "Search learned reference videos (visual DNA) by meaning, e.g. 'fast energetic product reveal'.", {"type": "object", "properties": {"query": {"type": S, "description": "style/idea"}, "limit": {"type": "integer", "description": "max results"}}, "required": ["query"]}, _recall),
    Tool("CompareToReference", "Critique a draft video against a learned reference using measured pacing/format/loudness; returns a score and concrete fixes.", {"type": "object", "properties": {"draft": {"type": S, "description": "draft video"}, "reference_query": {"type": S, "description": "which learned reference to compare against"}}, "required": ["draft", "reference_query"]}, _compare),
]
