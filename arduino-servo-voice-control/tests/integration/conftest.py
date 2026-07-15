#!/usr/bin/env python3
"""
集成测试 fixtures — 共享 Whisper 模型、测试控制器、音频生成器

使用:
    def test_something(whisper_model, test_controller, audio_gen):
        ...
"""

import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from src.test_framework.audio_generator import TTSAudioGenerator, TEST_COMMANDS


@pytest.fixture(scope="session")
def whisper_model():
    """加载 Whisper 模型（session scope，只加载一次）

    如果加载失败，跳过需要真实 Whisper 的测试。
    """
    try:
        import whisper
        model = whisper.load_model("base")
        yield model
    except Exception as e:
        pytest.skip(f"Whisper model 不可用: {e}")


@pytest.fixture(scope="session")
def audio_dir():
    """测试音频缓存目录"""
    d = os.path.join(os.path.dirname(__file__), "../fixtures/audio")
    os.makedirs(d, exist_ok=True)
    return d


@pytest.fixture(scope="session")
def audio_gen(audio_dir):
    """音频生成器（session scope，只生成一次）"""
    gen = TTSAudioGenerator(output_dir=audio_dir, voice_index=0)
    gen.generate_all()
    return gen


@pytest.fixture
def test_controller(whisper_model):
    """测试专用控制器（每测试一个新实例）

    使用真实 Whisper 模型，但在测试模式下运行（跳过真实串口和 TTS）。
    """
    from voice_controller import ServoVoiceController

    class _TestCtrl(ServoVoiceController):
        def __init__(self):
            self.test_mode = True
            self.current_angle = 90
            self.current_angles = {0: 90, 1: 90}
            self.stepper_angles = {i: 0 for i in range(ServoVoiceController.STEPPER_COUNT)}
            self.stepper_speeds = {i: ServoVoiceController.DEFAULT_SPEED for i in range(ServoVoiceController.STEPPER_COUNT)}
            self.stepper_running = {i: False for i in range(ServoVoiceController.STEPPER_COUNT)}
            self.running = True
            self.serial_conn = None
            self.whisper_model = whisper_model
            # 使用真实 OpenCC 做繁简转换，确保 Whisper 识别的繁体中文能被正确解析
            try:
                import opencc
                self.t2s = opencc.OpenCC("t2s")
            except Exception:
                self.t2s = _FakeT2S()
            self.tts = _FakeTTS()
            self.llm_parser = _FakeLLMParser()

        def _setup_tts(self):
            pass

        def _load_whisper_model(self):
            pass

        def _speak(self, text: str):
            pass

    yield _TestCtrl()


class _FakeT2S:
    def convert(self, text: str) -> str:
        return text


class _FakeTTS:
    def say(self, text: str):
        pass

    def runAndWait(self):
        pass


class _FakeLLMParser:
    available = False

    def parse(self, text: str):
        return None
