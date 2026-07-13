import unittest
from unittest.mock import patch, MagicMock
import pytest

pytest.skip("legacy LLM integration tests are out of scope for stdin-only controller", allow_module_level=True)

from voice_controller import ServoVoiceController


class TestLLMIntegration(unittest.TestCase):
    """测试 LLM 解析集成到 voice_controller 的完整链路"""

    def setUp(self):
        self.ctrl = ServoVoiceController(test_mode=True)

    @patch("voice_controller.LLMCommandParser")
    def test_llm_available_uses_llm(self, MockParser):
        """LLM 可用时优先使用 LLM 解析"""
        mock_parser = MagicMock()
        mock_parser.available = True
        mock_parser.parse.return_value = [
            ("A,0,90", "已转到90度", 0, "servo", None)
        ]
        MockParser.return_value = mock_parser

        # Re-init with mocked parser
        self.ctrl.llm_parser = mock_parser
        self.ctrl._process_input("转到90度")
        mock_parser.parse.assert_called_once_with("转到90度")

    @patch("voice_controller.LLMCommandParser")
    def test_llm_unavailable_fallback_to_regex(self, MockParser):
        """LLM 不可用时 fallback 到正则解析"""
        mock_parser = MagicMock()
        mock_parser.available = False
        MockParser.return_value = mock_parser

        self.ctrl.llm_parser = mock_parser
        # 正则解析应该能处理 "转到90度"
        with patch.object(self.ctrl, "_speak") as mock_speak:
            self.ctrl._process_input("转到90度")
            # 确认正则解析成功执行
            mock_speak.assert_called()

    def test_execute_parsed_command_servo(self):
        """_execute_parsed_command 正确执行舵机命令"""
        self.ctrl.current_angles = {0: 90, 1: 90}
        self.ctrl._execute_parsed_command(
            ("A,0,45", "已转到45度", 0, "servo", None)
        )
        self.assertEqual(self.ctrl.current_angles[0], 45)

    def test_execute_parsed_command_stepper(self):
        """_execute_parsed_command 正确执行步进命令"""
        self.ctrl.stepper_angles = {i: 0 for i in range(ServoVoiceController.STEPPER_COUNT)}
        self.ctrl._execute_parsed_command(
            ("Z,0,0", "步进已停止", 0, "stepper", None)
        )
        self.assertFalse(self.ctrl.stepper_running[0])

    def test_execute_parsed_command_batch(self):
        """_execute_parsed_command 正确执行批量命令"""
        self.ctrl.current_angles = {0: 45, 1: 135}
        self.ctrl._execute_parsed_command(
            ("F", "所有步进已停止", -1, "batch", None)
        )
        self.assertFalse(self.ctrl.stepper_running[0])
        self.assertFalse(self.ctrl.stepper_running[1])


if __name__ == "__main__":
    unittest.main()
