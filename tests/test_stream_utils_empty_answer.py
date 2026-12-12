from lc_agent.server import stream_utils


def test_visible_answer_plain_text():
    assert stream_utils.has_visible_answer(["这是最终回答"]) is True


def test_thinking_only_is_not_visible_answer():
    parts = [
        "<!--THINK_START-->",
        "The user is asking a question...",
        "<!--THINK_END-->",
        "\n<!--HTTP:0-->\n",
    ]
    assert stream_utils.has_visible_answer(parts) is False


def test_thinking_plus_answer_is_visible_answer():
    parts = ["<!--THINK_START-->内部推理<!--THINK_END-->最终回答"]
    assert stream_utils.has_visible_answer(parts) is True


def test_unclosed_thinking_block_is_not_visible_answer():
    parts = ["<!--THINK_START-->思考到一半流就断了"]
    assert stream_utils.has_visible_answer(parts) is False


def test_only_ui_markers_is_not_visible_answer():
    parts = ["\n<!--TOOL:0-->\n", "\n<!--HTTP:0-->\n", "  \n"]
    assert stream_utils.has_visible_answer(parts) is False


def test_answer_after_tool_marker_is_visible_answer():
    parts = ["<!--THINK_START-->想<!--THINK_END-->", "\n<!--TOOL:0-->\n", "回答"]
    assert stream_utils.has_visible_answer(parts) is True


def test_empty_parts_is_not_visible_answer():
    assert stream_utils.has_visible_answer([]) is False
