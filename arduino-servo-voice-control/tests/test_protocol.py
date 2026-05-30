#!/usr/bin/env python3
"""
Arduino 固件协议模拟器 & 测试
模拟 Arduino 端的串口协议 V2 行为，用于在无硬件环境下测试 Python 控制端。
"""

import unittest
import io
import sys
from typing import List, Optional


class ArduinoProtocolMock:
    """模拟 Arduino 固件的串口协议行为（不含 Servo 硬件驱动）"""

    SERVO_COUNT = 4
    SERVO_MIN = 0
    SERVO_MAX = 180
    SERVO_INIT = 90

    def __init__(self):
        self.current_angle = [self.SERVO_INIT] * self.SERVO_COUNT
        self.output = io.StringIO()

    def process(self, cmd: str) -> str:
        """处理一条串口命令，返回响应"""
        self.output.truncate(0)
        self.output.seek(0)

        old_stdout = sys.stdout
        sys.stdout = self.output

        try:
            self._process_command(cmd.strip())
        finally:
            sys.stdout = old_stdout

        return self.output.getvalue().strip()

    def _println(self, text: str):
        """模拟 Serial.println"""
        sys.stdout.write(text + '\n')

    def _print(self, text: str):
        """模拟 Serial.print"""
        sys.stdout.write(text)

    def _process_command(self, cmd: str):
        """完全复刻 Arduino processCommand 逻辑"""
        if len(cmd) < 1:
            self._println("ERR,01")
            return

        action = cmd[0]

        # Q: 查询所有状态
        if action == 'Q':
            self._send_all_status()
            return

        # D: 批量操作
        if action == 'D':
            first_comma = self._find_comma(cmd, 1)
            if first_comma == -1:
                self._println("ERR,02")
                return
            angle = int(cmd[first_comma + 1:])
            self._execute_batch(angle)
            return

        # 解析逗号
        first_comma = self._find_comma(cmd, 1)
        if first_comma == -1:
            self._println("ERR,02")
            return

        second_comma = self._find_comma(cmd, first_comma + 1)

        if second_comma != -1:
            # V2: action,id,value
            servo_id = int(cmd[first_comma + 1:second_comma])
            value = int(cmd[second_comma + 1:])
        else:
            # V1: action,value (默认舵机 #0)
            servo_id = 0
            value = int(cmd[first_comma + 1:])

        # S 命令特殊处理: V1 格式时 value 参数即为舵机 ID
        if action == 'S':
            if second_comma == -1:
                servo_id = value  # S,2 中的 2 是舵机 ID
            # 检查 ID 范围
            if servo_id < 0 or servo_id >= self.SERVO_COUNT:
                self._println("ERR,03")
                return
            self._send_single_status(servo_id)
            return

        # 检查 ID 范围
        if servo_id < 0 or servo_id >= self.SERVO_COUNT:
            self._println("ERR,03")
            return

        self._execute_single(servo_id, action, value)

    def _find_comma(self, s: str, start: int) -> int:
        for i in range(start, len(s)):
            if s[i] == ',':
                return i
        return -1

    def _execute_single(self, servo_id: int, action: str, value: int):
        target = self.current_angle[servo_id]

        if action == 'R':
            target = self.current_angle[servo_id] - value
        elif action == 'L':
            target = self.current_angle[servo_id] + value
        elif action == 'A':
            target = value
        elif action == 'H':
            target = 0
        else:
            self._println("ERR,04")
            return

        target = max(self.SERVO_MIN, min(self.SERVO_MAX, target))
        self.current_angle[servo_id] = target
        self._print(f"OK,{servo_id},{target}")
        self._println("")

    def _execute_batch(self, angle: int):
        for i in range(self.SERVO_COUNT):
            self.current_angle[i] = angle
        self._send_all_status()

    def _send_single_status(self, servo_id: int):
        self._print(f"OK,{servo_id},{self.current_angle[servo_id]}")
        self._println("")

    def _send_all_status(self):
        parts = [f"{i}:{self.current_angle[i]}" for i in range(self.SERVO_COUNT)]
        self._println("ALL," + ",".join(parts))

    def get_angles(self) -> List[int]:
        return self.current_angle.copy()


# ─── 测试用例 ───

class TestArduinoProtocol(unittest.TestCase):
    """协议 V2 测试 — 模拟 Arduino 端行为"""

    def setUp(self):
        self.mock = ArduinoProtocolMock()

    # ── 基本协议格式 ──

    def test_v1_format_default_to_servo_0(self):
        """V1 格式默认控制 0 号舵机"""
        resp = self.mock.process("R,30")
        self.assertEqual(resp, "OK,0,60")
        self.assertEqual(self.mock.get_angles(), [60, 90, 90, 90])

    def test_v2_format_explicit_servo_id(self):
        """V2 格式指定舵机 ID"""
        resp = self.mock.process("R,1,30")
        self.assertEqual(resp, "OK,1,60")
        self.assertEqual(self.mock.get_angles(), [90, 60, 90, 90])

    def test_v2_format_servo_2(self):
        """指定 2 号舵机"""
        resp = self.mock.process("A,2,45")
        self.assertEqual(resp, "OK,2,45")
        self.assertEqual(self.mock.get_angles(), [90, 90, 45, 90])

    def test_v2_format_servo_3(self):
        """指定 3 号舵机"""
        resp = self.mock.process("L,3,20")
        self.assertEqual(resp, "OK,3,110")
        self.assertEqual(self.mock.get_angles(), [90, 90, 90, 110])

    # ── 相对旋转 ──

    def test_relative_cw(self):
        """相对顺时针 (R) — 角度减小"""
        self.mock.current_angle[0] = 120
        resp = self.mock.process("R,0,30")
        self.assertEqual(resp, "OK,0,90")

    def test_relative_ccw(self):
        """相对逆时针 (L) — 角度增大"""
        self.mock.current_angle[1] = 60
        resp = self.mock.process("L,1,30")
        self.assertEqual(resp, "OK,1,90")

    # ── 绝对角度 ──

    def test_absolute_angle(self):
        """绝对角度 (A)"""
        self.mock.current_angle[2] = 30
        resp = self.mock.process("A,2,150")
        self.assertEqual(resp, "OK,2,150")

    # ── 归零 ──

    def test_home_single(self):
        """单个舵机归零 (H)"""
        self.mock.current_angle[1] = 120
        resp = self.mock.process("H,1,0")
        self.assertEqual(resp, "OK,1,0")

    def test_home_v1_default(self):
        """V1 格式归零默认 0 号"""
        self.mock.current_angle[0] = 120
        resp = self.mock.process("H,0")
        self.assertEqual(resp, "OK,0,0")

    # ── 角度范围限制 ──

    def test_angle_clamp_underflow(self):
        """角度不能低于 0"""
        self.mock.current_angle[0] = 10
        resp = self.mock.process("R,0,50")
        self.assertEqual(resp, "OK,0,0")

    def test_angle_clamp_overflow(self):
        """角度不能高于 180"""
        self.mock.current_angle[3] = 170
        resp = self.mock.process("L,3,50")
        self.assertEqual(resp, "OK,3,180")

    # ── 批量操作 ──

    def test_batch_home(self):
        """全部归零 (D,0)"""
        self.mock.current_angle = [10, 45, 90, 135]
        resp = self.mock.process("D,0")
        self.assertEqual(resp, "ALL,0:0,1:0,2:0,3:0")

    def test_batch_to_angle(self):
        """全部归位到指定角度 (D,90)"""
        self.mock.current_angle = [0, 45, 135, 180]
        resp = self.mock.process("D,90")
        self.assertEqual(resp, "ALL,0:90,1:90,2:90,3:90")

    # ── 状态查询 ──

    def test_query_single(self):
        """查询单个舵机状态 (S)"""
        self.mock.current_angle[2] = 45
        resp = self.mock.process("S,2")
        self.assertEqual(resp, "OK,2,45")

    def test_query_single_v1_default(self):
        """V1 格式查询默认 0 号"""
        self.mock.current_angle[0] = 60
        resp = self.mock.process("S,0")
        self.assertEqual(resp, "OK,0,60")

    def test_query_all(self):
        """查询所有舵机状态 (Q)"""
        self.mock.current_angle = [10, 45, 90, 135]
        resp = self.mock.process("Q")
        self.assertEqual(resp, "ALL,0:10,1:45,2:90,3:135")

    # ── 错误处理 ──

    def test_err_empty(self):
        """空命令"""
        resp = self.mock.process("")
        self.assertEqual(resp, "ERR,01")

    def test_err_no_comma(self):
        """缺少逗号"""
        resp = self.mock.process("R30")
        self.assertEqual(resp, "ERR,02")

    def test_err_servo_id_out_of_range(self):
        """舵机 ID 越界"""
        resp = self.mock.process("R,5,30")
        self.assertEqual(resp, "ERR,03")

    def test_err_negative_servo_id(self):
        """舵机 ID 为负数"""
        resp = self.mock.process("R,-1,30")
        self.assertEqual(resp, "ERR,03")

    def test_err_unknown_action(self):
        """未知动作类型"""
        resp = self.mock.process("X,0,30")
        self.assertEqual(resp, "ERR,04")

    # ── 向后兼容 ──

    def test_v1_commands_still_work(self):
        """V1 命令完全兼容"""
        # 这些是 V1 的命令格式
        self.mock.process("R,30")
        self.assertEqual(self.mock.current_angle[0], 60)

        self.mock.process("L,20")
        self.assertEqual(self.mock.current_angle[0], 80)

        self.mock.process("A,45")
        self.assertEqual(self.mock.current_angle[0], 45)

        self.mock.process("H,0")
        self.assertEqual(self.mock.current_angle[0], 0)

    def test_multi_servo_independent(self):
        """多舵机独立控制"""
        self.mock.process("A,0,10")
        self.mock.process("A,1,45")
        self.mock.process("A,2,90")
        self.mock.process("A,3,135")
        self.assertEqual(self.mock.get_angles(), [10, 45, 90, 135])

        # 只改 1 号，不影响其他
        self.mock.process("R,1,10")
        self.assertEqual(self.mock.get_angles(), [10, 35, 90, 135])


class TestServoIdParsing(unittest.TestCase):
    """测试舵机编号识别逻辑（Python 端的解析规则）"""

    def _extract_servo_id(self, text: str):
        """复刻 Python 端将要从语音文本中提取舵机 ID 的逻辑"""
        import re

        text = re.sub(r'[，。？！、；：""\'" ]+', ' ', text.lower().strip())
        text = re.sub(r'\s+', ' ', text)

        # 中文数字映射
        cn_num_map = {'一': 0, '二': 1, '两': 1, '三': 2, '四': 3}

        # 模式 1: "舵机X" (X 为中文数字)
        m = re.search(r'舵机(一|二|两|三|四)', text)
        if m:
            return cn_num_map[m.group(1)]

        # 模式 2: "舵机1/2/3/4" (阿拉伯数字)
        m = re.search(r'舵机([1-4])', text)
        if m:
            return int(m.group(1)) - 1

        # 模式 3: "X号" (无前缀)
        m = re.search(r'(一|二|两|三|四)号', text)
        if m:
            return cn_num_map[m.group(1)]

        return None  # 未识别，使用默认

    def test_chinese_ordinal(self):
        """中文序数词"""
        self.assertEqual(self._extract_servo_id("舵机一号顺时针30度"), 0)
        self.assertEqual(self._extract_servo_id("舵机二号转到90度"), 1)
        self.assertEqual(self._extract_servo_id("舵机三号归零"), 2)
        self.assertEqual(self._extract_servo_id("舵机四号逆时针15度"), 3)

    def test_arabic_number(self):
        """阿拉伯数字"""
        self.assertEqual(self._extract_servo_id("舵机1顺时针30度"), 0)
        self.assertEqual(self._extract_servo_id("舵机2转到90度"), 1)
        self.assertEqual(self._extract_servo_id("舵机3归零"), 2)
        self.assertEqual(self._extract_servo_id("舵机4逆时针15度"), 3)

    def test_no_prefix(self):
        """无前缀模式"""
        self.assertEqual(self._extract_servo_id("一号顺时针30度"), 0)
        self.assertEqual(self._extract_servo_id("二号转到90度"), 1)

    def test_default_when_no_id(self):
        """无编号时使用默认"""
        self.assertIsNone(self._extract_servo_id("顺时针30度"))
        self.assertIsNone(self._extract_servo_id("归零"))
        self.assertIsNone(self._extract_servo_id("转到90度"))

    def test_batch_keywords_no_id(self):
        """批量关键词不提取舵机 ID"""
        self.assertIsNone(self._extract_servo_id("全部归零"))
        self.assertIsNone(self._extract_servo_id("汇报状态"))


if __name__ == '__main__':
    unittest.main()
