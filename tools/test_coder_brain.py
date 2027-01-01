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
    test_schema_valid()
    test_predict_and_advise_en_ar()
    test_find_knowledge()
    test_unseen_accuracy_floor()
    test_omni_tools_wiring()
    print("ALL ORION CODER TESTS PASSED")
