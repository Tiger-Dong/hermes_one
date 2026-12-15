#!/usr/bin/env python3
"""
E2E black-box tests for stdin English commands.

Runs voice_controller.py as a subprocess in --test mode and validates
[E2E_STATUS] snapshots from stdout.
"""

import json
import os
import subprocess


def _run_e2e(commands: list[str], timeout: int = 30) -> tuple[list[dict], str]:
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
    python = os.path.join(project_root, ".venv", "bin", "python3")
    if not os.path.exists(python):
        python = "python3"

    cmd = [python, "voice_controller.py", "--test", "--status-json", "--no-feedback"]
    input_text = "\n".join(commands) + "\n"

    result = subprocess.run(
        cmd,
        cwd=project_root,
        input=input_text,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )

    statuses = []
    marker = "[E2E_STATUS] "
    for line in result.stdout.splitlines():
        if marker in line:
            payload = line.split(marker, 1)[1]
            statuses.append(json.loads(payload))

    return statuses, result.stdout


def test_rotate_and_relative_rotate_sequence():
    statuses, stdout = _run_e2e(
        [
            "all home",
            "step 1 rotate clockwise 20 degrees",
            "step one rotate counterclockwise 15 degrees",
        ]
    )

    assert len(statuses) >= 3, stdout
    assert statuses[0]["stepper_angles"]["0"] == 0
    assert statuses[1]["stepper_angles"]["0"] == 20
    assert statuses[2]["stepper_angles"]["0"] == 5


def test_continuous_move_and_stop_sequence():
    statuses, stdout = _run_e2e(
        [
            "all home",
            "step 2 move forward continuously quickly",
            "step two stop",
        ]
    )

    assert len(statuses) >= 3, stdout
    assert statuses[1]["stepper_running"]["1"] is True
    assert statuses[1]["stepper_speeds"]["1"] == 16
    assert statuses[2]["stepper_running"]["1"] is False


def test_move_steps_backward_updates_angle():
    statuses, stdout = _run_e2e(
        [
            "all home",
            "step 2 move backward 100 steps",
        ]
    )

    assert len(statuses) >= 2, stdout
    expected = (0 + ((-100 * 360) // 4096)) % 360
    assert statuses[1]["stepper_angles"]["1"] == expected


def test_invalid_command_keeps_state_stable():
    statuses, stdout = _run_e2e(
        [
            "all home",
            "step 1 rotate clockwise 20 degrees",
            "hello world",
        ]
    )

    assert len(statuses) >= 2, stdout
    assert statuses[-1]["stepper_angles"]["0"] == 20


def test_chinese_commands_execute_through_stdio_pipeline():
    statuses, stdout = _run_e2e(
        [
            "全部归零",
            "右照云顺时针旋转三十度",
            "正转",
            "停止",
        ]
    )

    assert len(statuses) >= 4, stdout
    assert statuses[0]["stepper_angles"]["0"] == 0
    assert statuses[1]["stepper_angles"]["5"] == 30
    assert statuses[2]["stepper_running"]["0"] is True
    assert statuses[3]["stepper_running"]["0"] is False
