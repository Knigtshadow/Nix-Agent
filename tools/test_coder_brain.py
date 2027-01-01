"""Unit tests for Orion Coder (tools/coder_brain.py & tools/coder_brain_schema.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coder_brain as brain
import coder_brain_schema as schema


def test_schema_valid():
    assert schema.check() == []


def test_predict_and_advise_en_ar():
    p_en = brain.predict("fix a bug in python safetensors loader")
    assert p_en["job"][0][0] == "fix_bug"
    p_ar = brain.predict("اصلح خطأ في كود بايثون")
    assert p_ar["job"][0][0] == "fix_bug"
    adv = brain.advise("refactor monolithic module and map dependency nodes")
    assert "Orion Coder: engineering plan" in adv
    assert "Dependency-Node Protocol" in adv


def test_find_knowledge():
    res = brain.find("dependency node")
    assert "Dependency-Node" in res


def test_unseen_accuracy_floor():
    scores = brain.test()
    assert scores["briefs"] >= 10
    assert scores["job"] >= 0.8
    assert scores["kind"] >= 0.75


def test_training_is_judged_and_checksummed():
    """In a folder of its own: the installed model is never touched."""
    import shutil
    import tempfile
    from unittest import mock

    live = brain.digest(brain.MODEL)
    with tempfile.TemporaryDirectory() as box:
        box = Path(box)
        for name in brain.TRAINING:
            shutil.copy(schema.FOLDER / f"{name}.json", box)
        with mock.patch.object(schema, "FOLDER", box), mock.patch.object(brain, "MODEL", box / "model.npz"), \
                mock.patch.object(brain, "MANIFEST", box / "manifest.json"), mock.patch.object(brain, "LEARNED", box / "learned.jsonl"), \
                mock.patch.object(brain, "_loaded", None):
            first = brain.train()
            assert first["saved"] and not first["compared"] and first["watched"] >= 20
            assert brain.manifest()["model.npz"] == brain.digest(brain.MODEL)
            kept, real = brain.MODEL.read_bytes(), brain.fit
            with mock.patch.object(brain, "fit", lambda rows: real(rows, rounds=0)):   # a model that learned nothing
                worse = brain.train()
            assert worse["compared"] and not worse["saved"] and brain.MODEL.read_bytes() == kept
            brain._loaded = None
            assert brain._model()
            brain.MODEL.write_bytes(kept + b" ")   # still opens, but is not the file that was saved
            brain._loaded = None
            assert brain._model() is None
    assert brain.digest(brain.MODEL) == live


def test_quiet_when_it_is_not_about_code():
    import omni_tools

    for text in ("good morning, how was your weekend?", "اعملي كيكة شوكولاتة", "what should I wear to a wedding", ""):
        assert brain.advise(text) == "", text
        assert "nothing for that" in omni_tools.run("coder_brain", {"brief": text or "good morning"}, Path(".").resolve(), None)
    for text in ("my python script crashes with a KeyError", "السيرفر بيرجع ايرور ٥٠٠", "write unit tests for the parser"):
        assert "engineering plan" in brain.advise(text), text


def test_unknown_stack_is_said():
    from unittest import mock

    flat = {h: [(x, 1 / len(v)) for x in v] for h, v in brain.HEADS.items()}
    with mock.patch.object(brain, "predict", lambda text: flat):
        assert "not clear from the message" in brain.advise("fix the crash in the python parser")


def test_gate_belongs_to_one_reader():
    from unittest import mock

    assert brain._gate() is not None
    with mock.patch.object(brain, "manifest", lambda: {"reader.onnx": "another"}):
        assert brain._gate() is None
    assert brain._gate() is not None


def test_judging_briefs_are_fresh_and_apart():
    rows = brain.examples()
    judge = [r for r in rows if brain.watched(r)]
    assert len(judge) >= 100 and all(r.get("fresh") for r in judge)
    exam = {b["text"] for b in schema.load("briefs_test")["briefs"]}
    assert not exam & {r["text"] for r in rows}


def test_omni_tools_wiring():
    import omni_tools

    assert "coder_brain" in omni_tools.LOOKS
    assert "coder_brain" not in omni_tools.CHANGES
    assert "coder_learn" in omni_tools.CHANGES
    names = {s["function"]["name"] for s in omni_tools.schemas()}
    assert "coder_brain" in names and "coder_learn" in names
    out = omni_tools.run("coder_brain", {"find": "dependency"}, Path(".").resolve(), None)
    assert "Dependency-Node" in out


if __name__ == "__main__":
    for name, test in [(k, v) for k, v in globals().items() if k.startswith("test_") and callable(v)]:   # all of them: a list by hand forgets
        test()
        print("ok  ", name)
    print("ALL ORION CODER TESTS PASSED")
