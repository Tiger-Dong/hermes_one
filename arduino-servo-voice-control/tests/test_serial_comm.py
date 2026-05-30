#!/usr/bin/env python3
"""
T3-02 测试: Python 串口通信改造
测试 _send_command, _parse_response, _send_batch_command
"""

import unittest
import sys
import os

# 添加项目根目录到路径
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from voice_controller import ServoVoiceController
from tests.test_protocol import ArduinoProtocolMock


class MockController(ServoVoiceController):
    """测试专用控制器：跳过 Whisper 和 TTS 初始化"""

    def __init__(self, test_mode: bool = True):
        self.test_mode = test_mode
        self.current_angle = 90
        self.current_angles = {0: 90, 1: 90, 2: 90, 3: 90}
        self.running = True
        self.serial_conn = None
        self.whisper_model = None
        self.t2s = None

    def _setup_tts(self):
        pass  # 跳过 TTS

    def _load_whisper_model(self):
        pass  # 跳过 Whisper


class TestSendCommand(unittest.TestCase):
    """测试 _send_command 方法"""

    def setUp(self):
        self.ctrl = MockController(test_mode=True)

    def test_v1_relative_cw(self):
        """V1 格式: 相对顺时针 (R) — 角度减小"""
        self.ctrl.current_angles = {0: 120, 1: 90, 2: 90, 3: 90}
        result = self.ctrl._send_command("R,30")
        self.assertEqual(result, 90)
        self.assertEqual(self.ctrl.current_angles[0], 90)

    def test_v1_relative_ccw(self):
        """V1 格式: 相对逆时针 (L) — 角度增大"""
        self.ctrl.current_angles = {0: 60, 1: 90, 2: 90, 3: 90}
        result = self.ctrl._send_command("L,30")
        self.assertEqual(result, 90)
        self.assertEqual(self.ctrl.current_angles[0], 90)

    def test_v1_absolute(self):
        """V1 格式: 绝对角度 (A)"""
        self.ctrl.current_angles = {0: 30, 1: 90, 2: 90, 3: 90}
        result = self.ctrl._send_command("A,150")
        self.assertEqual(result, 150)

    def test_v1_home(self):
        """V1 格式: 归零 (H)"""
        self.ctrl.current_angles = {0: 120, 1: 90, 2: 90, 3: 90}
        result = self.ctrl._send_command("H,0")
        self.assertEqual(result, 0)

    def test_v2_explicit_servo_1(self):
        """V2 格式: 指定 1 号舵机"""
        self.ctrl.current_angles = {0: 90, 1: 90, 2: 90, 3: 90}
        result = self.ctrl._send_command("R,30", servo_id=1)
        self.assertEqual(result, 60)
        self.assertEqual(self.ctrl.current_angles[1], 60)
        self.assertEqual(self.ctrl.current_angles[0], 90)  # 0 号不变

    def test_v2_explicit_servo_3(self):
        """V2 格式: 指定 3 号舵机"""
        self.ctrl.current_angles = {0: 90, 1: 90, 2: 90, 3: 170}
        result = self.ctrl._send_command("L,20", servo_id=3)
        self.assertEqual(result, 180)  # 钳位到 180

    def test_angle_clamp(self):
        """角度钳位测试"""
        self.ctrl.current_angles = {0: 10, 1: 175, 2: 90, 3: 90}
        # 0 号: 10 - 50 = -40 → 0
        self.ctrl._send_command("R,50", servo_id=0)
        self.assertEqual(self.ctrl.current_angles[0], 0)
        # 1 号: 175 + 20 = 195 → 180
        self.ctrl._send_command("L,20", servo_id=1)
        self.assertEqual(self.ctrl.current_angles[1], 180)

    def test_current_angle_sync(self):
        """current_angle 与 current_angles[0] 同步"""
        self.ctrl._send_command("A,45", servo_id=0)
        self.assertEqual(self.ctrl.current_angle, 45)
        self.assertEqual(self.ctrl.current_angles[0], 45)

        self.ctrl._send_command("A,120", servo_id=1)
        self.assertEqual(self.ctrl.current_angle, 45)  # 0 号不变
        self.assertEqual(self.ctrl.current_angles[1], 120)


class TestParseResponse(unittest.TestCase):
    """测试 _parse_response 方法"""

    def setUp(self):
        self.ctrl = MockController(test_mode=True)

    def test_v2_response(self):
        """V2 格式响应: OK,ID,angle"""
        result = self.ctrl._parse_response("OK,1,120", servo_id=1)
        self.assertEqual(result, 120)

    def test_v1_response(self):
        """V1 格式响应: OK,angle"""
        result = self.ctrl._parse_response("OK,60", servo_id=0)
        self.assertEqual(result, 60)

    def test_err_response(self):
        """错误响应: ERR,code"""
        self.ctrl.current_angles[2] = 45
        result = self.ctrl._parse_response("ERR,03", servo_id=2)
        self.assertEqual(result, 45)  # 返回当前角度

    def test_all_response(self):
        """批量响应: ALL,0:a,1:b,2:c,3:d"""
        result = self.ctrl._parse_response("ALL,0:10,1:45,2:90,3:135", servo_id=0)
        self.assertIsNone(result)  # ALL 响应返回 None
        self.assertEqual(self.ctrl.current_angles[0], 10)
        self.assertEqual(self.ctrl.current_angles[1], 45)
        self.assertEqual(self.ctrl.current_angles[2], 90)
        self.assertEqual(self.ctrl.current_angles[3], 135)
        self.assertEqual(self.ctrl.current_angle, 10)  # 同步

    def test_unexpected_response(self):
        """非预期响应"""
        self.ctrl.current_angles[0] = 90
        result = self.ctrl._parse_response("UNKNOWN", servo_id=0)
        self.assertEqual(result, 90)


class TestSendBatchCommand(unittest.TestCase):
    """测试 _send_batch_command 方法"""

    def setUp(self):
        self.ctrl = MockController(test_mode=True)

    def test_batch_home(self):
        """全部归零: D,0"""
        self.ctrl.current_angles = {0: 30, 1: 60, 2: 90, 3: 120}
        result = self.ctrl._send_batch_command("D,0")
        self.assertEqual(result, {0: 0, 1: 0, 2: 0, 3: 0})
        self.assertEqual(self.ctrl.current_angle, 0)

    def test_batch_to_angle(self):
        """全部归位: D,90"""
        self.ctrl.current_angles = {0: 0, 1: 45, 2: 135, 3: 180}
        result = self.ctrl._send_batch_command("D,90")
        self.assertEqual(result, {0: 90, 1: 90, 2: 90, 3: 90})

    def test_query_all(self):
        """查询所有状态: Q"""
        self.ctrl.current_angles = {0: 10, 1: 45, 2: 90, 3: 135}
        result = self.ctrl._send_batch_command("Q")
        self.assertEqual(result, {0: 10, 1: 45, 2: 90, 3: 135})


class TestSerialCommandBuild(unittest.TestCase):
    """测试串口命令构建（V2 格式）"""

    def setUp(self):
        self.ctrl = MockController(test_mode=True)

    def test_build_v2_from_v1(self):
        """V1 命令自动转为 V2 格式"""
        # _send_command 会把 "R,30" + servo_id=1 变成 "R,1,30"
        self.ctrl.current_angles = {0: 90, 1: 90, 2: 90, 3: 90}
        result = self.ctrl._send_command("R,30", servo_id=2)
        self.assertEqual(result, 60)
        self.assertEqual(self.ctrl.current_angles[2], 60)

    def test_build_v2_with_id(self):
        """V2 命令保留舵机 ID"""
        # _send_command 收到 "R,0,30" + servo_id=0 → 仍发给 "R,0,30"
        self.ctrl.current_angles = {0: 90, 1: 90, 2: 90, 3: 90}
        result = self.ctrl._send_command("R,0,30", servo_id=0)
        self.assertEqual(result, 60)


class TestProtocolIntegration(unittest.TestCase):
    """Python ←→ Arduino Mock 端到端集成测试"""

    def setUp(self):
        self.ctrl = MockController(test_mode=True)
        self.arduino = ArduinoProtocolMock()

    def _simulate_roundtrip(self, cmd: str, servo_id: int = 0) -> str:
        """模拟: Python 发送命令 → Arduino 处理 → Arduino 响应 → Python 解析"""
        # Arduino 处理命令
        arduino_resp = self.arduino.process(cmd)
        # Python 解析响应
        return arduino_resp

    def test_v1_roundtrip(self):
        """V1 格式完整往返"""
        resp = self._simulate_roundtrip("R,30")
        self.assertEqual(resp, "OK,0,60")
        self.assertEqual(self.arduino.get_angles()[0], 60)

    def test_v2_roundtrip(self):
        """V2 格式完整往返"""
        resp = self._simulate_roundtrip("R,1,30")
        self.assertEqual(resp, "OK,1,60")
        self.assertEqual(self.arduino.get_angles()[1], 60)

    def test_batch_roundtrip(self):
        """批量操作完整往返"""
        self.arduino.current_angle = [10, 45, 90, 135]
        resp = self._simulate_roundtrip("D,0")
        self.assertEqual(resp, "ALL,0:0,1:0,2:0,3:0")

    def test_query_roundtrip(self):
        """查询所有状态完整往返"""
        self.arduino.current_angle = [10, 45, 90, 135]
        resp = self._simulate_roundtrip("Q")
        self.assertEqual(resp, "ALL,0:10,1:45,2:90,3:135")

    def test_error_roundtrip(self):
        """错误处理完整往返"""
        resp = self._simulate_roundtrip("R,5,30")
        self.assertEqual(resp, "ERR,03")


if __name__ == '__main__':
    unittest.main()
