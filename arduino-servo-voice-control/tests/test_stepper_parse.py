#!/usr/bin/env python3
"""Stepper-focused English parser tests."""

from voice_controller import ServoVoiceController


def _ctrl():
    return ServoVoiceController(test_mode=True, no_feedback=True)


def test_step_id_number_and_word_mapping():
    c = _ctrl()
    assert c._parse_command("step 1 rotate 20 degrees")[2] == 0
    assert c._parse_command("step two rotate 20 degrees")[2] == 1
    assert c._parse_command("step three rotate 20 degrees")[2] == 2
    assert c._parse_command("step six rotate 20 degrees")[2] == 5
    c.cleanup()


def test_rotate_requires_degrees_value():
    c = _ctrl()
    assert c._parse_command("step 1 rotate") is None
    assert c._parse_command("step 1 rotate clockwise") is None
    assert c._parse_command("step 1 rotate 20") is None
    c.cleanup()


def test_move_steps_signed_encoding():
    c = _ctrl()
    assert c._parse_command("step 3 move forward 200 steps") == (
        "Y,2,200,5", "Step 3 move forward 200 steps", 2, "stepper", 5
    )
    assert c._parse_command("step 3 move backward 200 steps") == (
        "Y,2,-200,5", "Step 3 move backward 200 steps", 2, "stepper", 5
    )
    c.cleanup()


def test_move_continuous_direction_default_and_explicit():
    c = _ctrl()
    assert c._parse_command("step 4 move") == (
        "X,3,1,5", "Step 4 move forward continuously", 3, "stepper", 5
    )
    assert c._parse_command("step 4 move backward") == (
        "X,3,2,5", "Step 4 move backward continuously", 3, "stepper", 5
    )
    c.cleanup()


def test_stop_has_no_speed_payload():
    c = _ctrl()
    assert c._parse_command("step 5 stop") == (
        "Z,4,0", "Step 5 stopped", 4, "stepper", None
    )
    c.cleanup()


def test_out_of_range_step_id_returns_none():
    c = _ctrl()
    assert c._parse_command("step 0 stop") is None
    assert c._parse_command("step 7 stop") is None
    c.cleanup()
