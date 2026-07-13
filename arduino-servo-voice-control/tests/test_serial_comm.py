#!/usr/bin/env python3
"""
T3-02 测试: Python 串口通信改造
测试 _send_command, _parse_response, _send_batch_command
"""

import unittest
import sys
import os
from unittest.mock import patch
import pytest

pytest.skip("legacy test suite: replaced by stdin English parser", allow_module_level=True)

# 添加项目根目录到路径
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from voice_controller import ServoVoiceController
from tests.test_protocol import ArduinoProtocolMock


class MockController(ServoVoiceController):
    """测试专用控制器：跳过 Whisper 和 TTS 初始化"""

    def __init__(self, test_mode: bool = True):
        self.test_mode = test_mode
        self.current_angle = 90
        self.current_angles = {0: 90, 1: 90}
        self.stepper_angles = {i: 0 for i in range(ServoVoiceController.STEPPER_COUNT)}
        self.stepper_speeds = {i: 5 for i in range(ServoVoiceController.STEPPER_COUNT)}
        self.stepper_running = {i: False for i in range(ServoVoiceController.STEPPER_COUNT)}
        self.board_count = 1
        self.stepper_count = self.board_count * ServoVoiceController.BOARD_STEPPER_COUNT
        self.running = True
        self.serial_conn = None
        self.serial_conns = {}
        self.whisper_model = None
        self.t2s = None

    def _setup_tts(self):
        pass  # 跳过 TTS

    def _load_whisper_model(self):
        pass  # 跳过 Whisper


class TestSendCommand(unittest.TestCase):
    """测试 _send_command 方法 — V2-only"""

    def setUp(self):
        self.ctrl = MockController(test_mode=True)

    def test_v2_relative_cw(self):
        """V2 格式: 相对顺时针 (R) — 角度减小"""
        self.ctrl.current_angles = {0: 120, 1: 90}
        result = self.ctrl._send_command("R,0,30")
        self.assertEqual(result, 90)
        self.assertEqual(self.ctrl.current_angles[0], 90)

    def test_v2_relative_ccw(self):
        """V2 格式: 相对逆时针 (L) — 角度增大"""
        self.ctrl.current_angles = {0: 60, 1: 90}
        result = self.ctrl._send_command("L,0,30")
        self.assertEqual(result, 90)
        self.assertEqual(self.ctrl.current_angles[0], 90)

    def test_v2_absolute(self):
        """V2 格式: 绝对角度 (A)"""
        self.ctrl.current_angles = {0: 30, 1: 90}
        result = self.ctrl._send_command("A,0,150")
        self.assertEqual(result, 150)

    def test_v2_home(self):
        """V2 格式: 归零 (H)"""
        self.ctrl.current_angles = {0: 120, 1: 90}
        result = self.ctrl._send_command("H,0,0")
        self.assertEqual(result, 0)

    def test_v2_explicit_servo_1(self):
        """V2 格式: 指定 1 号舵机"""
        self.ctrl.current_angles = {0: 90, 1: 90}
        result = self.ctrl._send_command("R,1,30")
        self.assertEqual(result, 60)
        self.assertEqual(self.ctrl.current_angles[1], 60)
        self.assertEqual(self.ctrl.current_angles[0], 90)  # 0 号不变

    def test_angle_clamp(self):
        """角度钳位测试"""
        self.ctrl.current_angles = {0: 10, 1: 175}
        # 0 号: 10 - 50 = -40 → 0
        self.ctrl._send_command("R,0,50")
        self.assertEqual(self.ctrl.current_angles[0], 0)
        # 1 号: 175 + 20 = 195 → 180
        self.ctrl._send_command("L,1,20")
        self.assertEqual(self.ctrl.current_angles[1], 180)

    def test_current_angle_sync(self):
        """current_angle 与 current_angles[0] 同步"""
        self.ctrl._send_command("A,0,45")
        self.assertEqual(self.ctrl.current_angle, 45)
        self.assertEqual(self.ctrl.current_angles[0], 45)


class TestParseResponse(unittest.TestCase):
    """测试 _parse_response 方法 — V2-only"""

    def setUp(self):
        self.ctrl = MockController(test_mode=True)

    def test_v2_response(self):
        """V2 格式响应: OK,ID,angle"""
        result = self.ctrl._parse_response("OK,1,120", servo_id=1)
        self.assertEqual(result, 120)

    def test_v2_response_servo_0(self):
        """V2 格式响应: 0 号舵机"""
        result = self.ctrl._parse_response("OK,0,60", servo_id=0)
        self.assertEqual(result, 60)

    def test_err_response(self):
        """错误响应: ERR,code"""
        self.ctrl.current_angles[0] = 45
        result = self.ctrl._parse_response("ERR,03", servo_id=0)
        self.assertEqual(result, 45)  # 返回当前角度

    def test_all_response(self):
        """批量响应: ALL,0:a,1:b"""
        result = self.ctrl._parse_response("ALL,0:10,1:45", servo_id=0)
        self.assertIsNone(result)  # ALL 响应返回 None
        self.assertEqual(self.ctrl.current_angles[0], 10)
        self.assertEqual(self.ctrl.current_angles[1], 45)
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
        self.ctrl.current_angles = {0: 30, 1: 60}
        result = self.ctrl._send_batch_command("D,0")
        self.assertEqual(result, {0: 0, 1: 0})
        self.assertEqual(self.ctrl.current_angle, 0)

    def test_batch_to_angle(self):
        """全部归位: D,90"""
        self.ctrl.current_angles = {0: 0, 1: 45}
        result = self.ctrl._send_batch_command("D,90")
        self.assertEqual(result, {0: 90, 1: 90})

    def test_query_all(self):
        """查询所有状态: Q"""
        self.ctrl.current_angles = {0: 10, 1: 45}
        result = self.ctrl._send_batch_command("Q")
        self.assertEqual(result, {0: 10, 1: 45})


class TestSendStepperCommand(unittest.TestCase):
    """测试 _send_command 步进命令 — V3"""

    def setUp(self):
        self.ctrl = MockController(test_mode=True)

    def test_stepper_absolute(self):
        """T: 绝对角度"""
        result = self.ctrl._send_command("T,0,90,5")
        self.assertEqual(result, 90)
        self.assertEqual(self.ctrl.stepper_angles[0], 90)

    def test_stepper_relative_cw(self):
        """U: 顺时针相对"""
        result = self.ctrl._send_command("U,0,30,5")
        self.assertEqual(result, 30)
        self.assertEqual(self.ctrl.stepper_angles[0], 30)

    def test_stepper_relative_ccw(self):
        """V: 逆时针相对"""
        self.ctrl.stepper_angles[0] = 30
        result = self.ctrl._send_command("V,0,20,5")
        self.assertEqual(result, 10)
        self.assertEqual(self.ctrl.stepper_angles[0], 10)

    def test_stepper_home(self):
        """W: 归零"""
        self.ctrl.stepper_angles[0] = 180
        result = self.ctrl._send_command("W,0,0")
        self.assertEqual(result, 0)

    def test_stepper_continuous(self):
        """X: 连续旋转"""
        result = self.ctrl._send_command("X,0,1,8")
        self.assertEqual(result, 0)
        self.assertTrue(self.ctrl.stepper_running[0])
        self.assertEqual(self.ctrl.stepper_speeds[0], 8)

    def test_stepper_set_speed(self):
        """C: 设置速度"""
        result = self.ctrl._send_command("C,0,2")
        self.assertEqual(self.ctrl.stepper_speeds[0], 2)

    def test_stepper_stop(self):
        """Z: 停止"""
        self.ctrl.stepper_running[0] = True
        result = self.ctrl._send_command("Z,0,0")
        self.assertFalse(self.ctrl.stepper_running[0])

    def test_stepper_wrap_360(self):
        """步进角度 0~360 循环"""
        self.ctrl.stepper_angles[0] = 350
        result = self.ctrl._send_command("U,0,30,5")
        self.assertEqual(result, 20)  # 350+30=380 → 20

    def test_blocking_stepper_command_timeout_estimate(self):
        """阻塞式步进命令应获得足够串口等待时间"""
        timeout = self.ctrl._estimate_serial_timeout("U,0,30,5", 0)
        self.assertGreater(timeout, 2.0)


class TestParseStepperResponse(unittest.TestCase):
    """测试 _parse_response 步进响应 — V3"""

    def setUp(self):
        self.ctrl = MockController(test_mode=True)

    def test_oks_response(self):
        """OKS 步进成功响应"""
        result = self.ctrl._parse_response("OKS,0,90")
        self.assertEqual(result, 90)

    def test_all_with_stepper(self):
        """ALL 响应含 S0/S1 步进状态"""
        result = self.ctrl._parse_response("ALL,0:10,1:45,S0:180,S1:90")
        self.assertIsNone(result)
        self.assertEqual(self.ctrl.current_angles[0], 10)
        self.assertEqual(self.ctrl.current_angles[1], 45)
        self.assertEqual(self.ctrl.stepper_angles[0], 180)
        self.assertEqual(self.ctrl.stepper_angles[1], 90)

    def test_all_stepper_only(self):
        """ALL 响应只含步进 (无舵机数据)"""
        self.ctrl._parse_response("ALL,S0:0,S1:270")
        self.assertEqual(self.ctrl.stepper_angles[0], 0)
        self.assertEqual(self.ctrl.stepper_angles[1], 270)


class TestSerialCommandBuild(unittest.TestCase):
    """测试串口命令构建（V2 格式）"""

    def setUp(self):
        self.ctrl = MockController(test_mode=True)

    def test_v2_direct_send(self):
        """V2 命令直接发送"""
        self.ctrl.current_angles = {0: 90, 1: 90}
        result = self.ctrl._send_command("R,1,30")
        self.assertEqual(result, 60)
        self.assertEqual(self.ctrl.current_angles[1], 60)

    def test_v2_with_id_0(self):
        """V2 命令明确指定 0 号舵机"""
        self.ctrl.current_angles = {0: 90, 1: 90}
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

    def test_v2_roundtrip(self):
        """V2 格式完整往返"""
        resp = self._simulate_roundtrip("R,1,30")
        self.assertEqual(resp, "OK,1,60")
        self.assertEqual(self.arduino.get_angles()[1], 60)

    def test_batch_roundtrip(self):
        """批量操作完整往返"""
        self.arduino.current_angle = [10, 45]
        resp = self._simulate_roundtrip("D,0")
        self.assertEqual(resp, "ALL,0:0,1:0")

    def test_query_roundtrip(self):
        """查询所有状态完整往返"""
        self.arduino.current_angle = [10, 45]
        resp = self._simulate_roundtrip("Q")
        self.assertEqual(resp, "ALL,0:10,1:45")

    def test_error_roundtrip(self):
        """错误处理完整往返"""
        resp = self._simulate_roundtrip("R,2,30")
        self.assertEqual(resp, "ERR,03")


class TestPortConnection(unittest.TestCase):
    """测试串口候选端口重试逻辑"""

    def setUp(self):
        self.ctrl = MockController(test_mode=False)

    def test_connect_skips_invalid_candidate(self):
        class FakeSerial:
            def __init__(self):
                self.timeout = 2
                self.is_open = True

            def readline(self):
                return b"READY\n"

        fake_serial = FakeSerial()

        with patch.object(self.ctrl, '_find_arduino_ports', return_value=['/dev/cu.bad', '/dev/cu.good']):
            with patch('voice_controller.serial.Serial', side_effect=[OSError(22, 'Invalid argument'), fake_serial]):
                with patch.object(self.ctrl, '_speak'):
                    with patch.object(self.ctrl, '_sync_arduino_state'):
                        self.assertTrue(self.ctrl._connect_serial())

        self.assertEqual(self.ctrl.board_count, 1)
        self.assertIs(self.ctrl.serial_conns[0], fake_serial)


if __name__ == '__main__':
    unittest.main()
