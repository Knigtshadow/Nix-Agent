from brain_gate import p_value, verdict


def marks(right: int, total: int = 40) -> dict:
    return {f"brief {i}": {"job": i < right, "kind": True} for i in range(total)}


def test_p_value():
    assert p_value(0, 0) == 1.0
    assert p_value(5, 5) == 1.0
    assert abs(p_value(8, 0) - 2 / 256) < 1e-12


def test_promotes_a_clear_gain_only():
    assert verdict(marks(20), marks(30))["promote"]
    assert not verdict(marks(20), marks(23))["promote"]
    assert verdict(marks(30), marks(20))["worse_heads"] == ["job"]
