"""The answer key: what each of the 90 compared habits should catch.

Written by reading the two papers, before the counters were run on them.
Kinds of answer:

* ``places``: every spot the habit should catch, as ``"sentence: words"``.
  ``?`` marks a spot good readers could argue about: catching it or not is
  fine. An empty list means the paper has none, so anything caught is wrong.
* ``number``: a value that can be worked out by hand from the papers.
* ``higher``: the habit is about the whole paper and has no single right
  number, so the key only says which paper should read higher. A coin toss
  passes this half the time, so it is a weak check.

``trap`` lists look-alikes planted on purpose.
"""

PAPERS = {
    "a": "Keep Our Garden (chatty, typed with curly apostrophes)",
    "b": "The Value of a School Garden (formal, cites sources)",
}

ORDER_A = ["6: First", "13: Next", "18: Then", "34: Finally"]
CAUSE_A = ["25: so", "33: So", "34: because"]
CONTRAST_A = ["8: But", "16: But", "23: but", "31: But"]
ADD_A = ["21: Also", "?30: too"]
ORDER_B = ["21: In conclusion"]
CAUSE_B = ["9: Therefore", "22: because"]
CONTRAST_B = ["8: However", "16: Although", "20: but"]
ADD_B = ["10: also", "18: Moreover"]

LINK_TRAPS = ["9: so", "3: second"]

PLACES = {
    "passive_voice_ratio": {
        "a": [],
        "b": [
            "1: are treated", "2: be protected", "5: was led", "5: were written",
            "6: were found", "8: was not measured", "10: is rarely tested",
            "17: is covered", "22: are shared", "23: is needed",
        ],
        "trap": ["a9: was so tired"],
    },
    "modal_verb_ratio": {
        "a": ["4: should", "9: could", "19: Can", "20: can’t", "23: won’t", "28: won’t",
              "31: can", "32: can’t"],
        "b": ["2: should", "7: may", "12: must", "15: might", "?19: can", "22: should",
              "24: could"],
        "trap": ["a9: May", "b24: May"],
    },
    "discourse_marker_density": {
        "a": ADD_A + CONTRAST_A + CAUSE_A + ORDER_A,
        "b": ADD_B + CONTRAST_B + CAUSE_B + ORDER_B + ["?24: For example", "?14: In this way"],
        "trap": ["a9: so tired", "b3: second"],
        "once": True,
    },
    "additive_ratio": {"a": ADD_A, "b": ADD_B, "once": True},
    "adversative_ratio": {"a": CONTRAST_A, "b": CONTRAST_B, "once": True},
    "causal_ratio": {"a": CAUSE_A, "b": CAUSE_B, "trap": ["a9: so tired"], "once": True},
    "temporal_ratio": {"a": ORDER_A, "b": ORDER_B, "trap": ["b3: second"], "once": True},
    "transition_density": {
        "a": ORDER_A + ["21: Also"] + ["?" + x for x in CONTRAST_A + CAUSE_A] + ["?30: too"],
        "b": ["8: However", "9: Therefore", "14: In this way", "18: Moreover",
              "21: In conclusion", "24: For example", "?10: also", "?16: Although",
              "?20: but", "?22: because"],
        "trap": ["a9: so tired"],
    },
    "hedging_density": {
        "a": ["?4: I think", "15: Maybe", "?15: seem", "15: perhaps", "15: sort of",
              "?3: a little bit", "?9: could"],
        "b": ["3: Perhaps", "7: suggest", "7: may", "15: might", "?24: could"],
        "trap": ["a9: May", "b9: rather", "b16: about", "b24: May"],
    },
    "assertion_density": {"a": [], "b": ["20: certainly"], "trap": ["b12: must (a duty)"]},
    "epistemic_certainty_ratio": {"a": [], "b": ["20: certainly"], "trap": ["b12: must (a duty)"]},
    "claim_density": {
        "a": ["?4: I think"],
        "b": ["2: This paper argues", "7: These results suggest", "9: Therefore",
              "?21: In conclusion", "?19: argued"],
    },
    "question_ratio": {"a": ["1: *", "19: *", "24: *"], "b": []},
    "imperative_density": {"a": ["5: *", "26: *", "27: *", "33: *", "34: *"], "b": []},
    "first_person_ratio": {
        "a": ["2: I", "4: I", "4: our", "6: us", "7: We", "7: we", "7: we#2", "7: we#3", "9: my",
              "10: us", "10: we", "13: us", "14: my", "14: me", "17: me", "17: I", "18: we",
              "20: I", "22: we", "23: My", "30: I"],
        "b": [],
    },
    "appeal_to_authority_density": {
        "a": ["?29: Some people say"],
        "b": ["4: According to", "19: argued", "?2: argues", "?6: et al.", "?15: Rivera"],
        "trap": ["b7: suggest (results, not a person)"],
    },
    "source_integration_style": {"a": [], "b": ["4: *", "6: *", "15: *", "19: *"]},
    "counter_argument_ratio": {"a": ["8: *", "16: *", "31: *"], "b": ["8: *", "16: *", "?20: *"]},
    "semicolon_colon_rate": {"a": [], "b": ["3: ;", "11: ;"]},
    "parenthetical_rate": {
        "a": [],
        "b": ["17: (", "?4: (", "?6: (", "?15: (", "?19: ("],
    },
    "dash_rate": {"a": ["10: -", "10: -#2"], "b": []},
    "quote_rate": {"a": [], "b": ['19: "']},
    "contraction_rate": {
        "a": ["2: didn’t", "5: Don’t", "11: It’s", "12: It’s", "17: didn’t", "20: can’t",
              "23: won’t", "28: won’t", "32: can’t"],
        "b": [],
    },
    "sentence_initial_conjunction_rate": {
        "a": ["8: *", "16: *", "31: *", "33: *"],
        "b": [],
        "trap": ["b24: For example"],
    },
    "comma_splice_rate": {"a": ["29: *"], "b": []},
    "polysyndeton_ratio": {"a": ["7: *"], "b": []},
    "latinate_ratio": {
        "a": ["13: curious", "?23: vegetables"],
        "b": ["1: decoration", "1: serious", "3: attention", "3: nutrition", "7: concentration",
              "10: quality", "14: observation", "14: instrument", "16: objection",
              "16: expensive", "17: donations", "21: conclusion", "21: attention",
              "21: nutrition", "21: community", "23: improvements", "24: concentration",
              "24: concentration#2", "?13: temperature", "?14: laboratory", "?19: laboratory",
              "?16: reasonable", "?4: vocabulary", "?20: important", "?9: evidence",
              "?10: patience", "?4: science", "?9: complete", "?11: pressure"],
    },
    "nominalization_density": {
        "a": [],
        "b": ["1: decoration", "3: attention", "?3: nutrition", "7: concentration",
              "14: observation", "16: objection", "17: donations", "21: attention",
              "?21: nutrition", "23: improvements", "24: concentration", "24: concentration#2",
              "9: evidence", "10: patience", "?10: quality", "?21: community",
              "?21: conclusion", "?14: instrument", "?4: science"],
    },
}  # fmt: skip

# Values worked out by hand (``run.py`` does the arithmetic for "count:" ones
# from the hand-split sentences, not with the engine's own splitter).
NUMBERS = {
    "that_which_ratio": {
        "a": 1.0, "b": 1 / 3,
        "why": "A: 'that you grew', 'that made you', no which. B: 'that is rarely tested' "
        "against two whiches. Traps: 'so tired that', 'fixes that', 'do that'.",
    },
    "conclusion_strategy_score": {
        "a": 0.0, "b": 2 / 3,
        "why": "B sums up ('In conclusion') and points ahead ('Further research'): 2 of 3 moves.",
    },
    "theological_register_score": {"a": 0.0, "b": 0.0, "why": "No theology in either paper."},
    "abbreviation_tendency": {
        "a": 0.5, "b": None,
        "why": "A has no short forms (Dan is a boy, not Daniel). B's 'et al.' and 'For example' "
        "are arguable, so B is not judged.",
    },
    "article_omission_rate": {"a": 0.0, "b": 0.0, "why": "No a, an or the is missing."},
    "chiasmus_rate": {"a": 0.0, "b": 0.0, "why": "No mirrored sentences."},
    "error_topology_consistency": {
        "a": 0.5, "b": 0.5, 
        "why": "Needs two comma splices; A has one, B none: nothing to measure.",
    },
    "block_quote_rate": {"a": 0.0, "b": 0.0, "why": "No long quotations."},
    "ibid_usage_rate": {"a": 0.0, "b": 0.0, "why": "No ibid."},
    "source_loyalty_index": {
        "a": 0.5, "b": 0.5,
        "why": "B: Rivera, Chen, Rivera, Chen, so 2 of 4 go back to an author. A cites nobody.",
    },
    "signal_verb_entropy": {
        "a": 0.0, "b": 0.0, "why": "B has one citing verb (argued), so no variety. Weak check.",
    },
    "citation_density_cv": {
        "a": 0.0, "b": 0.935, "why": "B's five paragraphs hold 0, 2, 1, 1, 0 citations.",
    },
    "catastrophe_index": {
        "a": 0.0, "b": 0.0, "why": "By hand: every paragraph closes its point in both papers.",
    },
    "paraphrase_density": {
        "a": 0.0, "b": (100 / 290, 300 / 288),
        "why": "B: 'According to Rivera', or 3 with the two bracketed citations.",
    },
    "citation_style_consistency": {
        "a": 0.0, "b": (0.05, 1.0),
        "why": "B mixes (Name, year) with a bare page number, so anything above 0. A cites nobody.",
    },
    "citation_position_pref": {
        "a": 0.5, "b": (0.5, 1.0),
        "why": "B's brackets end their sentences, its names open them: middle or later. "
               "A has none (0.5).",
    },
    "signal_verb_assertiveness": {
        "a": 0.5, "b": (0.55, 1.0),
        "why": "'Chen argued' is stronger than the middle value. A has no citing verb (0.5).",
    },
    "list_marker_preference": {
        "a": 1.0, "b": 0.0, "why": "A counts its points off (First, Next, Finally); B does not.",
    },
}  # fmt: skip

# Whole-paper habits: which paper should read higher, decided when the papers
# were written. "ref" = not designed in; the direction comes from the
# independent calculation in validation/habit_accuracy/reference_*.py.
HIGHER = {
    "clause_depth_mean": ("b", "B nests clauses inside clauses; A's sentences are flat."),
    "noun_verb_ratio": ("b", "B names things; A says what people did."),
    "perplexity_proxy": ("b", "B's words are rarer (instrument, nutrition)."),
    "filler_hedge_cluster_rate": (
        "a",
        "A packs four hedges into one sentence; B spreads its four.",
    ),
    "arc_resolution_score": ("a", "A's last sentences get short; B's get long."),
    "clausulae_consistency": (
        "b",
        "Ends on an unstressed beat: 18 of B's 24 sentences, 22 of A's 34.",
    ),
    "pronoun_reference_density": ("a", "A leans on it, she, he, they, them; B repeats its nouns."),
    "adjective_rate": ("ref", ""),
    "adverb_rate": ("ref", ""),
    "sentence_opener_variety": ("a", "By hand: 7 kinds of opening word in A, 6 in B."),
    "function_word_ratio": ("ref", ""),
    "stop_word_ratio": ("ref", ""),
    "thematic_progression_score": ("ref", ""),
    "lexical_chain_density": ("ref", ""),
    "cohesion_device_ratio": ("ref", ""),
    "char_trigram_entropy": ("ref", ""),
    "punctuation_diversity": ("ref", ""),
    "pos_bigram_entropy": ("ref", ""),
    "pos_trigram_entropy": ("ref", ""),
    "subordination_ratio": ("ref", ""),
    "repetition_gap_entropy": ("ref", ""),
    "transition_predictability": ("ref", ""),
    "vocabulary_introduction_rate": ("ref", ""),
    "stress_entropy_unigram": ("ref", ""),
    "stress_entropy_bigram": ("ref", ""),
    "breath_group_variance": ("ref", ""),
    "structural_centrist_penalty": (
        "b",
        "By hand: 12 of B's 24 sentences signal a step, 8 of A's 34.",
    ),
    "semantic_field_dispersion": ("ref", ""),
    "semantic_field_concentration": ("ref", ""),
    "clausula_type_consistency": ("ref", ""),
    "clausula_shape_preference": ("ref", ""),
    "breath_group_regularity": ("ref", ""),
    "vowel_sonority_ratio": ("ref", ""),
    "metric_flatness_score": ("ref", ""),
}

# Under FEATURE_SET=3 these are worked out in 100-word windows or another unit,
# so only which paper reads higher is checked there, not the number.
OTHER_UNIT_V3 = {"type_token_ratio", "hapax_legomena_rate", "burstiness"}

# Habits with another formula under FEATURE_SET=3.
NUMBERS_V3 = {
    "source_loyalty_index": {
        "a": 0.5, "b": 1 / 3,
        "why": "B: Rivera, Chen, Rivera, Chen. Of the 6 pairs, 2 share a source. A cites nobody.",
    },
}  # fmt: skip

# Habits that mean something else under FEATURE_SET=3, so another paper is higher.
HIGHER_V3 = {
    # "Sentences ending on a beat" is the share of sentences whose last syllable
    # is stressed (approved 2026-12-24; today's counting reads how alike the
    # endings are, the entry in HIGHER). Marked by hand, sentence by sentence:
    # A, 34 sentences, ends on a beat in 15: yourSELF, STORE, outSIDE, PAGE,
    #   WORK, AIR, DULL, KNOW, SOUP, BOWLS, DAY, TOO, STREET, VOTE, TWO.
    #   Not: dusty, garden, it, listening, that, magic, curious, me, label,
    #   together, that, can't, people, Why, them, carrots, any, parking, can't
    #   (19: a small word, or a word stressed earlier). 15 / 34 = 0.44.
    # B, 24 sentences, ends on a beat in 10: misTAKE, SCHOOLS, YEAR, comPLETE,
    #   TIME, WAIT, ocCUR, OWN, TRUTH, MAY. Not: protected, nutrition,
    #   vocabulary, language, concentration, tested, observation, subjects,
    #   expensive, donations, cafeteria, community, building, winter (14).
    #   10 / 24 = 0.42.
    # A is higher, by a hair: one sentence read the other way in each paper
    # (14 / 34 = 0.41, 11 / 24 = 0.46) would turn it round.
    "sentence_opener_variety": (
        "b",
        # How soon first words repeat (today's counting reads kinds of opening).
        # A, 34 openings: I 4 times, It/It's 3, Last 3, But 3 = 6+3+3+3 = 15 matching
        # pairs of 34 x 33 / 2 = 561, 2.7%. B, 24 openings: The 3, These 2, In 2
        # = 3+1+1 = 5 of 276, 1.8%. Fewer matches: more variety.
        "First words that match: 15 pairs of 561 in A, 5 of 276 in B.",
    ),
    "clausulae_consistency": ("a", "Ends on a beat: 15 of A's 34 sentences, 10 of B's 24."),
}

# No fair answer: good readers do not agree on what the habit should catch.
NO_ANSWER = {
    "pronoun_ambiguity_rate": "It counts pronouns after busy sentences, not unclear pronouns.",
    "paragraph_topic_position": "It finds the fullest sentence, not the main point.",
}
