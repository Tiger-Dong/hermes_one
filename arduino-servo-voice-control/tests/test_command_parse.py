#!/usr/bin/env python3
"""English command parsing tests for stdin-first controller."""

from voice_controller import ServoVoiceController


def _ctrl():
    return ServoVoiceController(test_mode=True, no_feedback=True)


def test_batch_commands():
    c = _ctrl()
    assert c._parse_command("all home") == ("D,0", "all steps homed", -1, "batch", None)
    assert c._parse_command("all center") == ("D,90", "all steps set to 90 degrees", -1, "batch", None)
    assert c._parse_command("report status") == ("E", "query all status", -1, "batch", None)
    assert c._parse_command("stop all") == ("F", "stop all steppers", -1, "batch", None)
    c.cleanup()


def test_rotate_defaults_and_direction():
    c = _ctrl()
    assert c._parse_command("step 1 rotate 20 degrees") == (
        "U,0,20,5", "Step 1 rotate clockwise 20 degrees", 0, "stepper", 5
    )
    assert c._parse_command("stepper two turn clockwise thirty degree") == (
        "U,1,30,5", "Step 2 rotate clockwise 30 degrees", 1, "stepper", 5
    )
    assert c._parse_command("step two turn clockwise thirty degree") == (
        "U,1,30,5", "Step 2 rotate clockwise 30 degrees", 1, "stepper", 5
    )
    assert c._parse_command("step one rotate counterclockwise 15 degrees") == (
        "V,0,15,5", "Step 1 rotate counterclockwise 15 degrees", 0, "stepper", 5
    )
    c.cleanup()


def test_move_commands_with_and_without_steps():
    c = _ctrl()
    assert c._parse_command("step 2 move forward") is None
    assert c._parse_command("step 2 move backward") is None
    assert c._parse_command("step two turn forward 100 steps") == (
        "Y,1,100,5", "Step 2 move forward 100 steps", 1, "stepper", 5
    )
    assert c._parse_command("step two move backward 100 steps") == (
        "Y,1,-100,5", "Step 2 move backward 100 steps", 1, "stepper", 5
    )
    assert c._parse_command("step two move backwards fifty degrees") == (
        "V,1,50,5", "Step 2 move backward 50 degrees", 1, "stepper", 5
    )
    c.cleanup()


def test_move_degrees_and_counterclockwise_variants():
    c = _ctrl()
    assert c._parse_command("step two move back 50 degrees") == (
        "V,1,50,5", "Step 2 move backward 50 degrees", 1, "stepper", 5
    )
    assert c._parse_command("step two move backward 50 degrees") == (
        "V,1,50,5", "Step 2 move backward 50 degrees", 1, "stepper", 5
    )
    assert c._parse_command("step two move backwards 50 degrees") == (
        "V,1,50,5", "Step 2 move backward 50 degrees", 1, "stepper", 5
    )
    assert c._parse_command("step two move backward continuously") == (
        "X,1,2,5", "Step 2 move backward continuously", 1, "stepper", 5
    )
    assert c._parse_command("step two move counter clockwise continuously") == (
        "X,1,2,5", "Step 2 move backward continuously", 1, "stepper", 5
    )
    assert c._parse_command("step two move counter clockwise 50 degrees") == (
        "V,1,50,5", "Step 2 move backward 50 degrees", 1, "stepper", 5
    )
    assert c._parse_command("step two move backward one hundred and eighty degrees") == (
        "V,1,180,5", "Step 2 move backward 180 degrees", 1, "stepper", 5
    )
    c.cleanup()


def test_speed_words():
    c = _ctrl()
    assert c._parse_command("step 2 move forward quickly") is None
    assert c._parse_command("step 2 turn forward continuously quickly")[0] == "X,1,1,9"
    assert c._parse_command("step 2 move forward continuously quickly")[0] == "X,1,1,9"
    assert c._parse_command("step 2 rotate 30 degrees slowly")[0] == "U,1,30,2"
    c.cleanup()


def test_stop_and_invalid():
    c = _ctrl()
    assert c._parse_command("step 2 stop") == ("Z,1,0", "Step 2 stopped", 1, "stepper", None)
    assert c._parse_command("hello world") is None
    assert c._parse_command("step 10 rotate 20 degrees") is None
    assert c._parse_command("step one rotate clockwise") is None
    c.cleanup()


def test_case_insensitive_and_colon_format():
    c = _ctrl()
    cmd = c._parse_command("Step Two: Move Forward 1,000 Steps Quickly")
    assert cmd == ("Y,1,1000,9", "Step 2 move forward 1000 steps", 1, "stepper", 9)
    c.cleanup()
