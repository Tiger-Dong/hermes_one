#!/usr/bin/env python3
"""Parser boundary tests for the English stdin command grammar."""

from voice_controller import ServoVoiceController


def _ctrl():
    return ServoVoiceController(test_mode=True, no_feedback=True)


def test_normalize_text_and_prefix_strip():
    c = _ctrl()
    assert c._normalize_text("  Step Two:  Move Forward  ") == "step two: move forward"
    assert c._strip_stepper_prefix("step two: move forward") == "move forward"
    assert c._strip_stepper_prefix("stepper two: move forward") == "move forward"
    c.cleanup()


def test_parse_step_id_supports_words_and_numbers():
    c = _ctrl()
    assert c._parse_stepper_id("step 1 rotate 10 degrees") == 0
    assert c._parse_stepper_id("step six move") == 5
    assert c._parse_stepper_id("stepper six move") == 5
    assert c._parse_stepper_id("step seven move") is None
    c.cleanup()


def test_parse_speed_words():
    c = _ctrl()
    assert c._parse_speed("move slowly") == 3
    assert c._parse_speed("move quickly") == 16
    assert c._parse_speed("move forward") == 8
    c.cleanup()


def test_rotate_requires_degrees_keyword():
    c = _ctrl()
    assert c._parse_command("step 1 rotate 20") is None
    assert c._parse_command("step 1 rotate clockwise") is None
    assert c._parse_command("step 1 rotate clockwise 20 degrees") == (
        "U,0,20,8", "Step 1 rotate clockwise 20 degrees", 0, "stepper", 8
    )
    c.cleanup()


def test_move_steps_and_continuous_defaults():
    c = _ctrl()
    assert c._parse_command("step 3 move 200 steps") == (
        "Y,2,200,8", "Step 3 move forward 200 steps", 2, "stepper", 8
    )
    assert c._parse_command("step 3 move backward") is None
    assert c._parse_command("step 3 move backward continuously") == (
        "X,2,2,8", "Step 3 move backward continuously", 2, "stepper", 8
    )
    assert c._parse_command("step 3 move") is None
    assert c._parse_command("step 3 move continuously") == (
        "X,2,1,8", "Step 3 move forward continuously", 2, "stepper", 8
    )
    c.cleanup()


def test_case_insensitive_and_thousand_separator():
    c = _ctrl()
    cmd = c._parse_command("StEp 4: MoVe Backward 1,000 StEpS Quickly")
    assert cmd == ("Y,3,-1000,16", "Step 4 move backward 1000 steps", 3, "stepper", 16)
    c.cleanup()


def test_rotate_supports_spoken_english_numbers():
    c = _ctrl()
    assert c._parse_command("Step two: Rotate counterclockwise, fifteen degrees.") == (
        "V,1,15,8",
        "Step 2 rotate counterclockwise 15 degrees",
        1,
        "stepper",
        8,
    )
    assert c._parse_command("Step four: Rotate fifty degrees.") == (
        "U,3,50,8",
        "Step 4 rotate clockwise 50 degrees",
        3,
        "stepper",
        8,
    )
    c.cleanup()
