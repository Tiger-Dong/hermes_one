from unittest.mock import MagicMock
import pytest

pytest.skip("legacy internal flow tests are out of scope for stdin-only controller", allow_module_level=True)

from voice_controller import ServoVoiceController


class MinimalController(ServoVoiceController):
    STEPPER_NAMES = {0: "A", 1: "B"}

    def __init__(self):
        self.test_mode = True
        self.no_llm = False
        self.status_json = False
        self.stepper_count = 2
        self.stepper_angles = {0: 10, 1: 20}
        self.stepper_running = {0: True, 1: True}
        self.command_seq = 0
        self.logs = []
        self.spoken = []
        self.parse_result = None
        self.send_command_result = 33
        self.batch_result = dict(self.stepper_angles)
        self.llm_parser = MagicMock()
        self.llm_parser.available = False

    def _new_log_entry(self, raw_command: str) -> dict:
        self.command_seq += 1
        return {
            "timestamp": "now",
            "seq": self.command_seq,
            "raw_command": raw_command,
            "pinyin": raw_command,
            "parser_type": None,
            "parse_start_time": None,
            "parse_end_time": None,
            "parse_duration_ms": None,
            "parsed_command": None,
            "parsed_desc": None,
            "device_id": None,
            "device_type": None,
            "parse_success": False,
            "parse_error": None,
            "arduino_sent": None,
            "arduino_response": None,
            "arduino_success": None,
            "arduino_error": None,
            "tts_messages": [],
        }

    def _write_log(self, entry: dict):
        self.logs.append(entry.copy())

    def _speak(self, text: str):
        self.spoken.append(text)

    def _parse_command(self, text: str):
        return self.parse_result

    def _send_batch_command(self, cmd: str):
        return self.batch_result

    def _send_command(self, cmd: str, device_id: int):
        return self.send_command_result


def test_process_input_uses_regex_result_directly():
    ctrl = MinimalController()
    ctrl.parse_result = ("F", "stop all", -1, "batch", None)

    ctrl._process_input("stop")

    assert ctrl.logs[-1]["parser_type"] == "regex"
    assert ctrl.logs[-1]["parse_success"] is True
    assert ctrl.logs[-1]["arduino_success"] is True
    assert ctrl.stepper_running == {0: False, 1: False}
    assert ctrl.spoken[-1] == "stop all"


def test_process_input_falls_back_to_llm():
    ctrl = MinimalController()
    ctrl.llm_parser.available = True
    ctrl.llm_parser.parse.return_value = [("Z,0,0", "stop one", 0, "stepper", None)]

    ctrl._process_input("stop one")

    assert ctrl.logs[-1]["parser_type"] == "llm"
    assert ctrl.logs[-1]["parse_success"] is True
    assert ctrl.logs[-1]["arduino_success"] is True
    assert ctrl.stepper_angles[0] == 33
    assert ctrl.stepper_running[0] is False
    assert ctrl.spoken[-1] == "stop one"


def test_execute_batch_query_formats_status_message():
    ctrl = MinimalController()
    entry = ctrl._new_log_entry("query")

    ctrl._execute_parsed_command(("E", "query", -1, "batch", None), entry)

    assert entry["arduino_success"] is True
    assert ctrl.spoken[-1] == "query：A:10度, B:20度"


def test_execute_stepper_command_updates_angle_and_running_state():
    ctrl = MinimalController()
    ctrl.send_command_result = 88
    entry = ctrl._new_log_entry("run")

    ctrl._execute_parsed_command(("X,0,1,5", "run", 0, "stepper", 5), entry)

    assert entry["arduino_success"] is True
    assert entry["arduino_response"] == "OKS,0,88"
    assert ctrl.stepper_angles[0] == 88
    assert ctrl.stepper_running[0] is True