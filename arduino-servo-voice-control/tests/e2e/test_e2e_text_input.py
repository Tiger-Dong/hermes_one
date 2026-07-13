#!/usr/bin/env python3
"""
E2E 黑箱测试 — 通过 stdin 文本指令控制真实 Arduino 设备

测试策略:
- 每个测试用独立的 subprocess 运行，通过 stdin 发送多轮指令
- 使用 `--test --text --status-json` 模式
- 从 stdout 解析 [E2E_STATUS] JSON 验证设备状态
- 基本测试用 --no-llm（正则解析），语音识别错误测试用 LLM

测试用例来源:
1. README.md 中的"语音指令"部分
2. 实际语音识别错误案例（Whisper 错字测试）
"""

import os
import subprocess
import json
import pytest

pytest.skip("legacy Chinese E2E suite replaced by English stdin workflow", allow_module_level=True)


def _run_e2e(commands: list[str], use_llm: bool = True, timeout: int = 60) -> list[dict]:
    """运行多轮指令并返回每轮的结果"""
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
    python = os.path.join(project_root, ".venv", "bin", "python3")
    if not os.path.exists(python):
        python = os.path.join(project_root, ".venv", "bin", "python")
    if not os.path.exists(python):
        python = "python3"

    cmd = [python, "voice_controller.py", "--test", "--text", "--status-json", "--no-feedback"]
    if not use_llm:
        cmd.append("--no-llm")

    input_text = "\n".join(commands) + "\n"

    try:
        result = subprocess.run(
            cmd, cwd=project_root, input=input_text,
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"E2E 测试超时 ({timeout}s)\n输入: {commands}")

    # 解析输出：按 🎤 指令: 分割轮次
    results = []
    lines = result.stdout.splitlines()
    round_starts = [i for i, line in enumerate(lines) if "🎤 指令:" in line]

    for idx, start in enumerate(round_starts):
        end = round_starts[idx + 1] if idx + 1 < len(round_starts) else len(lines)
        block = lines[start:end]
        status = None
        recognized_text = None
        for line in block:
            if "📝 识别结果:" in line:
                recognized_text = line.split("📝 识别结果:", 1)[-1].strip()
            if line.startswith("[E2E_STATUS] "):
                try:
                    status = json.loads(line[len("[E2E_STATUS] "):])
                except json.JSONDecodeError:
                    pass
        if recognized_text:
            results.append({"stdout": "\n".join(block), "recognized_text": recognized_text, "status": status})

    return results


def _assert_status(result: dict, prefix: str):
    assert result.get("status") is not None, f"{prefix}: 未找到 [E2E_STATUS]\n{result.get('stdout', '')}"


@pytest.fixture(scope="session")
def arduino_port():
    try:
        import serial.tools.list_ports
        for port in serial.tools.list_ports.comports():
            dev = (port.device or "").lower()
            if any(kw in dev for kw in ["usbmodem", "acm"]) and "boot" not in dev:
                return port.device
    except Exception:
        pass
    pytest.skip("未检测到 Arduino 串口，跳过 E2E 测试")


# ─── 舵机测试（正则解析） ───

class TestServoE2E:
    def test_servo_to_90(self, arduino_port):
        r = _run_e2e(["全部归零", "舵机转到九十度"], use_llm=False)
        _assert_status(r[-1], "舵机转到九十度")
        assert r[-1]["status"]["servo_angles"]["0"] == 90

    def test_servo_to_45(self, arduino_port):
        r = _run_e2e(["全部归零", "舵机转到四十五度"], use_llm=False)
        _assert_status(r[-1], "舵机转到四十五度")
        assert r[-1]["status"]["servo_angles"]["0"] == 45

    def test_servo_home(self, arduino_port):
        r = _run_e2e(["全部归零", "舵机转到九十度", "舵机归零"], use_llm=False)
        _assert_status(r[-1], "舵机归零")
        assert r[-1]["status"]["servo_angles"]["0"] == 0

    def test_servo_left_relative(self, arduino_port):
        r = _run_e2e(["全部归零", "舵机转到九十度", "舵机左转三十度"], use_llm=False)
        _assert_status(r[-1], "舵机左转三十度")
        assert r[-1]["status"]["servo_angles"]["0"] == 120

    def test_servo_right_relative(self, arduino_port):
        r = _run_e2e(["全部归零", "舵机转到九十度", "舵机右转四十五度"], use_llm=False)
        _assert_status(r[-1], "舵机右转四十五度")
        assert r[-1]["status"]["servo_angles"]["0"] == 45

    def test_servo_oob_angle(self, arduino_port):
        r = _run_e2e(["全部归零", "舵机转到九百度"], use_llm=False)
        _assert_status(r[-1], "舵机转到九百度")
        assert r[-1]["status"]["servo_angles"]["0"] == 180

    def test_servo_one_to_60(self, arduino_port):
        r = _run_e2e(["全部归零", "一号舵机转到六十度"], use_llm=False)
        _assert_status(r[-1], "一号舵机转到六十度")
        assert r[-1]["status"]["servo_angles"]["0"] == 60


# ─── 批量指令测试 ───

class TestBatchE2E:
    def test_batch_home_all(self, arduino_port):
        r = _run_e2e(["全部归零", "舵机转到九十度", "全部归零"], use_llm=False)
        _assert_status(r[-1], "全部归零")
        s = r[-1]["status"]
        assert s["servo_angles"]["0"] == 0 and s["servo_angles"]["1"] == 0
        assert s["stepper_angles"]["0"] == 0 and s["stepper_angles"]["1"] == 0

    def test_batch_home_position(self, arduino_port):
        r = _run_e2e(["全部归零", "全部归位"], use_llm=False)
        _assert_status(r[-1], "全部归位")
        s = r[-1]["status"]
        assert s["servo_angles"]["0"] == 90 and s["servo_angles"]["1"] == 90


# ─── 步进电机测试 ───

class TestStepperE2E:
    def test_stepper_to_90(self, arduino_port):
        r = _run_e2e(["全部归零", "步进转到九十度"], use_llm=False)
        _assert_status(r[-1], "步进转到九十度")
        assert r[-1]["status"]["stepper_angles"]["0"] == 90

    def test_stepper_cw_relative(self, arduino_port):
        r = _run_e2e(["全部归零", "步进顺时针三十度"], use_llm=False)
        _assert_status(r[-1], "步进顺时针三十度")
        assert r[-1]["status"]["stepper_angles"]["0"] == 30

    def test_stepper_ccw_relative(self, arduino_port):
        r = _run_e2e(["全部归零", "步进转到九十度", "步进逆时针二十度"], use_llm=False)
        _assert_status(r[-1], "步进逆时针二十度")
        assert r[-1]["status"]["stepper_angles"]["0"] == 70

    def test_stepper_cw_continuous(self, arduino_port):
        r = _run_e2e(["全部归零", "步进正转"], use_llm=False)
        _assert_status(r[-1], "步进正转")
        assert r[-1]["status"]["stepper_running"]["0"] is True

    def test_stepper_ccw_continuous(self, arduino_port):
        r = _run_e2e(["全部归零", "步进反转"], use_llm=False)
        _assert_status(r[-1], "步进反转")
        assert r[-1]["status"]["stepper_running"]["0"] is True

    def test_stepper_stop(self, arduino_port):
        r = _run_e2e(["全部归零", "步进正转", "步进停止"], use_llm=False)
        _assert_status(r[-1], "步进停止")
        assert r[-1]["status"]["stepper_running"]["0"] is False

    def test_stepper_home(self, arduino_port):
        r = _run_e2e(["全部归零", "步进转到九十度", "步进归零"], use_llm=False)
        _assert_status(r[-1], "步进归零")
        assert r[-1]["status"]["stepper_angles"]["0"] == 0

    def test_stepper_speed_fast(self, arduino_port):
        r = _run_e2e(["全部归零", "步进快速"], use_llm=False)
        _assert_status(r[-1], "步进快速")
        assert r[-1]["status"]["stepper_speeds"]["0"] == 8

    def test_stepper_one_to_120(self, arduino_port):
        r = _run_e2e(["全部归零", "一号步进转到一百二十度"], use_llm=False)
        _assert_status(r[-1], "一号步进转到一百二十度")
        assert r[-1]["status"]["stepper_angles"]["0"] == 120


# ─── 语音识别错误测试（LLM 解析） ───

class TestSpeechRecognitionErrors:
    def test_garbled_stepper_cw(self, arduino_port):
        r = _run_e2e(["全部归零", "不进顺序针"], use_llm=True, timeout=120)
        _assert_status(r[-1], "不进顺序针")
        assert r[-1]["status"]["stepper_angles"]["0"] > 0

    def test_garbled_servo_to_90(self, arduino_port):
        r = _run_e2e(["全部归零", "堕机转到九十度"], use_llm=True, timeout=120)
        _assert_status(r[-1], "堕机转到九十度")
        assert r[-1]["status"]["servo_angles"]["0"] == 90

    def test_garbled_stepper_stop(self, arduino_port):
        r = _run_e2e(["全部归零", "步进正转", "一号报进停止"], use_llm=True, timeout=120)
        _assert_status(r[-1], "一号报进停止")
        assert r[-1]["status"]["stepper_running"]["0"] is False

    def test_garbled_stepper_cw_drill(self, arduino_port):
        r = _run_e2e(["全部归零", "1号步进正钻"], use_llm=True, timeout=120)
        _assert_status(r[-1], "1号步进正钻")
        assert r[-1]["status"]["stepper_running"]["0"] is True

    def test_garbled_stepper_home(self, arduino_port):
        r = _run_e2e(["全部归零", "步进转到九十度", "一号步进归零"], use_llm=True, timeout=120)
        _assert_status(r[-1], "一号步进归零")
        assert r[-1]["status"]["stepper_angles"]["0"] == 0

    def test_garbled_stepper_reverse(self, arduino_port):
        r = _run_e2e(["全部归零", "一号步进反转"], use_llm=True, timeout=120)
        _assert_status(r[-1], "一号步进反转")
        assert r[-1]["status"]["stepper_running"]["0"] is True

    def test_truly_invalid_command(self, arduino_port):
        r = _run_e2e(["全部归零", "舵机转到九十度", "打开冰箱"], use_llm=True, timeout=120)
        if r[-1].get("status"):
            assert r[-1]["status"]["servo_angles"]["0"] == 90


# ─── 多轮交互测试 ───

class TestMultiRoundInteraction:
    def test_servo_sequence(self, arduino_port):
        r = _run_e2e(["全部归零", "舵机转到九十度", "舵机左转三十度", "舵机归零"], use_llm=False)
        assert len(r) >= 3
        assert r[1]["status"]["servo_angles"]["0"] == 90
        assert r[2]["status"]["servo_angles"]["0"] == 120
        assert r[-1]["status"]["servo_angles"]["0"] == 0

    def test_stepper_sequence(self, arduino_port):
        r = _run_e2e(["全部归零", "步进转到九十度", "步进逆时针二十度", "步进归零"], use_llm=False)
        assert len(r) >= 3
        assert r[1]["status"]["stepper_angles"]["0"] == 90
        assert r[2]["status"]["stepper_angles"]["0"] == 70
        assert r[-1]["status"]["stepper_angles"]["0"] == 0
