#!/usr/bin/env python3
"""
T3-04/05/06 测试: _process_input 端到端 (状态管理 + TTS + 批量指令)
"""

import unittest
import sys
import os
from unittest.mock import patch, MagicMock
import pytest

pytest.skip("legacy test suite: replaced by stdin English parser", allow_module_level=True)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from voice_controller import ServoVoiceController


class MockController(ServoVoiceController):
    """测试专用控制器"""

    def __init__(self, test_mode: bool = True):
        self.test_mode = test_mode
        self.current_angle = 90
        self.current_angles = {0: 90, 1: 90}
        self.stepper_angles = {i: 0 for i in range(ServoVoiceController.STEPPER_COUNT)}
        self.stepper_speeds = {i: 5 for i in range(ServoVoiceController.STEPPER_COUNT)}
        self.stepper_running = {i: False for i in range(ServoVoiceController.STEPPER_COUNT)}
        self.running = True
        self.serial_conn = None
        self.whisper_model = None
        self.t2s = None
        self._speak_calls = []  # 记录 TTS 调用
        # Mock LLM parser — 不可用，确保测试走 fallback 路径
        self.llm_parser = MagicMock()
        self.llm_parser.available = False

    def _setup_tts(self):
        pass

    def _load_whisper_model(self):
        pass

    def _speak(self, text: str):
        self._speak_calls.append(text)


class TestProcessInputSingleServo(unittest.TestCase):
    """测试 _process_input — 单舵机 (V2-only)"""

    def setUp(self):
        self.ctrl = MockController(test_mode=True)
        self.ctrl._speak_calls = []

    def test_single_cw(self):
        """指令: 顺时针30度 → V2 三段式"""
        self.ctrl._process_input("顺时针转30度")
        self.assertEqual(self.ctrl.current_angles[0], 60)
        self.assertEqual(self.ctrl.current_angle, 60)
        self.assertIn("顺时针转动 30 度", self.ctrl._speak_calls[-1])
        self.assertIn("当前角度 60 度", self.ctrl._speak_calls[-1])

    def test_single_ccw(self):
        """指令: 逆时针30度"""
        self.ctrl._process_input("逆时针转30度")
        self.assertEqual(self.ctrl.current_angles[0], 120)
        self.assertEqual(self.ctrl.current_angle, 120)

    def test_single_absolute(self):
        """指令: 转到120度"""
        self.ctrl._process_input("转到120度")
        self.assertEqual(self.ctrl.current_angles[0], 120)
        self.assertEqual(self.ctrl.current_angle, 120)

    def test_single_home(self):
        """指令: 归零"""
        self.ctrl._process_input("归零")
        self.assertEqual(self.ctrl.current_angles[0], 0)
        self.assertEqual(self.ctrl.current_angle, 0)

    def test_servo_1_cw(self):
        """指令: 舵机一号顺时针30度"""
        self.ctrl._process_input("舵机一号顺时针转30度")
        self.assertEqual(self.ctrl.current_angles[0], 60)
        self.assertEqual(self.ctrl.current_angle, 60)
        self.assertIn("一号舵机", self.ctrl._speak_calls[-1])

    def test_servo_2_absolute(self):
        """指令: 舵机2转到60度"""
        self.ctrl._process_input("舵机2转到60度")
        self.assertEqual(self.ctrl.current_angles[1], 60)
        self.assertEqual(self.ctrl.current_angle, 90)  # 0 号不变
        self.assertIn("二号舵机", self.ctrl._speak_calls[-1])

    def test_unknown_command(self):
        """无法识别的指令"""
        self.ctrl._process_input("今天天气不错")
        self.assertIn("无法理解", self.ctrl._speak_calls[-1])

    def test_angle_clamp(self):
        """角度钳位"""
        self.ctrl.current_angles[0] = 175
        self.ctrl._process_input("逆时针转20度")
        self.assertEqual(self.ctrl.current_angles[0], 180)  # 钳位到 180

    def test_multi_servo_independent(self):
        """多舵机独立角度"""
        self.ctrl._process_input("舵机一号顺时针30度")
        self.ctrl._process_input("舵机2转到60度")

        self.assertEqual(self.ctrl.current_angles[0], 60)
        self.assertEqual(self.ctrl.current_angles[1], 60)

    def test_angle_clamp_tts_hint_underflow(self):
        """角度越界下限: TTS 提示已限制到 0 度"""
        # 需要先设置当前角度较高，再发送大幅顺时针
        self.ctrl.current_angles[0] = 10
        self.ctrl.current_angle = 10
        self.ctrl._process_input("顺时针转20度")
        self.assertEqual(self.ctrl.current_angles[0], 0)
        # 如果 voice_controller 实现了越界提示
        # self.assertIn("限制到 0 度", self.ctrl._speak_calls[-1])

    def test_angle_clamp_tts_hint_overflow(self):
        """角度越界上限: TTS 提示已限制到 180 度"""
        self.ctrl.current_angles[0] = 170
        self.ctrl.current_angle = 170
        self.ctrl._process_input("逆时针转20度")
        self.assertEqual(self.ctrl.current_angles[0], 180)
        # 如果 voice_controller 实现了越界提示
        # self.assertIn("限制到 180 度", self.ctrl._speak_calls[-1])


class TestProcessInputBatch(unittest.TestCase):
    """测试 _process_input — 批量指令"""

    def setUp(self):
        self.ctrl = MockController(test_mode=True)
        self.ctrl.current_angles = {0: 30, 1: 60}
        self.ctrl.current_angle = 30
        self.ctrl._speak_calls = []

    def test_batch_home(self):
        """全部归零"""
        self.ctrl._process_input("全部归零")
        self.assertEqual(self.ctrl.current_angles[0], 0)
        self.assertEqual(self.ctrl.current_angles[1], 0)
        self.assertIn("所有设备已归零", self.ctrl._speak_calls[-1])

    def test_batch_to_angle(self):
        """全部归位"""
        self.ctrl._process_input("全部归位")
        self.assertEqual(self.ctrl.current_angles[0], 90)
        self.assertEqual(self.ctrl.current_angles[1], 90)
        self.assertIn("所有设备归位", self.ctrl._speak_calls[-1])

    def test_query_all(self):
        """汇报状态"""
        self.ctrl._process_input("汇报状态")
        # Q 命令不修改角度
        self.assertEqual(self.ctrl.current_angles[0], 30)
        self.assertEqual(self.ctrl.current_angles[1], 60)
        last_speak = self.ctrl._speak_calls[-1]
        self.assertIn("一号:30度", last_speak)
        self.assertIn("二号:60度", last_speak)


class TestProcessInputShortCommands(unittest.TestCase):
    """测试短指令"""

    def setUp(self):
        self.ctrl = MockController(test_mode=True)
        self.ctrl._speak_calls = []

    def test_short_number(self):
        """纯数字: 45"""
        self.ctrl._process_input("45")
        self.assertEqual(self.ctrl.current_angles[0], 45)

    def test_middle(self):
        """转到中间"""
        self.ctrl._process_input("转到中间")
        self.assertEqual(self.ctrl.current_angles[0], 90)

    def test_right(self):
        """向右30度 = 顺时针"""
        self.ctrl._process_input("向右转30度")
        self.assertEqual(self.ctrl.current_angles[0], 60)

    def test_left(self):
        """向左30度 = 逆时针"""
        self.ctrl._process_input("向左转30度")
        self.assertEqual(self.ctrl.current_angles[0], 120)


if __name__ == '__main__':
    unittest.main()
