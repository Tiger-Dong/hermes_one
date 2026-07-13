import unittest
from unittest.mock import MagicMock, patch
import pytest

pytest.skip("legacy LLM parser tests are out of scope for stdin-only controller", allow_module_level=True)
from src.llm_parser import LLMCommandParser


class TestLLMCommandParserInit(unittest.TestCase):
    def test_fallback_when_server_unreachable(self):
        """MLX server 不可用时标记 unavailable"""
        parser = LLMCommandParser(base_url="http://localhost:99999/v1")
        self.assertFalse(parser.available)
        self.assertIsNone(parser.client)


class TestLLMCommandParserParseJSON(unittest.TestCase):
    def setUp(self):
        self.parser = LLMCommandParser.__new__(LLMCommandParser)
        self.parser.available = True

    def test_parse_single_servo_command(self):
        json_str = '{"commands":[{"action":"A","device_id":0,"device_type":"servo","value":90,"speed":null,"msg":"一号舵机已转到90度"}]}'
        results = self.parser._parse_json_response(json_str, "转到90度")
        self.assertEqual(len(results), 1)
        self.assertEqual(
            results[0],
            ("A,0,90", "一号舵机已转到90度", 0, "servo", None),
        )

    def test_parse_stepper_stop(self):
        json_str = '{"commands":[{"action":"Z","device_id":0,"device_type":"stepper","value":0,"speed":null,"msg":"步进已停止"}]}'
        results = self.parser._parse_json_response(json_str, "步进停止")
        self.assertEqual(results[0], ("Z,0,0", "步进已停止", 0, "stepper", None))

    def test_parse_batch_home(self):
        json_str = '{"commands":[{"action":"D","device_id":-1,"device_type":"batch","value":0,"speed":null,"msg":"所有设备已归零"}]}'
        results = self.parser._parse_json_response(json_str, "全部归零")
        self.assertEqual(
            results[0], ("D,0", "所有设备已归零", -1, "batch", None)
        )

    def test_parse_multiple_commands(self):
        json_str = '{"commands":[{"action":"A","device_id":0,"device_type":"servo","value":90,"speed":null,"msg":"一号舵机已转到90度"},{"action":"X","device_id":0,"device_type":"stepper","value":1,"speed":5,"msg":"一号步进开始正转"}]}'
        results = self.parser._parse_json_response(
            json_str, "一号舵机90度，一号步进正转"
        )
        self.assertEqual(len(results), 2)

    def test_invalid_json_returns_none(self):
        results = self.parser._parse_json_response("not json", "test")
        self.assertIsNone(results)

    def test_empty_commands_returns_none(self):
        json_str = '{"commands":[]}'
        results = self.parser._parse_json_response(json_str, "test")
        self.assertIsNone(results)

    def test_markdown_code_fence_stripped(self):
        """LLM 返回带 markdown code fence 时正确解析"""
        content = "```json\n{\"commands\":[{\"action\":\"A\",\"device_id\":0,\"device_type\":\"servo\",\"value\":45,\"speed\":null,\"msg\":\"已转到45度\"}]}\n```"
        results = self.parser._parse_json_response(content, "转到45度")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0][0], "A,0,45")


class TestBuildSerialCommand(unittest.TestCase):
    def setUp(self):
        self.parser = LLMCommandParser.__new__(LLMCommandParser)

    def test_servo_abs(self):
        self.assertEqual(
            self.parser._build_serial_command("A", 0, "servo", 90, None), "A,0,90"
        )

    def test_stepper_stop(self):
        self.assertEqual(
            self.parser._build_serial_command("Z", 0, "stepper", 0, None), "Z,0,0"
        )

    def test_stepper_continuous(self):
        self.assertEqual(
            self.parser._build_serial_command("X", 0, "stepper", 1, 8), "X,0,1,8"
        )

    def test_batch_home(self):
        self.assertEqual(
            self.parser._build_serial_command("D", -1, "batch", 0, None), "D,0"
        )

    def test_batch_query(self):
        self.assertEqual(
            self.parser._build_serial_command("E", -1, "batch", 0, None), "E"
        )


if __name__ == "__main__":
    unittest.main()
