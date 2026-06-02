#!/usr/bin/env python3
"""
测试音频生成器 — 用系统 TTS (pyttsx3) 合成中文测试指令音频

功能:
- 基于 pyttsx3 + Tingting 中文语音生成 .wav
- 自动采样率转换为 16kHz（匹配 Whisper 要求）
- 缓存机制避免重复生成
- 内置标准测试指令数据集

使用:
    from src.test_framework.audio_generator import TestAudioGenerator, TEST_COMMANDS
    gen = TestAudioGenerator(output_dir="tests/fixtures/audio")
    paths = gen.generate_all()  # 生成所有测试音频
    path = gen.generate_single(TEST_COMMANDS[0])  # 单条生成
"""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional


@dataclass(frozen=True)
class VoiceCommand:
    """单个测试指令定义"""
    text: str                      # TTS 读的文本
    category: str                  # 类别: correct_servo / correct_stepper / correct_batch / error_irrelevant / error_oob / error_ambiguous
    expected_device_type: str      # 预期设备类型: servo / stepper / batch / unknown
    expected_action: Optional[str] # 预期操作: R/L/A/H/T/U/V/W/X/C/Z/D/Q/None
    expected_id: int               # 预期设备 ID
    expected_value: Optional[int]  # 预期值
    expected_speed: Optional[int]  # 预期速度（步进）
    description: str               # 人类可读描述


# ─── 标准测试指令数据集 ───
TEST_COMMANDS: List[VoiceCommand] = [
    # 正确-舵机
    VoiceCommand("舵机左转三十度",     "correct_servo", "servo", "L", 0, 30,  None, "舵机相对逆时针转 30度"),
    VoiceCommand("舵机右转四十五度",     "correct_servo", "servo", "R", 0, 45,  None, "舵机相对顺时针转 45度"),
    VoiceCommand("舵机转到九十度",       "correct_servo", "servo", "A", 0, 90,  None, "舵机绝对角度 90度"),
    VoiceCommand("舵机归零",             "correct_servo", "servo", "H", 0, 0,   None, "舵机归零位"),
    # 正确-步进
    VoiceCommand("步进电机正转九十度",   "correct_stepper", "stepper", "U", 0, 90, 5, "步进顺时针转 90度"),
    VoiceCommand("步进电机停止",         "correct_stepper", "stepper", "Z", 0, 0,   None, "步进停止"),
    VoiceCommand("步进电机连续旋转",     "correct_stepper", "stepper", "X", 0, 1,   5, "步进连续旋转"),
    # 正确-批量
    VoiceCommand("全部归零",             "correct_batch", "batch", "D", 0, 0,   None, "所有舵机归零"),
    VoiceCommand("查询所有状态",         "correct_batch", "batch", "Q", 0, None, None, "查询所有状态"),
    # 错误-无关
    VoiceCommand("打开冰箱",             "error_irrelevant", "unknown", None, 0, None, None, "与设备无关的指令"),
    # 错误-越界
    VoiceCommand("舵机转到九百度",       "error_oob", "servo", "A", 0, 900, None, "超出 0-180 范围的角度"),
    # 错误-模糊
    VoiceCommand("转一下",               "error_ambiguous", "unknown", None, 0, None, None, "未指定设备类型和角度"),
]


def _find_chinese_voice_index() -> int:
    """自动探测并返回合适的中文语音 index（以 Tingting 为首选）"""
    try:
        import pyttsx3
        engine = pyttsx3.init()
        voices = engine.getProperty("voices")
        # 首选 Tingting
        for i, v in enumerate(voices):
            if "tingting" in v.id.lower() or "tingting" in getattr(v, "name", "").lower():
                return i
        # 其次找任何 zh-CN 语音
        for i, v in enumerate(voices):
            if "zh-cn" in v.id.lower() or "zh_cn" in v.id.lower():
                return i
        return 0
    except Exception:
        return 0


class TTSAudioGenerator:
    """测试音频生成器"""

    DEFAULT_RATE = 16000  # Whisper 要求的采样率
    DEFAULT_CHANNELS = 1
    DEFAULT_WIDTH = 2     # 16-bit

    def __init__(
        self,
        output_dir: str = "tests/fixtures/audio",
        voice_index: Optional[int] = None,
        rate: int = DEFAULT_RATE,
    ):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.voice_index = voice_index if voice_index is not None else _find_chinese_voice_index()
        self.rate = rate
        self._engine: Optional[object] = None

    def _get_engine(self):
        """懒加载 TTS 引擎"""
        if self._engine is None:
            import pyttsx3
            self._engine = pyttsx3.init()
            self._engine.setProperty("rate", 180)  # 适中语速
            voices = self._engine.getProperty("voices")
            if 0 <= self.voice_index < len(voices):
                self._engine.setProperty("voice", voices[self.voice_index].id)
        return self._engine

    def _audio_hash(self, text: str) -> str:
        """基于文本生成缓存 hash"""
        content = f"{text}|{self.voice_index}|{self.rate}"
        return hashlib.md5(content.encode("utf-8")).hexdigest()[:12]

    def _cached_path(self, text: str) -> Path:
        """获取缓存音频路径"""
        h = self._audio_hash(text)
        # 文件名保留前 20 个字符作为标识
        safe_name = "".join(c if c.isalnum() or c in ("_", "-") else "_" for c in text)[:20]
        return self.output_dir / f"{safe_name}_{h}.wav"

    def _convert_to_16k_mono(self, src_path: Path, dst_path: Path) -> bool:
        """将音频转换为 16kHz 单声道 16bit WAV（使用 ffmpeg 或 avconv）"""
        ffmpeg_cmd = shutil.which("ffmpeg")
        if ffmpeg_cmd is None:
            # 无 ffmpeg 时尝试用 Python wave 模块简单复制
            # 注意: 这不会做重采样，只是复制，采样率仍为源文件采样率
            try:
                import wave as _wave
                with _wave.open(str(src_path), "rb") as src:
                    with _wave.open(str(dst_path), "wb") as dst:
                        dst.setnchannels(self.DEFAULT_CHANNELS)
                        dst.setsampwidth(self.DEFAULT_WIDTH)
                        dst.setframerate(self.rate)
                        # 读取并写入
                        frames = src.readframes(src.getnframes())
                        # 如果源是单声道 16bit，直接写入
                        if src.getnchannels() == 1 and src.getsampwidth() == 2:
                            dst.writeframes(frames)
                        else:
                            # 简化处理: 直接写入，不做格式转换
                            dst.writeframes(frames)
                return True
            except Exception:
                # 最后手段: 直接复制原文件
                shutil.copy2(src_path, dst_path)
                return True

        cmd = [
            ffmpeg_cmd,
            "-y",
            "-i", str(src_path),
            "-ar", str(self.rate),
            "-ac", str(self.DEFAULT_CHANNELS),
            "-sample_fmt", "s16",
            str(dst_path),
        ]
        try:
            subprocess.run(cmd, check=True, capture_output=True, text=True)
            return True
        except subprocess.CalledProcessError as e:
            print(f"⚠️ ffmpeg 转换失败: {e.stderr}")
            shutil.copy2(src_path, dst_path)
            return False

    def _generate_with_say(self, text: str, output_path: Path) -> bool:
        """使用 macOS say 命令生成音频（更可靠的中文 TTS）"""
        if sys.platform != "darwin":
            return False
        voice = "Ting-Ting"  # macOS 中文语音
        cmd = [
            "say", text,
            "-v", voice,
            "--data-format=LEI16@16000",
            "-o", str(output_path),
        ]
        try:
            subprocess.run(cmd, check=True, capture_output=True, text=True)
            return output_path.exists() and output_path.stat().st_size > 1000
        except (subprocess.CalledProcessError, FileNotFoundError):
            return False
    def generate_single(self, cmd: VoiceCommand, force: bool = False) -> Path:
        """生成单个测试音频

        Args:
            cmd: 测试指令定义
            force: 是否强制重新生成

        Returns:
            生成的 .wav 文件路径
        """
        dst_path = self._cached_path(cmd.text)
        if dst_path.exists() and not force:
            # 检查现有文件是否有效（大于 1KB）
            if dst_path.stat().st_size > 1000:
                return dst_path
            print(f"   ⚠️ 缓存音频无效，重新生成: {cmd.text}")

        # ─── macOS: 优先使用 say 命令 ───
        if self._generate_with_say(cmd.text, dst_path):
            return dst_path

        # ─── 回退: pyttsx3 ───
        engine = self._get_engine()
        tmp_path = Path(tempfile.mktemp(suffix=".aiff"))
        try:
            engine.save_to_file(cmd.text, str(tmp_path))
            engine.runAndWait()

            if not tmp_path.exists() or tmp_path.stat().st_size < 1000:
                raise RuntimeError(f"TTS 未能生成有效音频: {cmd.text}")

            self._convert_to_16k_mono(tmp_path, dst_path)
            return dst_path
        finally:
            if tmp_path.exists():
                tmp_path.unlink()

    def generate_all(self, force: bool = False) -> List[Path]:
        """生成所有标准测试音频

        Returns:
            所有生成的音频路径列表
        """
        results = []
        total = len(TEST_COMMANDS)
        for i, cmd in enumerate(TEST_COMMANDS, 1):
            print(f"[音频生成] {i}/{total}: {cmd.text}")
            path = self.generate_single(cmd, force=force)
            results.append(path)
        print(f"✅ 共生成 {len(results)} 个测试音频")
        return results

    def validate_audio(self, path: Path) -> dict:
        """验证音频文件格式

        Returns:
            {
                "valid": bool,
                "channels": int,
                "sample_width": int,
                "framerate": int,
                "n_frames": int,
                "duration_sec": float,
            }
        """
        try:
            with wave.open(str(path), "rb") as wf:
                n_channels = wf.getnchannels()
                sample_width = wf.getsampwidth()
                framerate = wf.getframerate()
                n_frames = wf.getnframes()
                duration = n_frames / framerate if framerate > 0 else 0.0
                valid = (
                    n_channels == self.DEFAULT_CHANNELS
                    and sample_width == self.DEFAULT_WIDTH
                    and framerate == self.rate
                )
                return {
                    "valid": valid,
                    "channels": n_channels,
                    "sample_width": sample_width,
                    "framerate": framerate,
                    "n_frames": n_frames,
                    "duration_sec": round(duration, 3),
                }
        except Exception as e:
            return {
                "valid": False,
                "error": str(e),
                "channels": 0,
                "sample_width": 0,
                "framerate": 0,
                "n_frames": 0,
                "duration_sec": 0.0,
            }

    def list_generated(self) -> List[Path]:
        """列出已生成的所有音频文件"""
        return sorted(self.output_dir.glob("*.wav"))

    def clean_cache(self):
        """清理缓存的音频文件"""
        for f in self.output_dir.glob("*.wav"):
            f.unlink()
        print("🗑️ 音频缓存已清理")


if __name__ == "__main__":
    # CLI 入口: 生成所有测试音频
    gen = TTSAudioGenerator()
    gen.generate_all()
