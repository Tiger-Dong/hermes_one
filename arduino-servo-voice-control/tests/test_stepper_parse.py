#!/usr/bin/env python3
"""
V3 步进电机指令解析测试 — 先写预期，Task 3 实现后去掉 skip 装饰器

测试范围:
- _extract_device_type() / _extract_speed() / _extract_stepper_id()
- _parse_command() 步进场景
- _parse_command() 批量指令 (V3 扩展)
- 舵机指令不受影响 (返回格式同步变为 5 元组)
"""

import unittest
import sys
import os
import pytest

pytest.skip("legacy parser tests: superseded by English stdin parser", allow_module_level=True)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from voice_controller import ServoVoiceController
from src.pinyin_utils import StepperCommandMatcher


# 避免加载 Whisper ，用 __new__ 跳过 __init__
def _make_controller():
    ctrl = object.__new__(ServoVoiceController)
    ctrl.current_angles = {0: 90, 1: 90}
    ctrl.stepper_angles = {i: 0 for i in range(ServoVoiceController.STEPPER_COUNT)}
    ctrl.stepper_speeds = {i: 5 for i in range(ServoVoiceController.STEPPER_COUNT)}
    ctrl.stepper_running = {i: False for i in range(ServoVoiceController.STEPPER_COUNT)}
    ctrl.matcher = StepperCommandMatcher(ServoVoiceController.STEPPER_NAMES)
    return ctrl


class TestExtractDeviceType(unittest.TestCase):
    """设备类型识别"""

    def setUp(self):
        self.ctrl = _make_controller()

    def test_stepper_keyword(self):
        """'步进' 关键字 → 'stepper'"""
        self.assertEqual(self.ctrl._extract_device_type('步进转到90度'), 'stepper')
        self.assertEqual(self.ctrl._extract_device_type('步进正转'), 'stepper')

    def test_servo_keyword(self):
        """'舵机' 关键字 → 'servo'"""
        self.assertEqual(self.ctrl._extract_device_type('舵机转到90度'), 'servo')
        self.assertEqual(self.ctrl._extract_device_type('一号舵机向右'), 'servo')

    def test_default_when_no_keyword(self):
        """无关键字 → 默认 'servo'"""
        self.assertEqual(self.ctrl._extract_device_type('转到90度'), 'servo')
        self.assertEqual(self.ctrl._extract_device_type('顺时针30度'), 'servo')


class TestExtractSpeed(unittest.TestCase):
    """速度提取"""

    def setUp(self):
        self.ctrl = _make_controller()

    def test_slow(self):
        self.assertEqual(self.ctrl._extract_speed('步进慢'), 2)
        self.assertEqual(self.ctrl._extract_speed('步进慢速'), 2)
        self.assertEqual(self.ctrl._extract_speed('步进顺时针30度 慢'), 2)

    def test_medium(self):
        self.assertEqual(self.ctrl._extract_speed('步进中'), 5)
        self.assertEqual(self.ctrl._extract_speed('步进中速'), 5)

    def test_fast(self):
        self.assertEqual(self.ctrl._extract_speed('步进快'), 8)
        self.assertEqual(self.ctrl._extract_speed('步进快速'), 8)
        self.assertEqual(self.ctrl._extract_speed('步进正转 快速'), 8)

    def test_no_speed(self):
        """未提及速度 → None"""
        self.assertIsNone(self.ctrl._extract_speed('步进转到90度'))
        self.assertIsNone(self.ctrl._extract_speed('舵机顺时针30度'))


class TestExtractStepperId(unittest.TestCase):
    """步进编号提取"""

    def setUp(self):
        self.ctrl = _make_controller()

    def test_default(self):
        """无编号 → 默认 0"""
        self.assertEqual(self.ctrl._extract_stepper_id('步进转到90度'), 0)

    def test_chinese_1(self):
        self.assertEqual(self.ctrl._extract_stepper_id('一号步进转到90度'), 0)
        self.assertEqual(self.ctrl._extract_stepper_id('步进一号顺时针30度'), 0)

    def test_chinese_2(self):
        self.assertEqual(self.ctrl._extract_stepper_id('二号步进转到90度'), 1)
        self.assertEqual(self.ctrl._extract_stepper_id('步进二号反转'), 1)

    def test_arabic_1(self):
        self.assertEqual(self.ctrl._extract_stepper_id('1号步进转到90度'), 0)

    def test_arabic_2(self):
        self.assertEqual(self.ctrl._extract_stepper_id('2号步进顺时针30度'), 1)


class TestParseCommandStepper(unittest.TestCase):
    """步进指令解析 — 返回格式: (cmd, desc, device_id, device_type, speed)"""

    def setUp(self):
        self.ctrl = _make_controller()

    # —— 绝对/相对角度 ——

    def test_absolute(self):
        result = self.ctrl._parse_command('步进转到90度')
        self.assertEqual(result, ('T,0,90,5', '步进已转到 90 度', 0, 'stepper', 5))

    def test_relative_cw(self):
        result = self.ctrl._parse_command('步进顺时针30度')
        self.assertEqual(result, ('U,0,30,5', '步进顺时针转动 30 度', 0, 'stepper', 5))

    def test_relative_ccw(self):
        result = self.ctrl._parse_command('步进逆时针20度')
        self.assertEqual(result, ('V,0,20,5', '步进逆时针转动 20 度', 0, 'stepper', 5))

    def test_absolute_with_speed(self):
        result = self.ctrl._parse_command('步进转到60度 快')
        self.assertEqual(result, ('T,0,60,8', '步进已转到 60 度(快速)', 0, 'stepper', 8))

    def test_relative_cw_with_speed(self):
        result = self.ctrl._parse_command('步进顺时针30度快速')
        self.assertEqual(result, ('U,0,30,8', '步进顺时针转动 30 度(快速)', 0, 'stepper', 8))

    # —— 连续旋转 ——

    def test_continuous_cw(self):
        result = self.ctrl._parse_command('步进正转')
        self.assertEqual(result, ('X,0,1,5', '步进开始正转', 0, 'stepper', 5))

    def test_continuous_ccw(self):
        result = self.ctrl._parse_command('步进反转')
        self.assertEqual(result, ('X,0,2,5', '步进开始反转', 0, 'stepper', 5))

    def test_continuous_cw_fast(self):
        result = self.ctrl._parse_command('步进正转 快速')
        self.assertEqual(result, ('X,0,1,8', '步进快速正转', 0, 'stepper', 8))

    def test_continuous_ccw_fast(self):
        result = self.ctrl._parse_command('步进反转快')
        self.assertEqual(result, ('X,0,2,8', '步进快速反转', 0, 'stepper', 8))

    # —— 停止/归零/速度 ——

    def test_stop(self):
        result = self.ctrl._parse_command('步进停止')
        self.assertEqual(result, ('Z,0,0', '步进已停止', 0, 'stepper', None))

    def test_home(self):
        result = self.ctrl._parse_command('步进归零')
        self.assertEqual(result, ('W,0,0', '步进已归零', 0, 'stepper', None))

    def test_set_speed_fast(self):
        result = self.ctrl._parse_command('步进快')
        self.assertEqual(result, ('C,0,8', '步进速度已设为快速', 0, 'stepper', 8))

    def test_set_speed_slow(self):
        result = self.ctrl._parse_command('步进慢')
        self.assertEqual(result, ('C,0,2', '步进速度已设为慢速', 0, 'stepper', 2))

    def test_set_speed_medium(self):
        result = self.ctrl._parse_command('步进中')
        self.assertEqual(result, ('C,0,5', '步进速度已设为中速', 0, 'stepper', 5))

    # —— 指定编号 ——

    def test_stepper_1_absolute(self):
        result = self.ctrl._parse_command('一号步进转到90度')
        self.assertEqual(result, ('T,0,90,5', '一号步进已转到 90 度', 0, 'stepper', 5))

    def test_stepper_2_relative(self):
        result = self.ctrl._parse_command('二号步进逆时针20度')
        self.assertEqual(result, ('V,1,20,5', '二号步进逆时针转动 20 度', 1, 'stepper', 5))

    def test_stepper_2_continuous(self):
        result = self.ctrl._parse_command('二号步进正转')
        self.assertEqual(result, ('X,1,1,5', '二号步进开始正转', 1, 'stepper', 5))

    def test_rotate_with_angle_prefers_relative(self):
        result = self.ctrl._parse_command('张飞旋转30度')
        self.assertEqual(result, ('U,0,30,5', '张飞顺时针30度', 0, 'stepper', 5))

    def test_reverse_rotate_with_angle_prefers_relative(self):
        result = self.ctrl._parse_command('赵云反转30度')
        self.assertEqual(result, ('V,1,30,5', '赵云逆时针30度', 1, 'stepper', 5))

    def test_counterclockwise_noise_variants(self):
        self.assertEqual(
            self.ctrl._parse_command('张飞历史针旋转30度'),
            ('V,0,30,5', '张飞逆时针30度', 0, 'stepper', 5),
        )
        self.assertEqual(
            self.ctrl._parse_command('张飞一时针旋转30度'),
            ('V,0,30,5', '张飞逆时针30度', 0, 'stepper', 5),
        )


class TestParseCommandBatchV3(unittest.TestCase):
    """批量指令 (V3 扩展)"""

    def setUp(self):
        self.ctrl = _make_controller()

    def test_all_home(self):
        result = self.ctrl._parse_command('全部归零')
        self.assertEqual(result, ('D,0', '所有设备已归零', -1, 'batch', None))

    def test_all_home_variants(self):
        result = self.ctrl._parse_command('所有归零')
        self.assertEqual(result, ('D,0', '所有设备已归零', -1, 'batch', None))

    def test_query_all(self):
        result = self.ctrl._parse_command('汇报状态')
        self.assertEqual(result, ('E', '查询所有设备状态', -1, 'batch', None))

    def test_stop_all(self):
        result = self.ctrl._parse_command('所有停止')
        self.assertEqual(result, ('F', '所有步进已停止', -1, 'batch', None))


class TestServoStillWorks(unittest.TestCase):
    """舵机指令返回格式同步升级为 5 元组，但逻辑不变"""

    def setUp(self):
        self.ctrl = _make_controller()

    def test_single_cw(self):
        result = self.ctrl._parse_command('顺时针30度')
        self.assertEqual(result, ('R,0,30', '顺时针转动 30 度', 0, 'servo', None))

    def test_single_absolute(self):
        result = self.ctrl._parse_command('转到90度')
        self.assertEqual(result, ('A,0,90', '转到 90 度', 0, 'servo', None))

    def test_servo_1_cw(self):
        result = self.ctrl._parse_command('一号舵机向右30度')
        self.assertEqual(result, ('R,0,30', '一号舵机顺时针转动 30 度', 0, 'servo', None))

    def test_servo_2_absolute(self):
        result = self.ctrl._parse_command('二号舵机转到90度')
        self.assertEqual(result, ('A,1,90', '二号舵机转到 90 度', 1, 'servo', None))

    def test_servo_home(self):
        result = self.ctrl._parse_command('归零')
        self.assertEqual(result, ('H,0,0', '归零', 0, 'servo', None))

    def test_servo_middle(self):
        result = self.ctrl._parse_command('中间')
        self.assertEqual(result, ('A,0,90', '转到 90 度', 0, 'servo', None))


if __name__ == '__main__':
    unittest.main()
