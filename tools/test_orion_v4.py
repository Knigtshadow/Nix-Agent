import json, os, shutil, sqlite3, subprocess, sys, tempfile, threading, time, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agent"))
from orion_core import config, evals
from orion_core.engine import Engine
from orion_core.llm import LLMRouter
from orion_core.memory import Store
from orion_core.agents import creative
from orion_sdk import Agent, AgentOptions, AgentDefinition, ScriptedProvider, FallbackProvider, GeminiProvider, BUILTIN
from orion_sdk import media
from orion_sdk.packs.video import VIDEO_TOOLS
from orion_sdk.legacy import LEGACY_TOOLS

C = lambda _tool, **a: {"tool_calls": [{"name": _tool, "args": a}]}
FF = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def make_video(path, cuts=3, seg=1.0, size="360x640"):
    """`cuts` hard-cut colour segments of `seg` seconds each, with a quiet sine tone."""
    colors = ["red", "blue", "green", "yellow", "purple", "orange"][:cuts]
    cmd = ["ffmpeg", "-y", "-v", "error"]
    for c in colors:
        cmd += ["-f", "lavfi", "-i", f"color=c={c}:s={size}:d={seg}:r=24"]
    cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seg * cuts}"]
    graph = "".join(f"[{i}:v]" for i in range(cuts)) + f"concat=n={cuts}:v=1:a=0[v]"
    cmd += ["-filter_complex", graph, "-map", "[v]", "-map", f"{cuts}:a", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)]
    subprocess.run(cmd, check=True)


class MemoryV2(unittest.TestCase):
    def test_hybrid_retrieval_feedback_and_reindex(self):
        st = Store(os.path.join(tempfile.mkdtemp(), "m.db"))
        a = st.remember("visual_dna", "neon logo reveal", "fast bounce easing on glowing logo text", ["reel"])
        b = st.remember("visual_dna", "calm landscape", "slow pan across hills at sunset", ["reel"])
        top = st.search("bouncy glowing logo intro", limit=2)
        self.assertEqual(top[0]["id"], a)
        st.feedback(b, 5)
        self.assertGreater(st.search("pan hills", limit=1)[0]["utility"], 0)
        self.assertEqual(st.reindex(), 0)
        self.assertFalse(st.search("zzzz qqqq", kinds=("failure",)))

    def test_old_database_is_migrated(self):
        p = os.path.join(tempfile.mkdtemp(), "old.db"); c = sqlite3.connect(p)
        c.execute("CREATE TABLE memory(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, title TEXT, body TEXT, tags TEXT, data TEXT, ts REAL, hits INTEGER DEFAULT 0)")
        c.execute("INSERT INTO memory(kind,title,body,tags,data,ts) VALUES('episode','old run','built a todo api','','{}',1)"); c.commit(); c.close()
        st = Store(p); self.assertEqual(st.reindex(), 1)
        self.assertTrue(st.search("todo api"))


@unittest.skipUnless(FF, "ffmpeg missing")
class MediaTests(unittest.TestCase):
    def test_visual_dna_measures_cuts_and_format(self):
        d = Path(tempfile.mkdtemp()); make_video(d / "v.mp4", cuts=4, seg=0.8)
        dna = media.visual_dna(str(d / "v.mp4"))
        self.assertEqual(dna["aspect"], "9:16"); self.assertAlmostEqual(dna["duration"], 3.2, delta=0.3)
        self.assertEqual(dna["shots"], 4); self.assertTrue(dna["hook_cut_within_2s"]); self.assertEqual(dna["pace"], "hype")
        self.assertIsNotNone(dna["lufs"])

    def test_compare_flags_pacing_and_hook(self):
        d = Path(tempfile.mkdtemp()); make_video(d / "fast.mp4", cuts=6, seg=0.5); make_video(d / "slow.mp4", cuts=2, seg=3.0)
        ref, draft = media.visual_dna(str(d / "fast.mp4")), media.visual_dna(str(d / "slow.mp4"))
        res = media.compare_dna(draft, ref); self.assertLess(res["score"], 80); self.assertTrue(any("Pacing" in x for x in res["diffs"]))
        self.assertGreater(media.compare_dna(ref, ref)["score"], 99)

    def test_proxy_is_small_and_playable(self):
        d = Path(tempfile.mkdtemp()); make_video(d / "v.mp4"); out = media.proxy_for_inline(str(d / "v.mp4"), str(d / "p.mp4"))
        self.assertLess(Path(out).stat().st_size, 14_000_000); self.assertEqual(media.probe(out)["width"], 480)

    def test_learn_recall_compare_through_agent(self):
        d = tempfile.mkdtemp(); make_video(Path(d) / "ref.mp4", cuts=5, seg=0.6); make_video(Path(d) / "draft.mp4", cuts=2, seg=2.5)
        st = Store(os.path.join(d, "m.db"))
        class MediaScripted(ScriptedProvider):
            seen = None
            def generate_media(self, prompt, data, mime, system=""):
                MediaScripted.seen = (mime, len(data)); return json.dumps({"hook": {"type": "pattern-interrupt", "description": "flash cut"}, "why_it_works": "constant motion", "reusable_rules": ["cut every 0.6s"]})
        prov = MediaScripted([C("LearnFromVideo", path="ref.mp4", note="fast colour reel"), C("RecallStyles", query="fast energetic reel"), C("CompareToReference", draft="draft.mp4", reference_query="fast colour reel"), {"text": "done"}])
        a = Agent(AgentOptions(provider=prov, cwd=d, memory=st, tools=BUILTIN + VIDEO_TOOLS, permission_mode="acceptEdits"))
        out = [e["output"] for e in a.run("study then critique")["events"] if e["type"] == "tool_result"]
        self.assertIn("learned reference", out[0]); self.assertIn("pattern-interrupt", out[0]); self.assertEqual(MediaScripted.seen[0], "video/mp4")
        self.assertIn("fast colour reel", out[1]); self.assertIn("match score", out[2]); self.assertIn("Pacing", out[2])
        self.assertTrue(a.used_memory_ids)
        row = st.search("fast colour reel", kinds=("visual_dna",))[0]; self.assertIn("semantic", row["data"]); self.assertIn("measured", row["data"])

    def test_learn_without_video_model_stores_measured_only(self):
        d = tempfile.mkdtemp(); make_video(Path(d) / "r.mp4"); st = Store(os.path.join(d, "m.db"))
        a = Agent(AgentOptions(provider=ScriptedProvider([C("LearnFromVideo", path="r.mp4"), {"text": "ok"}]), cwd=d, memory=st, tools=BUILTIN + VIDEO_TOOLS, permission_mode="acceptEdits"))
        o = [e["output"] for e in a.run("x")["events"] if e["type"] == "tool_result"][0]; self.assertIn("measured only", o)


class ProviderTests(unittest.TestCase):
    def test_generate_media_request_shape(self):
        seen = []
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self):
                seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                out = json.dumps({"candidates": [{"content": {"parts": [{"text": "watched"}]}}]}).encode()
                self.send_response(200); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
        srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            r = GeminiProvider("k", model="m", base_url=f"http://127.0.0.1:{srv.server_address[1]}").generate_media("what happens?", b"\x00\x01video", "video/mp4")
        finally:
            srv.shutdown()
        self.assertEqual(r, "watched"); part = seen[0]["contents"][0]["parts"][0]["inlineData"]
        self.assertEqual(part["mimeType"], "video/mp4"); self.assertTrue(part["data"])

    def test_fallback_provider(self):
        class Bad(ScriptedProvider):
            def generate(self, *a, **k): raise RuntimeError("quota")
        r = Agent(AgentOptions(provider=FallbackProvider([Bad([]), ScriptedProvider([{"text": "from backup"}])]), cwd=tempfile.mkdtemp())).run("x")
        self.assertEqual(r["text"], "from backup")

    def test_fast_tier_subagent_uses_fast_provider(self):
        smart = ScriptedProvider([C("Task", agent="h", prompt="go"), {"text": "parent done"}]); fast = ScriptedProvider([{"text": "child via fast"}])
        a = Agent(AgentOptions(provider=smart, fast_provider=fast, cwd=tempfile.mkdtemp(), agents={"h": AgentDefinition("d", "p", ["Read"], tier="fast")}))
        r = a.run("x")
        self.assertEqual((len(smart.calls), len(fast.calls)), (2, 1)); self.assertIn("child via fast", [e for e in r["events"] if e["type"] == "tool_result"][0]["output"])


class DurabilityTests(unittest.TestCase):
    def engine(self, script):
        d = tempfile.mkdtemp(); cfg = config.load({"data_dir": d, "skills_dir": os.path.join(d, "s"), "gemini_api_key": ""})
        e = Engine(cfg, router=LLMRouter(cfg, [])); e.sdk_provider = ScriptedProvider(script); return e

    def test_events_are_scrubbed(self):
        e = self.engine([{"text": "key is AIza" + "x" * 35}, {"text": "[]"}])
        rid = e.start("say a key", "atelier"); e.wait(rid, 30)
        blob = json.dumps(e.store.get_events(rid)); self.assertNotIn("AIza", blob); self.assertIn("REDACTED", blob)

    def test_recover_and_resume_continue_the_session(self):
        e = self.engine([{"text": "first pass"}, {"text": "[]"}, {"text": "finished after resume"}, {"text": "[]"}])
        rid = e.start("make something", "atelier"); e.wait(rid, 30)
        e.store.update_run(rid, status="running")                       # simulate a crash mid-run
        self.assertEqual(e.recover(), [rid]); self.assertEqual(e.store.get_run(rid)["status"], "interrupted")
        self.assertTrue(e.resume(rid)); r = e.wait(rid, 30)
        self.assertEqual(r["status"], "done"); self.assertIn("finished after resume", r["summary"])
        second = e.sdk_provider.calls[2]["messages"]; self.assertEqual(second[0]["text"], "make something")           # earlier conversation preserved
        self.assertFalse(e.resume("r_deadbeef"))

    def test_outcome_feedback_reinforces_used_memories(self):
        e = self.engine([C("RecallStyles", query="neon logo"), {"text": "used it"}, {"text": "[]"}])
        mid = e.store.remember("visual_dna", "neon logo reveal", "fast bounce", ["reel"], {"measured": {}})
        rid = e.start("make a neon logo reveal", "atelier"); e.wait(rid, 30)
        self.assertIn(mid, e.store.get_run(rid)["result"]["results"]["used_memory"])
        before = e.store.search("neon logo", kinds=("visual_dna",))[0]["utility"]
        self.assertEqual(e.record_outcome(rid, 0.8, {"retention": 0.71})["reinforced"], 1)
        self.assertGreater(e.store.search("neon logo", kinds=("visual_dna",))[0]["utility"], before)
        self.assertTrue(e.store.usage_summary())

    @unittest.skipUnless(FF, "ffmpeg missing")
    def test_eval_harness_grades_a_run(self):
        scene = json.dumps({"width": 270, "height": 480, "fps": 12, "duration": 2, "background": "#000010", "layers": [{"type": "text", "x": 135, "y": 200, "text": "ORION", "size": 8, "align": "center", "color": "#fff"}]})
        e = self.engine([{"tool_calls": [{"name": "Write", "args": {"path": "s.json", "content": scene}}]}, C("MotionRender", scene="s.json", out="out.mp4", scale="1080x1920"), {"text": "done"}])
        rep = evals.run_all(e, [evals.DEFAULT_TASKS[0]], timeout=60)
        self.assertEqual((rep["total"], rep["passed"]), (1, 1), rep)
        bad = self.engine([{"text": "I did nothing"}]); rep2 = evals.run_all(bad, [evals.DEFAULT_TASKS[0]], timeout=60)
        self.assertEqual(rep2["passed"], 0)


@unittest.skipUnless(os.environ.get("ORION_LEGACY_PATH") and FF, "set ORION_LEGACY_PATH to run the legacy-bridge test")
class LegacyBridge(unittest.TestCase):
    def test_legacy_modules_work_as_tools(self):
        d = tempfile.mkdtemp(); make_video(Path(d) / "v.mp4", cuts=3, seg=1.0)
        plan = creative.offline_plan("robot", {"format": "reel", "style": "hype", "duration": 12}); (Path(d) / "plan.json").write_text(json.dumps(plan))
        a = Agent(AgentOptions(provider=ScriptedProvider([C("LegacyCreativeQA", plan="plan.json", preset="ektifa"), C("LegacyDecomposeVideo", path="v.mp4"), {"text": "ok"}]),
                               cwd=d, tools=BUILTIN + LEGACY_TOOLS, permission_mode="acceptEdits"))
        o = [e["output"] for e in a.run("x")["events"] if e["type"] == "tool_result"]
        self.assertIn("passed=", o[0]); self.assertNotIn("could not import", o[1]); self.assertTrue(o[1].strip().startswith("{"), o[1][:300])


if __name__ == "__main__":
    unittest.main()
