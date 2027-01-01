import json, os, re, shutil, subprocess, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agent"))
from orion_core import config
from orion_core.engine import Engine
from orion_core.llm import LLMRouter
from orion_core.memory import Store
from orion_sdk import Agent, AgentOptions, AgentDefinition, ScriptedProvider, GeminiProvider, ModelTurn, ToolCall, tool, BUILTIN
from orion_sdk.packs import motion_engine as me, art3d
from orion_sdk.packs.motion import MOTION_TOOLS
from orion_sdk.packs.art3d import ART3D_TOOLS
from orion_sdk.presets import create_atelier

W = lambda **a: {"tool_calls": [{"name": "Write", "args": a}]}
C = lambda _tool, **a: {"tool_calls": [{"name": _tool, "args": a}]}


def mk(script, **kw):
    kw.setdefault("cwd", tempfile.mkdtemp())
    kw.setdefault("permission_mode", "acceptEdits")
    return Agent(AgentOptions(provider=ScriptedProvider(script), **kw))


class LoopTests(unittest.TestCase):
    def test_tool_loop_and_events(self):
        a = mk([W(path="a.txt", content="hi"), C("Read", path="a.txt"), {"text": "done"}])
        r = a.run("make file")
        self.assertEqual((r["subtype"], r["turns"], r["text"]), ("success", 3, "done"))
        self.assertIn("hi", [e for e in r["events"] if e["type"] == "tool_result"][1]["output"])

    def test_max_turns_and_unknown_tool_and_missing_args(self):
        a = mk([C("Nope")] + [C("Read")] * 5, max_turns=3)
        r = a.run("x"); self.assertEqual(r["subtype"], "error_max_turns")
        outs = [e["output"] for e in r["events"] if e["type"] == "tool_result"]
        self.assertIn("unknown tool", outs[0]); self.assertIn("missing required", outs[1])

    def test_provider_error_is_reported_not_raised(self):
        class Boom(ScriptedProvider):
            def generate(self, *a, **k): raise RuntimeError("net down")
        r = Agent(AgentOptions(provider=Boom([]), cwd=tempfile.mkdtemp())).run("x")
        self.assertEqual(r["subtype"], "error"); self.assertIn("net down", r["text"])

    def test_custom_tool_decorator(self):
        @tool("Add", "add numbers", {"a": ("integer", "first"), "b": ("integer", "second")})
        def add(args, ctx): return str(args["a"] + args["b"])
        a = mk([C("Add", a=2, b=3), {"text": "ok"}], tools=BUILTIN + [add])
        self.assertIn("5", [e for e in a.run("x")["events"] if e["type"] == "tool_result"][0]["output"])

    def test_session_resume(self):
        d = tempfile.mkdtemp(); cwd = tempfile.mkdtemp()
        a = Agent(AgentOptions(provider=ScriptedProvider([{"text": "first"}]), cwd=cwd, session_dir=d, session_id="s1")); a.run("one")
        p2 = ScriptedProvider([{"text": "second"}])
        b = Agent(AgentOptions(provider=p2, cwd=cwd, session_dir=d, session_id="s1")); b.run("two")
        texts = [m.get("text") for m in p2.calls[0]["messages"]]
        self.assertEqual(texts[:3], ["one", "first", "two"])


class PermissionTests(unittest.TestCase):
    def test_default_mode_asks_and_denies_without_handler(self):
        a = mk([W(path="a.txt", content="x"), {"text": "k"}], permission_mode="default")
        self.assertIn("permission denied", [e for e in a.run("x")["events"] if e["type"] == "tool_result"][0]["output"])
        asked = []
        b = mk([W(path="a.txt", content="x"), {"text": "k"}], permission_mode="default", can_use_tool=lambda n, args: asked.append(n) or True)
        b.run("x"); self.assertEqual(asked, ["Write"]); self.assertTrue((b.ctx.cwd / "a.txt").exists())

    def test_handler_can_deny_with_reason(self):
        a = mk([W(path="a.txt", content="x"), {"text": "k"}], permission_mode="default", can_use_tool=lambda n, a: "user said no")
        self.assertIn("user said no", [e for e in a.run("x")["events"] if e["type"] == "tool_result"][0]["output"])

    def test_plan_mode_hides_write_tools(self):
        p = ScriptedProvider([{"text": "plan"}])
        Agent(AgentOptions(provider=p, cwd=tempfile.mkdtemp(), permission_mode="plan")).run("x")
        self.assertNotIn("Write", p.calls[0]["tools"]); self.assertNotIn("Bash", p.calls[0]["tools"]); self.assertIn("Read", p.calls[0]["tools"])

    def test_disallowed_and_allowed_lists(self):
        a = mk([W(path="a.txt", content="x"), {"text": "k"}], disallowed_tools=["Write"])
        self.assertNotIn("Write", a.o.provider.calls[0]["tools"] if a.o.provider.calls else ["x"]) 
        r = a.run("x"); self.assertIn("disallowed", [e for e in r["events"] if e["type"] == "tool_result"][0]["output"])

    def test_read_before_edit_and_unique_match(self):
        cwd = tempfile.mkdtemp(); (Path(cwd) / "f.txt").write_text("a a")
        a = mk([C("Edit", path="f.txt", old="a", new="b"), C("Read", path="f.txt"), C("Edit", path="f.txt", old="a", new="b"), C("Edit", path="f.txt", old="a", new="b", replace_all=True), {"text": "k"}], cwd=cwd)
        o = [e["output"] for e in a.run("x")["events"] if e["type"] == "tool_result"]
        self.assertIn("Read the file", o[0]); self.assertIn("matches 2", o[2]); self.assertIn("edited", o[3])
        self.assertEqual((Path(cwd) / "f.txt").read_text(), "b b")

    def test_bash_policy_and_path_escape(self):
        a = mk([C("Bash", command="rm -rf /"), C("Bash", command="python3 -c print(1)"), C("Bash", command="ls | cat"), W(path="../x.txt", content="x"), C("Bash", command="python3 --version"), {"text": "k"}], permission_mode="bypass")
        o = [e["output"] for e in a.run("x")["events"] if e["type"] == "tool_result"]
        self.assertIn("blocked by policy", o[0]); self.assertIn("blocked by policy", o[1]); self.assertIn("no shell", o[2]); self.assertIn("escapes workspace", o[3]); self.assertIn("exit=0", o[4])

    def test_hooks_deny_and_append(self):
        pre = lambda ev: {"decision": "deny", "reason": "no secrets"} if "secret" in ev["args"].get("content", "") else None
        post = lambda ev: {"append": "[hook note]"} if ev["name"] == "Write" else None
        a = mk([W(path="a.txt", content="my secret"), W(path="b.txt", content="fine"), {"text": "k"}], hooks={"PreToolUse": [pre], "PostToolUse": [post]})
        o = [e["output"] for e in a.run("x")["events"] if e["type"] == "tool_result"]
        self.assertIn("blocked by hook", o[0]); self.assertIn("[hook note]", o[1])


class AdvancedTests(unittest.TestCase):
    def test_subagent_task(self):
        script = [C("Task", agent="helper", prompt="do it"), {"text": "child done"}, {"text": "parent done"}]
        a = mk(script, agents={"helper": AgentDefinition("helps", "You help.", ["Read"])})
        r = a.run("x")
        self.assertEqual(r["text"], "parent done")
        self.assertIn("child done", [e for e in r["events"] if e["type"] == "tool_result"][0]["output"])
        self.assertTrue(any(e["type"] == "subagent" for e in r["events"]))
        self.assertIn("Task", a.o.provider.calls[0]["tools"]); self.assertNotIn("Task", a.o.provider.calls[1]["tools"])   # no recursion

    def test_compaction_keeps_pairs_valid(self):
        script = [W(path=f"f{i}.txt", content="x" * 700) for i in range(10)] + [{"text": "all done"}]
        a = mk(script, context_limit_chars=4000)
        r = a.run("write many files")
        comp = [e for e in r["events"] if e["type"] == "compaction"]
        self.assertTrue(comp and r["subtype"] == "success")
        self.assertIn("[Summary of earlier conversation]", a.messages[0]["text"])
        self.assertNotEqual(a.messages[1]["role"], "tool")
        ids = {c["id"] for m in a.messages if m["role"] == "assistant" for c in m.get("tool_calls", [])}
        self.assertTrue(all(r_["id"] in ids for m in a.messages if m["role"] == "tool" for r_ in m["results"]))

    def test_learning_writes_and_recalls_lessons(self):
        st = Store(os.path.join(tempfile.mkdtemp(), "m.db"))
        lesson = json.dumps([{"title": "Ease arrivals", "lesson": "Use easeOutBack for logo reveal motion"}])
        a = Agent(AgentOptions(provider=ScriptedProvider([{"text": "made the logo reveal"}, {"text": lesson}]), cwd=tempfile.mkdtemp(), memory=st, learn=True)); a.run("logo reveal motion")
        self.assertTrue(st.search("logo reveal motion", kinds=("lesson",)))
        p2 = ScriptedProvider([{"text": "ok"}])
        Agent(AgentOptions(provider=p2, cwd=tempfile.mkdtemp(), memory=st)).run("another logo reveal motion")
        self.assertIn("easeOutBack", p2.calls[0]["system"])

    def test_todo_and_skill_tools(self):
        from orion_core.skills import SkillsEngine
        sk = SkillsEngine(str(Path(__file__).resolve().parent.parent / ".orion" / "skills" / "domain_playbooks"))
        a = mk([C("TodoWrite", todos=[{"content": "x", "status": "pending"}]), C("Skill", name="motion-graphics-craft"), {"text": "k"}], skills=sk)
        r = a.run("x")
        self.assertTrue(any(e["type"] == "todos" for e in r["events"]))
        self.assertIn("Motion scene JSON", [e for e in r["events"] if e["type"] == "tool_result"][1]["output"])
        self.assertIn("motion-graphics-craft", a.o.provider.calls[0]["system"])


class GeminiProviderTests(unittest.TestCase):
    def test_function_calling_roundtrip_against_fake_server(self):
        seen = []
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); seen.append(body)
                if len(seen) == 1:
                    parts = [{"functionCall": {"name": "Write", "args": {"path": "g.txt", "content": "hello"}}, "thoughtSignature": "SIG123"}]
                else:
                    parts = [{"text": "finished"}]
                out = json.dumps({"candidates": [{"content": {"role": "model", "parts": parts}}], "usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 3}}).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
        srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            prov = GeminiProvider("k", model="m", base_url=f"http://127.0.0.1:{srv.server_address[1]}")
            a = Agent(AgentOptions(provider=prov, cwd=tempfile.mkdtemp(), permission_mode="acceptEdits")); r = a.run("write g")
        finally:
            srv.shutdown()
        self.assertEqual(r["text"], "finished"); self.assertEqual(r["usage"]["input"], 14)
        self.assertTrue((a.ctx.cwd / "g.txt").exists())
        decl = seen[0]["tools"][0]["functionDeclarations"]; self.assertIn("Write", [d["name"] for d in decl])
        second = seen[1]["contents"]
        self.assertEqual([c["role"] for c in second], ["user", "model", "user"])
        self.assertEqual(second[1]["parts"][0]["thoughtSignature"], "SIG123")                 # raw parts echoed back
        self.assertIn("functionResponse", second[2]["parts"][0])

    def test_to_contents_merges_roles(self):
        c = GeminiProvider.to_contents([{"role": "user", "text": "a"}, {"role": "user", "text": "b"}, {"role": "assistant", "text": "c", "tool_calls": []}])
        self.assertEqual([x["role"] for x in c], ["user", "model"]); self.assertEqual(len(c[0]["parts"]), 2)


class MotionTests(unittest.TestCase):
    SCENE = {"width": 180, "height": 320, "fps": 12, "duration": 1, "background": "#101020", "layers": [
        {"type": "circle", "x": 90, "y": 160, "r": 10, "color": "#ff5d8f", "anim": {"r": [[0, 10], [1, 60, "easeOutBack"]], "opacity": [[0, 0], [0.5, 1]]}},
        {"type": "text", "x": 90, "y": 40, "text": "HI!", "size": 4, "align": "center", "color": "#ffffff"}]}

    def test_validation(self):
        for bad in ({"width": 5}, {"duration": 99}, {"fps": 60, "duration": 30}, {"layers": [{"type": "blob"}]}, {"layers": [{"type": "rect", "anim": {"x": [[0, 1, "wobble"]]}}]}, {"background": "red"}):
            with self.assertRaises(ValueError): me.validate({**self.SCENE, **bad})

    def test_easing_and_sampling(self):
        l = {"anim": {"x": [[0, 0], [1, 100, "linear"]]}}
        self.assertAlmostEqual(me.sample(l, "x", .5, 0), 50); self.assertEqual(me.sample(l, "x", 5, 0), 100); self.assertEqual(me.sample({}, "y", 1, 7), 7)
        for e in me.EASE.values(): self.assertAlmostEqual(e(1.0), 1.0, places=3)

    def test_frame_changes_over_time_and_opacity_blends(self):
        s = me.validate(self.SCENE); a, b = me.render_frame(s, 0).bytes(), me.render_frame(s, 0.9).bytes()
        self.assertNotEqual(a, b)
        half = me.validate({"width": 20, "height": 20, "layers": [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20, "color": "#ffffff", "opacity": 0.5}], "background": "#000000"})
        self.assertAlmostEqual(me.render_frame(half, 0).rows[5][0], 128, delta=1)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg missing")
    def test_render_mp4_via_agent_tools(self):
        cwd = tempfile.mkdtemp(); (Path(cwd) / "s.json").write_text(json.dumps(self.SCENE))
        a = mk([C("MotionCheck", scene="s.json"), C("MotionFrame", scene="s.json", t=0.8, out="f.png"), C("MotionRender", scene="s.json", out="o.mp4", scale="360x640"), {"text": "ok"}],
               cwd=cwd, tools=BUILTIN + MOTION_TOOLS)
        o = [e["output"] for e in a.run("x")["events"] if e["type"] == "tool_result"]
        self.assertTrue(all("ERR" not in x and "invalid" not in x for x in o), o)
        pr = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "stream=width,height,nb_frames", "-of", "csv=p=0", str(Path(cwd) / "o.mp4")]).decode().strip()
        self.assertEqual(pr, "360,640,12"); self.assertTrue((Path(cwd) / "f.png").read_bytes().startswith(b"\x89PNG"))


class Art3DTests(unittest.TestCase):
    SPEC = {"duration": 4, "objects": [{"id": "hero", "type": "torus", "position": [0, 1, 0], "size": 2, "color": "#ffd166", "spin": [0, 1, 0]}, {"id": "floor", "type": "plane", "size": 20}]}

    def test_validation(self):
        for bad in ({"objects": []}, {"objects": [{"type": "teapot"}]}, {"objects": [{"id": "a", "type": "box"}, {"id": "a", "type": "box"}]}, {"camera": {"keys": []}}):
            with self.assertRaises(ValueError): art3d.validate({**self.SPEC, **bad})

    def test_outputs_are_syntactically_valid(self):
        spec = art3d.validate(self.SPEC); import ast
        ast.parse(art3d.blender_script(spec))
        html = art3d.threejs_html(spec); js = re.findall(r"<script>(.*?)</script>", html, re.S)[0]
        f = tempfile.mktemp(suffix=".js"); Path(f).write_text(js)
        if shutil.which("node"):
            self.assertEqual(subprocess.run(["node", "--check", f]).returncode, 0)
        self.assertIn("three.js/r128", html); self.assertIn("hero", html)

    def test_tools_through_agent(self):
        cwd = tempfile.mkdtemp(); (Path(cwd) / "spec.json").write_text(json.dumps(self.SPEC))
        a = mk([C("Scene3DHtml", spec="spec.json", out="s.html"), C("Scene3DBlender", spec="spec.json", out="b.py"), {"text": "ok"}], cwd=cwd, tools=BUILTIN + ART3D_TOOLS)
        o = [e["output"] for e in a.run("x")["events"] if e["type"] == "tool_result"]
        self.assertIn("Three.js preview", o[0]); self.assertIn("wrote b.py", o[1]); self.assertTrue((Path(cwd) / "b.py").exists())


class AtelierCoreTests(unittest.TestCase):
    def engine(self, script, **over):
        d = tempfile.mkdtemp(); cfg = config.load({"data_dir": d, "skills_dir": os.path.join(d, "skills"), "gemini_api_key": "", **over})
        shutil.copytree(str(Path(__file__).resolve().parent.parent / ".orion" / "skills" / "domain_playbooks"), cfg["skills_dir"], ignore=shutil.ignore_patterns("learned"))
        e = Engine(cfg, router=LLMRouter(cfg, [])); e.sdk_provider = ScriptedProvider(script); return e

    def test_run_emits_tool_events_and_artifacts(self):
        scene = json.dumps(MotionTests.SCENE)
        e = self.engine([W(path="s.json", content=scene), C("MotionRender", scene="s.json", out="out.mp4"), {"text": "Made a 1s motion clip."}, {"text": "[]"}])
        rid = e.start("make a logo reveal", "atelier"); r = e.wait(rid, 60)
        self.assertEqual(r["status"], "done", r["summary"])
        kinds = [x["kind"] for x in e.store.get_events(rid)]
        for k in ("tool_use", "tool_result", "assistant_text", "artifact"): self.assertIn(k, kinds)
        if shutil.which("ffmpeg"):
            self.assertIn("out.mp4", r["result"]["files"])
        self.assertIn("Made a 1s", r["summary"])

    def test_fails_clearly_without_model(self):
        d = tempfile.mkdtemp(); cfg = config.load({"data_dir": d, "skills_dir": os.path.join(d, "s"), "gemini_api_key": ""})
        e = Engine(cfg); r = e.wait(e.start("animate a logo", "atelier"), 30)
        self.assertEqual(r["status"], "failed")
        self.assertTrue(any("needs a Gemini API key" in str(x["data"]) for x in e.store.get_events(r["id"])))

    def test_approval_gate_for_exec_tools(self):
        import time
        e = self.engine([C("Bash", command="python3 --version"), {"text": "done"}, {"text": "[]"}], require_approval=True)
        rid = e.start("check python", "atelier")
        ev = None
        for _ in range(100):
            ev = next((x for x in e.store.get_events(rid) if x["kind"] == "approval_required"), None)
            if ev: break
            time.sleep(0.05)
        self.assertIsNotNone(ev); self.assertTrue(e.approve(rid, ev["data"]["id"], True))
        self.assertEqual(e.wait(rid, 30)["status"], "done")


if __name__ == "__main__":
    unittest.main()
