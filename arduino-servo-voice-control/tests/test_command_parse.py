#!/usr/bin/env python3
"""
V3 指令解析测试 — _parse_command 返回 5 元组 (cmd, desc, device_id, device_type, speed)
"""

import unittest
import sys
import os
import pytest

pytest.skip("legacy test suite: replaced by stdin English parser", allow_module_level=True)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from voice_controller import ServoVoiceController


class MockController(ServoVoiceController):
    """测试专用控制器：跳过 Whisper 和 TTS"""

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

    def _setup_tts(self):
        pass

    def _load_whisper_model(self):
        pass


class TestExtractServoId(unittest.TestCase):
    """测试 _extract_servo_id"""

    def setUp(self):
        self.ctrl = MockController()

    def test_chinese_ordinal_with_prefix(self):
        """舵机一/二号"""
        self.assertEqual(self.ctrl._extract_servo_id("舵机一顺时针30度"), 0)
        self.assertEqual(self.ctrl._extract_servo_id("舵机二号转到90度"), 1)
        self.assertIsNone(self.ctrl._extract_servo_id("舵机三号归零"))
        self.assertIsNone(self.ctrl._extract_servo_id("舵机四号逆时针15度"))

    def test_arabic_number(self):
        """舵机1/2"""
        self.assertEqual(self.ctrl._extract_servo_id("舵机1顺时针30度"), 0)
        self.assertEqual(self.ctrl._extract_servo_id("舵机2转到90度"), 1)
        self.assertIsNone(self.ctrl._extract_servo_id("舵机3归零"))
        self.assertIsNone(self.ctrl._extract_servo_id("舵机4逆时针15度"))

    def test_no_prefix(self):
        """一号/二号 (无前缀)"""
        self.assertEqual(self.ctrl._extract_servo_id("一号顺时针30度"), 0)
        self.assertEqual(self.ctrl._extract_servo_id("二号转到90度"), 1)

    def test_two_variants(self):
        """两 → 1 (同二)"""
        self.assertEqual(self.ctrl._extract_servo_id("舵机两顺时针30度"), 1)

    def test_no_servo_id(self):
        """无舵机编号 → None"""
        self.assertIsNone(self.ctrl._extract_servo_id("顺时针30度"))
        self.assertIsNone(self.ctrl._extract_servo_id("归零"))
        self.assertIsNone(self.ctrl._extract_servo_id("转到90度"))

    def test_batch_keywords_no_id(self):
        """批量关键词 → None"""
        self.assertIsNone(self.ctrl._extract_servo_id("全部归零"))
        self.assertIsNone(self.ctrl._extract_servo_id("汇报状态"))


class TestServoIdToCn(unittest.TestCase):
    """测试 _servo_id_to_cn"""

    def setUp(self):
        self.ctrl = MockController()

    def test_valid_ids(self):
        self.assertEqual(self.ctrl._servo_id_to_cn(0), '一')
        self.assertEqual(self.ctrl._servo_id_to_cn(1), '二')

    def test_invalid_id(self):
        self.assertEqual(self.ctrl._servo_id_to_cn(-1), '-1')
        self.assertEqual(self.ctrl._servo_id_to_cn(2), '2')


class TestParseCommand(unittest.TestCase):
    """测试 _parse_command — 默认指令统一输出 V2 三段式 + 5 元组"""

    def setUp(self):
        self.ctrl = MockController()

    def test_relative_cw(self):
        """顺时针"""
        result = self.ctrl._parse_command("顺时针转30度")
        self.assertEqual(result, ('R,0,30', '顺时针转动 30 度', 0, 'servo', None))

    def test_relative_ccw(self):
        """逆时针"""
        result = self.ctrl._parse_command("逆时针转45度")
        self.assertEqual(result, ('L,0,45', '逆时针转动 45 度', 0, 'servo', None))

    def test_absolute(self):
        """转到"""
        result = self.ctrl._parse_command("转到90度")
        self.assertEqual(result, ('A,0,90', '转到 90 度', 0, 'servo', None))

    def test_home(self):
        """归零"""
        result = self.ctrl._parse_command("归零")
        self.assertEqual(result, ('H,0,0', '归零', 0, 'servo', None))

    def test_home_variants(self):
        """回零/复位/重置"""
        self.assertEqual(self.ctrl._parse_command("回零"), ('H,0,0', '归零', 0, 'servo', None))
        self.assertEqual(self.ctrl._parse_command("复位"), ('H,0,0', '归零', 0, 'servo', None))

    def test_middle(self):
        """转到中间"""
        result = self.ctrl._parse_command("转到中间")
        self.assertEqual(result, ('A,0,90', '转到 90 度', 0, 'servo', None))

    def test_right(self):
        """向右 = 顺时针"""
        result = self.ctrl._parse_command("向右转30度")
        self.assertEqual(result, ('R,0,30', '顺时针转动 30 度', 0, 'servo', None))

    def test_left(self):
        """向左 = 逆时针"""
        result = self.ctrl._parse_command("向左转30度")
        self.assertEqual(result, ('L,0,30', '逆时针转动 30 度', 0, 'servo', None))

    def test_short_number(self):
        """纯数字 (短文本)"""
        result = self.ctrl._parse_command("90")
        self.assertEqual(result, ('A,0,90', '转到 90 度', 0, 'servo', None))

    def test_traditional_chinese_note(self):
        """注: _parse_command 不处理繁简转换，由上层 t2s.convert() 处理"""
        self.assertIsNotNone(self.ctrl._parse_command("顺时针转30度"))


class TestParseCommandMultiServo(unittest.TestCase):
    """测试 _parse_command — 多舵机 (V2)"""

    def setUp(self):
        self.ctrl = MockController()

    def test_servo_1_cw(self):
        """舵机一号顺时针"""
        result = self.ctrl._parse_command("舵机一号顺时针转30度")
        self.assertEqual(result, ('R,0,30', '一号舵机顺时针转动 30 度', 0, 'servo', None))

    def test_servo_2_absolute(self):
        """舵机二号转到"""
        result = self.ctrl._parse_command("舵机2转到90度")
        self.assertEqual(result, ('A,1,90', '二号舵机转到 90 度', 1, 'servo', None))

    def test_servo_2_middle(self):
        """舵机二号转到中间"""
        result = self.ctrl._parse_command("舵机二号转到中间")
        self.assertEqual(result, ('A,1,90', '二号舵机转到 90 度', 1, 'servo', None))

    def test_servo_with_right(self):
        """舵机二号向右"""
        result = self.ctrl._parse_command("舵机2向右30度")
        self.assertEqual(result, ('R,1,30', '二号舵机顺时针转动 30 度', 1, 'servo', None))

    def test_servo_1_large_angle(self):
        """1号向右150度 — 编号数字不应误取为角度"""
        result = self.ctrl._parse_command("1号向右150度")
        self.assertEqual(result, ('R,0,150', '一号舵机顺时针转动 150 度', 0, 'servo', None))

    def test_servo_3_not_recognized(self):
        """舵机三号不再是有效 ID"""
        result = self.ctrl._parse_command("舵机三号归零")
        self.assertEqual(result, ('H,0,0', '归零', 0, 'servo', None))


class TestParseCommandBatch(unittest.TestCase):
    """测试 _parse_command — 批量指令"""

    def setUp(self):
        self.ctrl = MockController()

    def test_batch_home(self):
        """全部归零"""
        result = self.ctrl._parse_command("全部归零")
        self.assertEqual(result, ('D,0', '所有设备已归零', -1, 'batch', None))

    def test_batch_home_variants(self):
        """所有归零/回零"""
        self.assertEqual(self.ctrl._parse_command("所有归零"), ('D,0', '所有设备已归零', -1, 'batch', None))
        self.assertEqual(self.ctrl._parse_command("全部回零"), ('D,0', '所有设备已归零', -1, 'batch', None))

    def test_batch_to_angle(self):
        """全部归位"""
        result = self.ctrl._parse_command("全部归位")
        self.assertEqual(result, ('D,90', '所有设备归位', -1, 'batch', None))

    def test_query_all(self):
        """汇报状态 → E (V3 查询所有设备)"""
        result = self.ctrl._parse_command("汇报状态")
        self.assertEqual(result, ('E', '查询所有设备状态', -1, 'batch', None))

    def test_query_all_variants(self):
        """所有状态 → E, 舵机状态/状态 → Q"""
        self.assertEqual(self.ctrl._parse_command("所有状态"), ('E', '查询所有设备状态', -1, 'batch', None))
        self.assertEqual(self.ctrl._parse_command("舵机状态"), ('Q', '查询舵机状态', -1, 'batch', None))
        self.assertEqual(self.ctrl._parse_command("状态"), ('Q', '查询舵机状态', -1, 'batch', None))

    def test_stop_all(self):
        """所有停止 → F"""
        result = self.ctrl._parse_command("所有停止")
        self.assertEqual(result, ('F', '所有步进已停止', -1, 'batch', None))


class TestParseCommandStatusQuery(unittest.TestCase):
    """测试 S 状态查询统一为三段式"""

    def setUp(self):
        self.ctrl = MockController()

    def test_status_query_servo_0(self):
        """S 查询默认舵机"""
        result = self.ctrl._parse_command("查询一号状态")
        self.assertIsNone(result)


if __name__ == '__main__':
    unittest.main()
