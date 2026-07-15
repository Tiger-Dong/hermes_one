from voice_controller import ServoVoiceController


class MinimalController(ServoVoiceController):
    def __init__(self):
        super().__init__(test_mode=True, no_feedback=True)
        self.written_logs = []
        self.spoken = []

    def _write_log(self, entry: dict):
        self.written_logs.append(entry.copy())

    def _speak(self, text: str):
        self.spoken.append(text)


def test_process_input_batch_stop_all_updates_running_state():
    ctrl = MinimalController()
    ctrl.stepper_running[0] = True
    ctrl.stepper_running[1] = True

    ctrl._process_input("stop all")

    assert ctrl.written_logs[-1]["parse_success"] is True
    assert ctrl.written_logs[-1]["arduino_success"] is True
    assert ctrl.stepper_running[0] is False
    assert ctrl.stepper_running[1] is False
    ctrl.cleanup()


def test_process_input_rotate_command_updates_angle():
    ctrl = MinimalController()

    ctrl._process_input("step 1 rotate clockwise 20 degrees")

    assert ctrl.written_logs[-1]["parse_success"] is True
    assert ctrl.written_logs[-1]["parsed_command"] == "U,0,20,8"
    assert ctrl.stepper_angles[0] == 20
    ctrl.cleanup()


def test_process_input_continuous_move_and_stop():
    ctrl = MinimalController()

    ctrl._process_input("step 2 move forward continuously quickly")
    assert ctrl.written_logs[-1]["parsed_command"] == "X,1,1,16"
    assert ctrl.stepper_running[1] is True
    assert ctrl.stepper_speeds[1] == 16

    ctrl._process_input("step two stop")
    assert ctrl.written_logs[-1]["parsed_command"] == "Z,1,0"
    assert ctrl.stepper_running[1] is False
    ctrl.cleanup()


def test_process_input_invalid_command_marks_parse_failure():
    ctrl = MinimalController()

    ctrl._process_input("hello world")

    assert ctrl.written_logs[-1]["parse_success"] is False
    assert ctrl.written_logs[-1]["parse_error"] == "unable to parse command"
    ctrl.cleanup()
