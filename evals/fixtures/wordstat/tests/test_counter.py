from wordstat import tokenize, word_frequency


def test_tokenize_lowercases_and_strips_punctuation():
    assert tokenize("Hello, world! HELLO.") == ["hello", "world", "hello"]


def test_word_frequency_counts():
    assert word_frequency("a b a") == [("a", 2), ("b", 1)]
