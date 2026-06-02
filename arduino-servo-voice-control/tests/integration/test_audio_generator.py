#!/usr/bin/env python3
"""
T1 测试: 音频生成器
验证 pyttsx3 TTS 音频生成、格式转换、缓存机制
"""

import sys
import os
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from src.test_framework.audio_generator import (
    TTSAudioGenerator,
    VoiceCommand,
    TEST_COMMANDS,
)


class TestAudioGeneratorUnit(unittest.TestCase):
    """AudioGenerator 单元测试"""

    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="audio_test_")
        self.gen = TTSAudioGenerator(output_dir=self.tmp_dir, voice_index=0)

    def tearDown(self):
        # 清理临时文件
        import shutil
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_hash_deterministic(self):
        """同一文本生成相同 hash"""
        h1 = self.gen._audio_hash("测试文本")
        h2 = self.gen._audio_hash("测试文本")
        self.assertEqual(h1, h2)
        h3 = self.gen._audio_hash("不同文本")
        self.assertNotEqual(h1, h3)

    def test_cached_path_format(self):
        """缓存路径包含 hash 和 .wav 扩展名"""
        path = self.gen._cached_path("舵机左转")
        self.assertTrue(str(path).endswith(".wav"))
        self.assertIn("_", path.stem)

    def test_generate_single_creates_file(self):
        """生成单个音频文件"""
        cmd = TEST_COMMANDS[0]
        path = self.gen.generate_single(cmd)
        self.assertTrue(path.exists(), f"音频未生成: {path}")
        self.assertGreater(path.stat().st_size, 0)

    def test_generate_single_uses_cache(self):
        """缓存机制: 第二次生成直接返回缓存"""
        cmd = TEST_COMMANDS[0]
        path1 = self.gen.generate_single(cmd)
        mtime1 = path1.stat().st_mtime
        path2 = self.gen.generate_single(cmd)
        mtime2 = path2.stat().st_mtime
        self.assertEqual(path1, path2)
        self.assertEqual(mtime1, mtime2)

    def test_generate_single_force_regenerate(self):
        """force=True 时强制重新生成"""
        cmd = TEST_COMMANDS[0]
        path1 = self.gen.generate_single(cmd)
        mtime1 = path1.stat().st_mtime
        import time
        time.sleep(0.1)
        path2 = self.gen.generate_single(cmd, force=True)
        mtime2 = path2.stat().st_mtime
        self.assertEqual(path1, path2)
        self.assertGreater(mtime2, mtime1)

    def test_validate_audio(self):
        """验证音频格式"""
        cmd = TEST_COMMANDS[0]
        path = self.gen.generate_single(cmd)
        info = self.gen.validate_audio(path)
        self.assertIn("valid", info)
        self.assertIn("duration_sec", info)
        self.assertGreater(info["duration_sec"], 0)
        # 有 ffmpeg 时应该是 16kHz 单声道
        if info.get("framerate") == 16000:
            self.assertTrue(info["valid"])

    def test_generate_all(self):
        """批量生成所有音频"""
        paths = self.gen.generate_all()
        self.assertEqual(len(paths), len(TEST_COMMANDS))
        for p in paths:
            self.assertTrue(p.exists())

    def test_list_generated(self):
        """列出已生成音频"""
        self.gen.generate_single(TEST_COMMANDS[0])
        files = self.gen.list_generated()
        self.assertEqual(len(files), 1)

    def test_clean_cache(self):
        """清理缓存"""
        self.gen.generate_single(TEST_COMMANDS[0])
        self.assertGreater(len(self.gen.list_generated()), 0)
        self.gen.clean_cache()
        self.assertEqual(len(self.gen.list_generated()), 0)


class TestTestCommands(unittest.TestCase):
    """测试指令数据集验证"""

    def test_commands_not_empty(self):
        self.assertGreater(len(TEST_COMMANDS), 0)

    def test_categories_complete(self):
        """覆盖所有预期类别"""
        categories = {c.category for c in TEST_COMMANDS}
        expected = {
            "correct_servo",
            "correct_stepper",
            "correct_batch",
            "error_irrelevant",
            "error_oob",
            "error_ambiguous",
        }
        self.assertTrue(expected.issubset(categories), f"缺少类别: {expected - categories}")

    def test_correct_commands_have_action(self):
        """正确指令必须有 expected_action"""
        for cmd in TEST_COMMANDS:
            if cmd.category.startswith("correct"):
                self.assertIsNotNone(
                    cmd.expected_action,
                    f"{cmd.text} 应该有 expected_action"
                )


if __name__ == "__main__":
    unittest.main()
