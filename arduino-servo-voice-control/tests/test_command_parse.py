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
        "U,0,20,8", "Step 1 rotate clockwise 20 degrees", 0, "stepper", 8
    )
    assert c._parse_command("stepper two turn clockwise thirty degree") == (
        "U,1,30,8", "Step 2 rotate clockwise 30 degrees", 1, "stepper", 8
    )
    assert c._parse_command("step two turn clockwise thirty degree") == (
        "U,1,30,8", "Step 2 rotate clockwise 30 degrees", 1, "stepper", 8
    )
    assert c._parse_command("step one rotate counterclockwise 15 degrees") == (
        "V,0,15,8", "Step 1 rotate counterclockwise 15 degrees", 0, "stepper", 8
    )
    c.cleanup()


def test_runtime_speed_words_set_speed():
    c = _ctrl()
    assert c._parse_command("step 1 slow") == ("C,0,3", "Step 1 set to speed 3", 0, "stepper", None)
    assert c._parse_command("step two normal") == ("C,1,8", "Step 2 set to speed 8", 1, "stepper", None)
    assert c._parse_command("step three fast") == ("C,2,16", "Step 3 set to speed 16", 2, "stepper", None)
    assert c._parse_command("step four slower") == ("C,3,3", "Step 4 set to speed 3", 3, "stepper", None)
    assert c._parse_command("step five faster") == ("C,4,16", "Step 5 set to speed 16", 4, "stepper", None)
    assert c._parse_command("step five: move faster") == ("C,4,16", "Step 5 set to speed 16", 4, "stepper", None)
    assert c._parse_command("step five. fast") == ("C,4,16", "Step 5 set to speed 16", 4, "stepper", None)
    c.cleanup()


def test_move_commands_with_and_without_steps():
    c = _ctrl()
    assert c._parse_command("step 2 move forward") is None
    assert c._parse_command("step 2 move backward") is None
    assert c._parse_command("step two turn forward 100 steps") == (
        "Y,1,100,8", "Step 2 move forward 100 steps", 1, "stepper", 8
    )
    assert c._parse_command("step two move backward 100 steps") == (
        "Y,1,-100,8", "Step 2 move backward 100 steps", 1, "stepper", 8
    )
    assert c._parse_command("step two move backwards fifty degrees") == (
        "V,1,50,8", "Step 2 move backward 50 degrees", 1, "stepper", 8
    )
    c.cleanup()


def test_move_degrees_and_counterclockwise_variants():
    c = _ctrl()
    assert c._parse_command("step two move back 50 degrees") == (
        "V,1,50,8", "Step 2 move backward 50 degrees", 1, "stepper", 8
    )
    assert c._parse_command("step two move backward 50 degrees") == (
        "V,1,50,8", "Step 2 move backward 50 degrees", 1, "stepper", 8
    )
    assert c._parse_command("step two move backwards 50 degrees") == (
        "V,1,50,8", "Step 2 move backward 50 degrees", 1, "stepper", 8
    )
    assert c._parse_command("step two move backward continuously") == (
        "X,1,2,8", "Step 2 move backward continuously", 1, "stepper", 8
    )
    assert c._parse_command("step two move counter clockwise continuously") == (
        "X,1,2,8", "Step 2 move backward continuously", 1, "stepper", 8
    )
    assert c._parse_command("step two move counter clockwise 50 degrees") == (
        "V,1,50,8", "Step 2 move backward 50 degrees", 1, "stepper", 8
    )
    assert c._parse_command("step two move backward one hundred and eighty degrees") == (
        "V,1,180,8", "Step 2 move backward 180 degrees", 1, "stepper", 8
    )
    c.cleanup()


def test_speed_words():
    c = _ctrl()
    assert c._parse_command("step 2 move forward quickly") is None
    assert c._parse_command("step 2 turn forward continuously quickly")[0] == "X,1,1,16"
    assert c._parse_command("step 2 move forward continuously quickly")[0] == "X,1,1,16"
    assert c._parse_command("step 2 rotate 30 degrees slowly")[0] == "U,1,30,3"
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
    assert cmd == ("Y,1,1000,16", "Step 2 move forward 1000 steps", 1, "stepper", 16)
    c.cleanup()
