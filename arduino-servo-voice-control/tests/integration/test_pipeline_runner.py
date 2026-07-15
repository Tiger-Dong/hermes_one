#!/usr/bin/env python3
"""Integration tests for PipelineRunner in stdin-first architecture."""

import os
import tempfile
import wave

from src.test_framework.pipeline_runner import PipelineRunner
from src.test_framework.metrics_collector import MetricsCollector
from voice_controller import ServoVoiceController


def _make_wav_file(tmp_dir: str) -> str:
    path = os.path.join(tmp_dir, "sample.wav")
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00" * 32000)
    return path


def _make_controller(transcribe_text: str):
    ctrl = ServoVoiceController(test_mode=True, no_feedback=True)
    ctrl.whisper_model = object()
    ctrl._whisper_transcribe = lambda frames: transcribe_text
    return ctrl


def test_pipeline_success_rotate():
    with tempfile.TemporaryDirectory(prefix="pipeline_runner_") as tmp:
        wav_path = _make_wav_file(tmp)
        ctrl = _make_controller("step 1 rotate clockwise 20 degrees")
        metrics = MetricsCollector()
        runner = PipelineRunner(ctrl, metrics=metrics, suppress_tts=True)

        result = runner.run(wav_path)

        assert result.success is True
        assert result.recognized_text == "step 1 rotate clockwise 20 degrees"
        assert result.executed_commands == ["U,0,20,8"]
        assert ctrl.stepper_angles[0] == 20
        summary = metrics.summary()
        assert summary["_meta"]["total_runs"] == 1


def test_pipeline_empty_transcribe_fails_gracefully():
    with tempfile.TemporaryDirectory(prefix="pipeline_runner_") as tmp:
        wav_path = _make_wav_file(tmp)
        ctrl = _make_controller("")
        runner = PipelineRunner(ctrl, suppress_tts=True)

        result = runner.run(wav_path)

        assert result.success is False
        assert result.error == "whisper_empty"
        assert result.executed_commands == []


def test_pipeline_no_whisper_model_raises_and_finishes_error():
    with tempfile.TemporaryDirectory(prefix="pipeline_runner_") as tmp:
        wav_path = _make_wav_file(tmp)
        ctrl = ServoVoiceController(test_mode=True, no_feedback=True)
        ctrl.whisper_model = None
        runner = PipelineRunner(ctrl, suppress_tts=True)

        result = runner.run(wav_path)

        assert result.success is False
        assert "Whisper 模型未加载" in (result.error or "")


def test_infer_commands_returns_parser_output():
    ctrl = ServoVoiceController(test_mode=True, no_feedback=True)
    runner = PipelineRunner(ctrl, suppress_tts=True)

    assert runner._infer_commands("step 2 move backward 100 steps") == ["Y,1,-100,8"]
    assert runner._infer_commands("hello world") == []


def test_build_feedback_variants():
    ctrl = ServoVoiceController(test_mode=True, no_feedback=True)
    runner = PipelineRunner(ctrl, suppress_tts=True)

    assert runner._build_feedback("x", []) == "无法识别指令"
    assert runner._build_feedback("x", ["U,0,20,8"]) == "已执行"
    assert runner._build_feedback("x", ["A", "B"]) == "已执行 2 个命令"
