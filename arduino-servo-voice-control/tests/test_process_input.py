#!/usr/bin/env python3
"""Process input tests for stdin-first English controller."""

import contextlib
import io

from voice_controller import ServoVoiceController


class MockController(ServoVoiceController):
    def __init__(self):
        super().__init__(test_mode=True, no_feedback=True)
        self.speak_calls = []
        self.log_entries = []

    def _speak(self, text: str):
        self.speak_calls.append(text)

    def _write_log(self, entry: dict):
        self.log_entries.append(entry.copy())


class MockSerialController(MockController):
    def __init__(self):
        super().__init__()
        self.test_mode = False

    def _send_command(self, cmd: str, device_id: int = 0):
        if cmd.startswith("C,"):
            return self.stepper_angles[device_id]
        return super()._send_command(cmd, device_id)


def test_rotate_updates_angle_and_log_success():
    ctrl = MockController()
    ctrl._process_input("step 1 rotate clockwise 30 degrees")

    assert ctrl.stepper_angles[0] == 30
    assert ctrl.log_entries[-1]["parse_success"] is True
    assert ctrl.log_entries[-1]["arduino_success"] is True
    assert ctrl.log_entries[-1]["parsed_command"] == "U,0,30,8"
    ctrl.cleanup()


def test_move_steps_and_continuous_then_stop():
    ctrl = MockController()

    ctrl._process_input("step 2 move backward 100 steps")
    expected = (0 + ((-100 * 360) // ctrl.STEPS_PER_REV)) % 360
    assert ctrl.stepper_angles[1] == expected
    assert ctrl.log_entries[-1]["parsed_command"] == "Y,1,-100,8"

    ctrl._process_input("step two move forward continuously quickly")
    assert ctrl.stepper_running[1] is True
    assert ctrl.stepper_speeds[1] == 16
    assert ctrl.log_entries[-1]["parsed_command"] == "X,1,1,16"

    ctrl._process_input("step 2 stop")
    assert ctrl.stepper_running[1] is False
    assert ctrl.log_entries[-1]["parsed_command"] == "Z,1,0"
    ctrl.cleanup()


def test_batch_commands_and_status_json_path():
    ctrl = MockController()
    ctrl.status_json = True

    ctrl._process_input("all home")
    assert ctrl.stepper_angles[0] == 0
    assert ctrl.log_entries[-1]["parsed_command"] == "D,0"

    ctrl._process_input("all center")
    assert ctrl.stepper_angles[0] == 90
    assert ctrl.stepper_angles[1] == 90

    ctrl._process_input("stop all")
    assert ctrl.stepper_running[0] is False
    assert ctrl.stepper_running[1] is False

    ctrl._process_input("report status")
    assert ctrl.log_entries[-1]["parsed_command"] == "E"
    assert ctrl.log_entries[-1]["arduino_success"] is True
    ctrl.cleanup()


def test_unrecognized_input_records_parse_failure():
    ctrl = MockController()
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        ctrl._process_input("weather is good")

    assert ctrl.log_entries[-1]["parse_success"] is False
    assert ctrl.log_entries[-1]["parse_error"] == "unable to parse command"
    assert ctrl.log_entries[-1]["arduino_sent"] is None
    assert ctrl.log_entries[-1]["tts_messages"][-1] == "Unable to understand your command. Please try again."
    assert "Unable to understand your command. Please try again." in output.getvalue()
    ctrl.cleanup()


def test_missing_continuous_keyword_is_parse_failure():
    ctrl = MockController()
    output = io.StringIO()

    with contextlib.redirect_stdout(output):
        ctrl._process_input("step 2 move backward quickly")

    assert ctrl.log_entries[-1]["parse_success"] is False
    assert ctrl.log_entries[-1]["parse_error"] == "unable to parse command"
    assert ctrl.log_entries[-1]["tts_messages"][-1] == "Unable to understand your command. Please try again."
    assert "Unable to understand your command. Please try again." in output.getvalue()
    ctrl.cleanup()


def test_speed_level_command_updates_live_speed_state():
    ctrl = MockController()

    ctrl._process_input("step 1 slow")
    assert ctrl.stepper_speeds[0] == 3
    assert ctrl.log_entries[-1]["parsed_command"] == "C,0,3"

    ctrl._process_input("step 1 normal")
    assert ctrl.stepper_speeds[0] == 8
    assert ctrl.log_entries[-1]["parsed_command"] == "C,0,8"

    ctrl._process_input("step 1 faster")
    assert ctrl.stepper_speeds[0] == 16
    assert ctrl.log_entries[-1]["parsed_command"] == "C,0,16"

    ctrl.cleanup()


def test_speed_level_command_updates_live_speed_state_non_test_mode_path():
    ctrl = MockSerialController()

    ctrl._process_input("step five: move faster")

    assert ctrl.stepper_speeds[4] == 16
    assert ctrl.log_entries[-1]["parsed_command"] == "C,4,16"
    assert ctrl.log_entries[-1]["arduino_success"] is True
    ctrl.cleanup()


def test_chinese_input_logs_chinese_feedback_and_rejects_servo_phrase():
    ctrl = MockController()

    ctrl._process_input("第一电机旋转三度")
    assert ctrl.log_entries[-1]["tts_messages"][0] == "收到指令：第一电机旋转三度"
    assert ctrl.log_entries[-1]["parsed_command"] == "U,0,3,8"

    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        ctrl._process_input("舵机三，逆时针旋转三度。")

    assert ctrl.log_entries[-1]["parse_success"] is False
    assert ctrl.log_entries[-1]["tts_messages"][-1] == "无法理解你的指令，请重试。"
    assert "无法理解你的指令，请重试。" in output.getvalue()
    ctrl.cleanup()
