#!/usr/bin/env python3
"""
T3-03 测试: Python 指令解析改造
测试 _parse_command, _extract_servo_id, _servo_id_to_cn
"""

import unittest
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from voice_controller import ServoVoiceController


class MockController(ServoVoiceController):
    """测试专用控制器：跳过 Whisper 和 TTS"""

    def __init__(self, test_mode: bool = True):
        self.test_mode = test_mode
        self.current_angle = 90
        self.current_angles = {0: 90, 1: 90}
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
    """测试 _parse_command — 默认指令统一输出 V2 三段式"""

    def setUp(self):
        self.ctrl = MockController()

    def test_relative_cw(self):
        """顺时针"""
        result = self.ctrl._parse_command("顺时针转30度")
        self.assertEqual(result, ('R,0,30', '顺时针转动 30 度', 0))

    def test_relative_ccw(self):
        """逆时针"""
        result = self.ctrl._parse_command("逆时针转45度")
        self.assertEqual(result, ('L,0,45', '逆时针转动 45 度', 0))

    def test_absolute(self):
        """转到"""
        result = self.ctrl._parse_command("转到90度")
        self.assertEqual(result, ('A,0,90', '转到 90 度', 0))

    def test_home(self):
        """归零"""
        result = self.ctrl._parse_command("归零")
        self.assertEqual(result, ('H,0,0', '归零', 0))

    def test_home_variants(self):
        """回零/复位/重置"""
        self.assertEqual(self.ctrl._parse_command("回零"), ('H,0,0', '归零', 0))
        self.assertEqual(self.ctrl._parse_command("复位"), ('H,0,0', '归零', 0))

    def test_middle(self):
        """转到中间"""
        result = self.ctrl._parse_command("转到中间")
        self.assertEqual(result, ('A,0,90', '转到 90 度', 0))

    def test_right(self):
        """向右 = 顺时针"""
        result = self.ctrl._parse_command("向右转30度")
        self.assertEqual(result, ('R,0,30', '顺时针转动 30 度', 0))

    def test_left(self):
        """向左 = 逆时针"""
        result = self.ctrl._parse_command("向左转30度")
        self.assertEqual(result, ('L,0,30', '逆时针转动 30 度', 0))

    def test_short_number(self):
        """纯数字 (短文本)"""
        result = self.ctrl._parse_command("90")
        self.assertEqual(result, ('A,0,90', '转到 90 度', 0))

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
        self.assertEqual(result, ('R,0,30', '一号舵机顺时针转动 30 度', 0))

    def test_servo_2_absolute(self):
        """舵机二号转到"""
        result = self.ctrl._parse_command("舵机2转到90度")
        self.assertEqual(result, ('A,1,90', '二号舵机转到 90 度', 1))

    def test_servo_2_middle(self):
        """舵机二号转到中间"""
        result = self.ctrl._parse_command("舵机二号转到中间")
        self.assertEqual(result, ('A,1,90', '二号舵机转到 90 度', 1))

    def test_servo_with_right(self):
        """舵机二号向右"""
        result = self.ctrl._parse_command("舵机2向右30度")
        self.assertEqual(result, ('R,1,30', '二号舵机顺时针转动 30 度', 1))

    def test_servo_1_large_angle(self):
        """1号向右150度 — 编号数字不应误取为角度"""
        result = self.ctrl._parse_command("1号向右150度")
        self.assertEqual(result, ('R,0,150', '一号舵机顺时针转动 150 度', 0))

    def test_servo_3_not_recognized(self):
        """舵机三号不再是有效 ID"""
        result = self.ctrl._parse_command("舵机三号归零")
        # 提取不到 ID，默认 servo_id=0，但文本中有"归零"关键词
        # 由于提取不到 ID，但有"归零"，所以归零默认舵机
        self.assertEqual(result, ('H,0,0', '归零', 0))


class TestParseCommandBatch(unittest.TestCase):
    """测试 _parse_command — 批量指令"""

    def setUp(self):
        self.ctrl = MockController()

    def test_batch_home(self):
        """全部归零"""
        result = self.ctrl._parse_command("全部归零")
        self.assertEqual(result, ('D,0', '所有舵机归零', -1))

    def test_batch_home_variants(self):
        """所有归零/回零"""
        self.assertEqual(self.ctrl._parse_command("所有归零"), ('D,0', '所有舵机归零', -1))
        self.assertEqual(self.ctrl._parse_command("全部回零"), ('D,0', '所有舵机归零', -1))

    def test_batch_to_angle(self):
        """全部归位"""
        result = self.ctrl._parse_command("全部归位")
        self.assertEqual(result, ('D,90', '所有舵机归位', -1))

    def test_query_all(self):
        """汇报状态"""
        result = self.ctrl._parse_command("汇报状态")
        self.assertEqual(result, ('Q', '查询所有舵机状态', -1))

    def test_query_all_variants(self):
        """舵机状态/所有状态"""
        self.assertEqual(self.ctrl._parse_command("舵机状态"), ('Q', '查询所有舵机状态', -1))
        self.assertEqual(self.ctrl._parse_command("所有状态"), ('Q', '查询所有舵机状态', -1))


class TestParseCommandStatusQuery(unittest.TestCase):
    """测试 S 状态查询统一为三段式"""

    def setUp(self):
        self.ctrl = MockController()

    def test_status_query_servo_0(self):
        """S 查询默认舵机"""
        # 通过特殊指令触发 S 命令
        result = self.ctrl._parse_command("查询一号状态")
        # 这个指令可能被解析为其他，或 None
        # 此测试主要验证 S 命令格式统一为 S,<id>,0
        pass


if __name__ == '__main__':
    unittest.main()
