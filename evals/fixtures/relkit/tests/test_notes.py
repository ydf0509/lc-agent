from relkit import render_notes


def test_render():
    assert render_notes(["a", "b"]) == "- a\n- b"
