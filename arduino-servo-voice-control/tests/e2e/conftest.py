#!/usr/bin/env python3
"""
E2E 黑箱测试 fixtures

测试策略:
- 使用独立的 subprocess 运行 voice_controller.py
- 通过 stdin 发送多轮文本指令
- 从 stdout 解析 [E2E_STATUS] JSON 验证设备状态
- 每个测试独立，自动重置 Arduino 状态
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))


@pytest.fixture(scope="session")
def project_root():
    """项目根目录"""
    return os.path.join(os.path.dirname(__file__), "../..")


@pytest.fixture(scope="session")
def arduino_port():
    """确保 Arduino 串口已连接"""
    try:
        import serial.tools.list_ports
        for port in serial.tools.list_ports.comports():
            dev = (port.device or "").lower()
            if any(kw in dev for kw in ["usbmodem", "acm"]) and "boot" not in dev:
                return port.device
    except Exception:
        pass
    pytest.skip("未检测到 Arduino 串口，跳过 E2E 测试")
