from brief_questions import lines, plan


def test_a_bare_request_asks_what_it_is_about_and_where_it_goes():
    ask, assume = plan("make me a cool video")
    assert len(ask) == 2 and "about" in ask[0] and "Where" in ask[1]
    assert any("15" in a for a in assume)


def test_said_facts_are_not_asked_again():
    ask, assume = plan("a 30 second instagram reel for our coffee shop opening, use our logo", seconds=30)
    assert ask == []
    assert not any("seconds" in a for a in assume)
    assert any("9:16" in a for a in assume)


def test_never_more_than_two_questions():
    assert len(plan("make an ad")[0]) == 2


def test_arabic_gets_arabic_questions():
    ask, _ = plan("اعملي فيديو حلو")
    assert ask and all(any("؀" <= c <= "ۿ" for c in q) for q in ask)


def test_lines_are_empty_when_nothing_is_missing_or_assumed():
    assert lines("a vertical 20 second reel for our gym with music and voice over, our logo attached", seconds=20, framed=True) == ""
