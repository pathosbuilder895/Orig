"""original/features/topic_mask.py: the Stamatatos-style mask used by
validation/topic_mask/. Pure function; no scoring path calls it."""

import re

from original.features.topic_mask import is_kept, mask_topic_words


def test_function_words_and_punctuation_survive():
    assert mask_topic_words("It was the best of times; it was not.") == (
        "It was the xxxx of xxxxx; it was not."
    )


def test_case_length_and_digits_are_kept_as_shape():
    out = mask_topic_words("Paul wrote Romans in 57.")
    assert out == "Xxxx xxxxx Xxxxxx in 00."
    assert len(out) == len("Paul wrote Romans in 57.")


def test_whitespace_and_paragraphs_are_exact():
    text = "First line here.\n\n\tSecond  paragraph\nwraps."
    out = mask_topic_words(text)
    assert re.sub(r"\S", "", out) == re.sub(r"\S", "", text)
    assert out.count("\n\n") == 1


def test_contractions_of_kept_words():
    assert mask_topic_words("We'll see; don't go, it’s fine, can't stop.") == (
        "We'll xxx; don't xx, it’s xxxx, can't xxxx."
    )
    assert is_kept("won't") and is_kept("shouldn't") and is_kept("they're")
    assert not is_kept("Paul's") and not is_kept("cat")


def test_non_latin_letters_are_masked():
    assert mask_topic_words("the δικαιόω verb") == "the xxxxxxx xxxx"


def test_empty_and_idempotent():
    assert mask_topic_words("") == ""
    once = mask_topic_words("The Epistle of James was disputed.")
    assert mask_topic_words(once) == once
