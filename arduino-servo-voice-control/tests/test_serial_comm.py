#!/usr/bin/env python3
"""Serial communication tests for current stepper protocol."""

from voice_controller import ServoVoiceController


class FakeSerialConn:
    def __init__(self, responses=None):
        self.is_open = True
        self.writes = []
        self.timeout = 1
        self.responses = list(responses or [])

    def write(self, payload: bytes):
        self.writes.append(payload.decode().strip())

    def readline(self):
        if self.responses:
            return (self.responses.pop(0) + "\n").encode()
        return b""


def _ctrl(test_mode: bool = True):
    return ServoVoiceController(test_mode=test_mode, no_feedback=True)


def test_send_command_rotate_absolute_relative_home_test_mode():
    c = _ctrl()

    assert c._send_command("T,0,90,5", 0) == 90
    assert c.stepper_angles[0] == 90

    assert c._send_command("U,0,30,5", 0) == 120
    assert c.stepper_angles[0] == 120

    assert c._send_command("V,0,20,5", 0) == 100
    assert c.stepper_angles[0] == 100

    assert c._send_command("W,0,0", 0) == 0
    assert c.stepper_angles[0] == 0
    c.cleanup()


def test_send_command_continuous_speed_stop_and_steps():
    c = _ctrl()

    c._send_command("X,1,1,16", 1)
    assert c.stepper_running[1] is True
    assert c.stepper_speeds[1] == 16

    c._send_command("C,1,3", 1)
    assert c.stepper_speeds[1] == 3

    before = c.stepper_angles[1]
    c._send_command("Y,1,-100,5", 1)
    expected = (before + ((-100 * 360) // c.STEPS_PER_REV)) % 360
    assert c.stepper_angles[1] == expected

    c._send_command("Z,1,0", 1)
    assert c.stepper_running[1] is False
    c.cleanup()


def test_parse_response_variants():
    c = _ctrl()

    assert c._parse_response("OKS,0,180", 0) == 180
    assert c._parse_response("OK,0,45", 0) == 45

    c._parse_response("ALL,S0:10,S1:20", board_slot=0)
    assert c.stepper_angles[0] == 10
    assert c.stepper_angles[1] == 20

    c.stepper_angles[0] = 30
    assert c._parse_response("ERR,03", 0) is None
    assert c._parse_response("", 0) is None
    c.cleanup()


def test_batch_commands_test_mode():
    c = _ctrl()

    c.stepper_angles[0] = 30
    c.stepper_angles[1] = 60

    result = c._send_batch_command("D,0")
    assert result == {"0": 0, "1": 0, "2": 0, "3": 0, "4": 0, "5": 0}

    c.stepper_running[0] = True
    c.stepper_running[1] = True
    result = c._send_batch_command("F")
    assert result is not None
    assert c.stepper_running[0] is False
    assert c.stepper_running[1] is False

    result = c._send_batch_command("E")
    assert isinstance(result, dict)
    assert "0" in result
    c.cleanup()


def test_timeout_estimation_includes_steps_command():
    c = _ctrl()
    t_rotate = c._estimate_serial_timeout("U,0,30,5", 0)
    t_steps = c._estimate_serial_timeout("Y,0,100,5", 0)

    assert t_rotate >= c.SERIAL_RESPONSE_MIN_TIMEOUT
    assert t_steps >= c.SERIAL_RESPONSE_MIN_TIMEOUT
    c.cleanup()


def test_timeout_estimation_matches_firmware_speed_scale():
    c = _ctrl()
    t_slow = c._estimate_serial_timeout("U,0,30,3", 0)
    t_normal = c._estimate_serial_timeout("U,0,30,8", 0)
    t_fast = c._estimate_serial_timeout("U,0,30,16", 0)

    assert t_slow > t_normal > t_fast
    assert t_normal > 4.0
    c.cleanup()


def test_send_command_allows_sparse_connected_slot_mapping():
    c = _ctrl(test_mode=False)
    conn = FakeSerialConn()

    c.connected_slots = {2}
    c.serial_conns = {2: conn}
    c._read_command_response = lambda *_args, **_kwargs: "OKS,0,30"

    result = c._send_command("U,4,30,8", 4)

    assert result == 30
    assert conn.writes == ["U,0,30,8"]
    c.cleanup()


def test_send_command_rejects_implausible_motion_reply_after_resync():
    c = _ctrl(test_mode=False)
    conn = FakeSerialConn()

    c.connected_slots = {2}
    c.serial_conns = {2: conn}
    c.stepper_angles[4] = 290

    responses = iter(["OKS,1,0", "ALL,S0:149,S1:0"])
    c._read_command_response = lambda *_args, **_kwargs: next(responses)

    result = c._send_command("V,4,20,8", 4)

    assert result is None
    assert conn.writes == ["V,0,20,8", "E"]
    c.cleanup()


def test_read_command_response_skips_stale_other_local_motor_reply():
    c = _ctrl(test_mode=False)
    conn = FakeSerialConn(["OKS,1,90", "OKS,0,200"])

    resp = c._read_command_response(conn, board_slot=2, timeout_seconds=1.0, expected_local_id=0)

    assert resp == "OKS,0,200"
    assert c.stepper_angles[5] == 90
    assert c.stepper_angles[4] == 200
    c.cleanup()


def test_drain_pending_responses_updates_board_angles():
    c = _ctrl(test_mode=False)
    conn = FakeSerialConn(["OKS,1,180", "OKS,0,45"])

    c._drain_pending_responses(conn, board_slot=2)

    assert c.stepper_angles[5] == 180
    assert c.stepper_angles[4] == 45
    c.cleanup()
