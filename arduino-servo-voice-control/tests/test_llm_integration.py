#!/usr/bin/env python3
"""Integration-style tests for stdin English command execution path."""

from voice_controller import ServoVoiceController


class MockController(ServoVoiceController):
    def __init__(self):
        super().__init__(test_mode=True, no_feedback=True)
        self.spoken = []
        self.logs = []

    def _speak(self, text: str):
        self.spoken.append(text)

    def _write_log(self, entry: dict):
        self.logs.append(entry.copy())


def test_end_to_end_rotate_move_stop_sequence():
    ctrl = MockController()

    ctrl._process_input("step 1 rotate clockwise 20 degrees")
    assert ctrl.logs[-1]["parsed_command"] == "U,0,20,8"
    assert ctrl.stepper_angles[0] == 20

    ctrl._process_input("step 1 move forward continuously quickly")
    assert ctrl.logs[-1]["parsed_command"] == "X,0,1,16"
    assert ctrl.stepper_running[0] is True
    assert ctrl.stepper_speeds[0] == 16

    ctrl._process_input("step one stop")
    assert ctrl.logs[-1]["parsed_command"] == "Z,0,0"
    assert ctrl.stepper_running[0] is False
    ctrl.cleanup()


def test_batch_commands_execute_successfully():
    ctrl = MockController()
    ctrl.stepper_angles[0] = 30
    ctrl.stepper_angles[1] = 60

    ctrl._process_input("all center")
    assert ctrl.logs[-1]["parsed_command"] == "D,90"
    assert ctrl.stepper_angles[0] == 90
    assert ctrl.stepper_angles[1] == 90

    ctrl._process_input("report status")
    assert ctrl.logs[-1]["parsed_command"] == "E"
    assert ctrl.logs[-1]["arduino_success"] is True

    ctrl.stepper_running[0] = True
    ctrl._process_input("stop all")
    assert ctrl.logs[-1]["parsed_command"] == "F"
    assert ctrl.stepper_running[0] is False
    ctrl.cleanup()


def test_unparseable_command_is_safe():
    ctrl = MockController()

    ctrl._process_input("this is not a valid command")

    assert ctrl.logs[-1]["parse_success"] is False
    assert ctrl.logs[-1]["arduino_sent"] is None
    assert ctrl.logs[-1]["arduino_success"] is None
    ctrl.cleanup()
