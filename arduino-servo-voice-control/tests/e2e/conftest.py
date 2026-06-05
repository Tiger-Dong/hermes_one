#!/usr/bin/env python3
"""
E2E 黑箱测试 fixtures — 确保外部依赖就绪

使用:
    def test_servo_move(mlx_server, arduino_port, audio_dir):
        ...

环境检查:
1. MLX Server 在 localhost:8000 运行
2. Arduino 串口已连接 (非测试模式)
3. 测试音频文件存在
"""

import os
import sys
import time
import subprocess
import json

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))


# ─── 前置条件检查 ───


def _check_mlx_server() -> bool:
    """检查 MLX Server 健康状态"""
    try:
        import urllib.request
        req = urllib.request.Request(
            "http://localhost:8000/v1/models",
            headers={"Authorization": "Bearer swqslwlCloud"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status == 200
    except Exception:
        return False


def _find_arduino_port() -> str | None:
    """检查 Arduino 串口"""
    try:
        import serial.tools.list_ports
        for port in serial.tools.list_ports.comports():
            dev = (port.device or "").lower()
            if any(kw in dev for kw in ["usbmodem", "acm"]) and "boot" not in dev:
                return port.device
    except Exception:
        pass
    return None


# ─── Pytest fixtures ───


@pytest.fixture(scope="session")
def mlx_server():
    """确保 MLX Server 在运行"""
    if not _check_mlx_server():
        pytest.skip("MLX Server 未在 localhost:8000 运行，跳过 E2E 测试")
    return "http://localhost:8000/v1"


@pytest.fixture(scope="session")
def arduino_port():
    """确保 Arduino 串口已连接"""
    port = _find_arduino_port()
    if not port:
        pytest.skip("未检测到 Arduino 串口，跳过 E2E 测试")
    return port


@pytest.fixture(scope="session")
def audio_dir():
    """测试音频素材目录"""
    d = os.path.join(os.path.dirname(__file__), "../fixtures/audio")
    if not os.path.isdir(d):
        pytest.skip(f"音频素材目录不存在: {d}")
    return d


@pytest.fixture(scope="session")
def project_root():
    """项目根目录"""
    return os.path.join(os.path.dirname(__file__), "../..")


@pytest.fixture(scope="session")
def voice_controller_cli(project_root):
    """返回 voice_controller.py CLI 命令前缀"""
    return ["uv", "run", "voice_controller.py"]


# ─── E2E 执行工具 ───


def run_voice_controller(
    cli_prefix: list[str],
    project_root: str,
    audio_file: str,
    timeout: int = 120,
) -> dict:
    """以黑箱方式运行 voice_controller.py，解析输出状态

    Args:
        cli_prefix: voice_controller_cli fixture 返回的前缀
        project_root: 项目根目录
        audio_file: 音频文件绝对路径
        timeout: 子进程超时秒数

    Returns:
        {
            "stdout": str,
            "stderr": str,
            "returncode": int,
            "status": dict | None,  # 解析自 [E2E_STATUS] 行
            "recognized_text": str | None,  # 解析自 "📝 识别结果:" 行
        }
    """
    cmd = cli_prefix + [
        "--audio-file", audio_file,
        "--status-json",
        "--no-feedback",
        "--one-shot",
        "--no-llm",
    ]

    result = subprocess.run(
        cmd,
        cwd=project_root,
        capture_output=True,
        text=True,
        timeout=timeout,
    )

    stdout = result.stdout
    status = None
    recognized_text = None

    for line in stdout.splitlines():
        if line.startswith("[E2E_STATUS] "):
            try:
                status = json.loads(line[len("[E2E_STATUS] "):])
            except json.JSONDecodeError:
                pass
        elif "📝 识别结果:" in line:
            recognized_text = line.split("📝 识别结果:", 1)[-1].strip()

    return {
        "stdout": stdout,
        "stderr": result.stderr,
        "returncode": result.returncode,
        "status": status,
        "recognized_text": recognized_text,
    }


def reset_arduino_state(project_root: str, cli_prefix: list[str], timeout: int = 60) -> dict:
    """发送 "全部归零" 命令重置 Arduino 状态

    使用 "全部归零" 音频文件或直接运行 --text 模式发送 D,0。
    这里选择音频文件方式保持黑箱特性。
    """
    audio_dir = os.path.join(project_root, "tests/fixtures/audio")
    reset_audio = os.path.join(audio_dir, "全部归零_a265f9291cdb.wav")
    if not os.path.exists(reset_audio):
        # 回退: 直接用子进程发送 D,0
        cmd = cli_prefix + ["--text", "--status-json", "--no-feedback", "--one-shot", "--no-llm"]
        result = subprocess.run(
            cmd,
            cwd=project_root,
            input="全部归零\n",
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return {
            "stdout": result.stdout,
            "stderr": result.stderr,
            "returncode": result.returncode,
        }

    return run_voice_controller(cli_prefix, project_root, reset_audio, timeout)


@pytest.fixture(autouse=True, scope="function")
def e2e_reset(mlx_server, arduino_port, project_root, voice_controller_cli):
    """每个 E2E 测试前重置 Arduino 状态为全部归零"""
    # 先检查是否是真实的 E2E 测试（有 Arduino）
    if not arduino_port:
        return

    result = reset_arduino_state(project_root, voice_controller_cli)
    if result["returncode"] != 0:
        pytest.skip(f"重置 Arduino 状态失败: {result['stderr']}")
    # 给 Arduino 一点时间完成物理动作
    time.sleep(0.5)
