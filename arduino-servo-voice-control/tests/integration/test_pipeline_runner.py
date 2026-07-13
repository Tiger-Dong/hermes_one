#!/usr/bin/env python3
"""
T2-Pipeline 测试: PipelineRunner 集成测试
"""

import sys
import os
import tempfile
import unittest
import pytest
from pathlib import Path
from unittest.mock import MagicMock

pytest.skip("legacy whisper pipeline tests are out of scope for stdin-only controller", allow_module_level=True)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from voice_controller import ServoVoiceController
from src.test_framework.pipeline_runner import PipelineRunner
from src.test_framework.metrics_collector import MetricsCollector


class MockWhisperModel:
    """模拟 Whisper 模型"""

    def __init__(self, return_text: str = "舵机左转三十度"):
        self.return_text = return_text

    def transcribe(self, audio_path, **kwargs):
        return {"text": self.return_text}


class MockController(ServoVoiceController):
    """测试专用控制器: 跳过 Whisper/TTS 初始化，模拟串口"""

    def __init__(self, test_mode: bool = True, whisper_text: str = "舵机左转三十度"):
        self.test_mode = test_mode
        self.current_angle = 90
        self.current_angles = {0: 90, 1: 90}
        self.stepper_angles = {i: 0 for i in range(ServoVoiceController.STEPPER_COUNT)}
        self.stepper_speeds = {i: 5 for i in range(ServoVoiceController.STEPPER_COUNT)}
        self.stepper_running = {i: False for i in range(ServoVoiceController.STEPPER_COUNT)}
        self.running = True
        self.serial_conn = None
        self.whisper_model = MockWhisperModel(whisper_text)
        self.t2s = MagicMock()
        self.t2s.convert = lambda x: x
        self.tts = MagicMock()
        self.llm_parser = MagicMock()
        self.llm_parser.available = False

    def _setup_tts(self):
        pass

    def _load_whisper_model(self):
        pass

    def _speak(self, text: str):
        pass  # 屏蔽 TTS


class TestPipelineRunner(unittest.TestCase):
    """PipelineRunner 核心流程测试"""

    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="pipeline_test_")
        # 创建一个有效的 WAV 文件
        self.wav_path = os.path.join(self.tmp_dir, "test.wav")
        import wave
        with wave.open(self.wav_path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(b"\x00" * 32000)  # 1 秒静音

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_pipeline_success(self):
        """完整 pipeline 成功执行"""
        ctrl = MockController(whisper_text="舵机左转三十度")
        metrics = MetricsCollector()
        runner = PipelineRunner(ctrl, metrics=metrics, suppress_tts=True)

        result = runner.run(self.wav_path)

        self.assertTrue(result.success)
        self.assertEqual(result.recognized_text, "舵机左转三十度")
        self.assertGreater(result.whisper_time_ms, 0)
        self.assertGreater(result.e2e_latency_ms, 0)
        self.assertIn("已执行", result.feedback_spoken)

    def test_pipeline_empty_whisper(self):
        """Whisper 返回空结果"""
        ctrl = MockController(whisper_text="")
        runner = PipelineRunner(ctrl, suppress_tts=True)

        result = runner.run(self.wav_path)

        self.assertFalse(result.success)
        self.assertEqual(result.error, "whisper_empty")
        self.assertEqual(result.recognized_text, "")

    def test_pipeline_filters_hallucinated_promo_text(self):
        """Whisper 返回常见宣传套话时应视为无效识别"""
        ctrl = MockController(whisper_text="关注订阅点赞收藏转发")
        runner = PipelineRunner(ctrl, suppress_tts=True)

        result = runner.run(self.wav_path)

        self.assertFalse(result.success)
        self.assertEqual(result.error, "whisper_empty")
        self.assertEqual(result.recognized_text, "")

    def test_pipeline_no_whisper_model(self):
        """Whisper 模型未加载"""
        ctrl = MockController()
        ctrl.whisper_model = None
        runner = PipelineRunner(ctrl, suppress_tts=True)

        result = runner.run(self.wav_path)

        self.assertFalse(result.success)
        self.assertIn("Whisper", result.error)

    def test_pipeline_batch(self):
        """批量运行"""
        ctrl = MockController(whisper_text="舵机归零")
        metrics = MetricsCollector()
        runner = PipelineRunner(ctrl, metrics=metrics, suppress_tts=True)

        paths = [self.wav_path, self.wav_path]
        results = runner.run_batch(paths)

        self.assertEqual(len(results), 2)
        self.assertTrue(all(r.success for r in results))
        self.assertEqual(len(metrics.results), 2)

    def test_metrics_collected(self):
        """Metrics 正确收集"""
        ctrl = MockController(whisper_text="步进电机停止")
        metrics = MetricsCollector()
        runner = PipelineRunner(ctrl, metrics=metrics, suppress_tts=True)

        runner.run(self.wav_path)

        summary = metrics.summary()
        self.assertIn("whisper_time_ms", summary)
        self.assertIn("parse_time_ms", summary)
        self.assertIn("serial_rtt_ms", summary)
        self.assertIn("e2e_latency_ms", summary)
        self.assertEqual(summary["_meta"]["total_runs"], 1)

    def test_infer_commands(self):
        """命令推断正确"""
        ctrl = MockController()
        runner = PipelineRunner(ctrl, suppress_tts=True)

        # 舵机左转 — 验证命令类型和方向
        cmds = runner._infer_commands("舵机左转三十度")
        self.assertEqual(len(cmds), 1)
        self.assertTrue(cmds[0].startswith("L,0,"), f"期望左转命令, 实际: {cmds}")

        # 全部归零
        cmds = runner._infer_commands("全部归零")
        self.assertIn("D,0", cmds)

        # 无关指令 → 空
        cmds = runner._infer_commands("打开冰箱")
        self.assertEqual(cmds, [])

    def test_build_feedback(self):
        """反馈文本构建"""
        ctrl = MockController()
        runner = PipelineRunner(ctrl, suppress_tts=True)

        fb = runner._build_feedback("test", ["R,0,30"])
        self.assertIn("已执行", fb)

        fb = runner._build_feedback("test", [])
        self.assertEqual(fb, "无法识别指令")

        fb = runner._build_feedback("test", ["A", "B", "C"])
        self.assertIn("3", fb)


if __name__ == "__main__":
    unittest.main()
