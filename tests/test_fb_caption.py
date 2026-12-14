from autopilot.publishers.meta import fb_clean_caption


def test_strips_links_keeps_text():
    cap = "Hook\nCelu bitku smo odigrali na stolu: https://youtu.be/abc\nPitanje? 👇\n#istorija"
    assert fb_clean_caption(cap) == "Hook\nCelu bitku smo odigrali na stolu\nPitanje? 👇\n#istorija"


def test_drops_link_only_line():
    assert fb_clean_caption("A\nhttps://example.com/x\nB") == "A\nB"


def test_no_links_unchanged():
    assert fb_clean_caption("A\n\nB #x") == "A\n\nB #x"
