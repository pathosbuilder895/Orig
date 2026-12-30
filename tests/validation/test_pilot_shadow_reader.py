from validation.pilot_shadow.read_shadow_log import parse, report

LINES = [
    "INFO habit_weights mode=shadow applied=0 deviation=0.5100 action=monitor "
    "deviation_preview=0.38 action_preview=no_action nearest=own:12",
    "INFO habit_weights mode=shadow applied=0 deviation=0.3000 action=no_action "
    "deviation_preview=0.29 action_preview=no_action nearest=none",
    "INFO pattern_distance mode=shadow applied=0 distance=None deviation=0.6100 "
    "action=schedule_conversation deviation_preview=None action_preview=None",
    "unrelated line",
]


def test_counts_changes_and_abstentions():
    st = parse(LINES)
    hw, pd = st["habit_weights"], st["pattern_distance"]
    assert (hw["lines"], hw["shadow"], hw["previewed"]) == (2, 2, 2)
    assert hw["changed"] == {"monitor -> no_action": 1}
    assert (pd["lines"], pd["previewed"]) == (1, 0)
    text = report(st)
    assert "1 would change the action" in text and "monitor -> no_action: 1" in text


def test_never_on_is_said_plainly():
    assert report(parse([])).splitlines() == [
        "habit_weights: never on (no lines)",
        "pattern_distance: never on (no lines)",
        "writing_mixes: never on (no lines)",
    ]


def test_on_mode_lines_are_counted_but_not_previewed():
    st = parse(["habit_weights mode=on applied=1 deviation=0.4 action=monitor"])
    assert st["habit_weights"]["lines"] == 1 and st["habit_weights"]["shadow"] == 0
