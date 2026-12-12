from wordstat import tokenize, word_frequency


def test_lowercase_and_punctuation():
    assert tokenize("Hello, world! HELLO.") == ["hello", "world", "hello"]


def test_punctuation_only_fragments_dropped():
    assert tokenize("wait -- what ?!") == ["wait", "what"]


def test_inner_apostrophe_and_hyphen_kept():
    assert tokenize("Don't stop the well-known show.") == ["don't", "stop", "the", "well-known", "show"]


def test_surrounding_quotes_removed():
    assert tokenize('"quoted" (parens) [brackets]') == ["quoted", "parens", "brackets"]


def test_numbers_are_words():
    assert tokenize("In 2024, 3 cats.") == ["in", "2024", "3", "cats"]


def test_frequency_order_ties_alphabetical():
    text = "pear apple pear banana apple cherry"
    assert word_frequency(text) == [("apple", 2), ("pear", 2), ("banana", 1), ("cherry", 1)]


def test_frequency_top_n():
    assert word_frequency("b a b c a b", top_n=2) == [("b", 3), ("a", 2)]


def test_frequency_mixed_case_merged():
    assert word_frequency("The the THE end.") == [("the", 3), ("end", 1)]


def test_empty_text():
    assert word_frequency("") == []
    assert tokenize("  ...  ") == []
