from original import near_copies as nc

A = (
    "The summer I turned nine my grandmother taught me to bake bread in her "
    "small kitchen. We woke before the sun and measured flour by the handful."
)
B = (
    "Whales travel thousands of miles each year to find warm water. Scientists "
    "follow them with small radio tags and listen for their songs at night."
)


def test_same_words_with_new_marks_and_spacing_are_the_same_paper():
    assert nc.containment(A, A.upper().replace(" ", "  ").replace(".", "!")) == 1.0
    assert nc.containment("I don't know why", "I don\u2019t know why") == 1.0


def test_half_a_draft_is_the_same_paper_as_the_final():
    assert nc.containment(A, A + " " + B) == 1.0


def test_different_papers_are_below_the_ask_line():
    assert nc.containment(A, B) < nc.ASK_TEACHER


def test_one_changed_word_stays_above_the_same_paper_line():
    assert nc.containment(A, A.replace("small", "tiny")) >= nc.SAME_PAPER


def test_empty_and_very_short_text():
    assert nc.containment("", A) == 0.0
    assert nc.containment("", "") == 0.0
    assert nc.containment("Two words", "two words.") == 1.0


def test_closest_names_the_most_similar_paper():
    assert nc.closest(A, [B, A]) == (1, 1.0)
    assert nc.closest(A, []) is None
