#!/usr/bin/env python3
"""
Pipeline 执行器 — 封装「音频 → Whisper → 命令解析 → 执行 → TTS 反馈」完整链路

使用:
    from src.test_framework.pipeline_runner import PipelineRunner
    from voice_controller import ServoVoiceController
    from src.test_framework.metrics_collector import MetricsCollector

    controller = ServoVoiceController(test_mode=True)
    runner = PipelineRunner(controller)
    result = runner.run("tests/fixtures/audio/舵机左转三十度_xxx.wav")
    print(result.recognized_text, result.e2e_latency_ms)
"""

import os
import sys
import time
import wave
from pathlib import Path
from typing import List, Optional

# 确保能找到项目根目录
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_PROJECT_ROOT))

from src.test_framework.metrics_collector import MetricsCollector, PipelineResult


class PipelineRunner:
    """端到端 Pipeline 执行器"""

    def __init__(
        self,
        controller,
        metrics: Optional[MetricsCollector] = None,
        suppress_tts: bool = False,
    ):
        """
        Args:
            controller: ServoVoiceController 实例
            metrics: 外部 MetricsCollector（可复用），为空则自动创建
            suppress_tts: 是否屏蔽 TTS 播放（仅记录时间戳，不真实播放）
        """
        self.controller = controller
        self.metrics = metrics or MetricsCollector()
        self.suppress_tts = suppress_tts

    def run(self, audio_path: str) -> PipelineResult:
        """运行完整 pipeline

        Args:
            audio_path: 音频文件路径 (.wav)

        Returns:
            PipelineResult 包含识别文本、执行结果、Metrics
        """
        result = self.metrics.start(audio_path=audio_path)

        try:
            # ─── Stage 1: Whisper 识别 ───
            with self.metrics.stage("whisper"):
                recognized_text = self._transcribe(audio_path)
            result.recognized_text = recognized_text

            if not recognized_text:
                # 未识别到内容
                result.success = False
                result.error = "whisper_empty"
                return self.metrics.finish(
                    recognized_text="",
                    executed_commands=[],
                    feedback_spoken="没听清",
                    success=False,
                    error="whisper_empty",
                )

            # ─── Stage 2: 命令解析 + 执行 ───
            with self.metrics.stage("parse"):
                # 使用 controller 的 _process_input 进行解析和执行
                executed_cmds = self._execute(recognized_text)
            result.executed_commands = executed_cmds

            # ─── Stage 3: 串口执行已在 _execute 中完成，记录 serial 时间 ───
            # serial 时间在 _execute 中通过 mock 或真实串口自动记录
            # 如果 _execute 没有触发 serial stage，这里补一个空操作
            if result.t5_serial_start == 0.0:
                self.metrics.record_stage_start("serial")
                self.metrics.record_stage_end("serial")

            # ─── Stage 4: TTS 反馈 ───
            feedback = self._build_feedback(recognized_text, executed_cmds)
            with self.metrics.stage("tts"):
                if not self.suppress_tts:
                    self._speak(feedback)
            result.feedback_spoken = feedback
            result.success = True

            return self.metrics.finish(
                recognized_text=recognized_text,
                executed_commands=executed_cmds,
                feedback_spoken=feedback,
                success=True,
            )

        except Exception as e:
            result.success = False
            result.error = str(e)
            return self.metrics.finish(
                recognized_text=result.recognized_text,
                executed_commands=result.executed_commands,
                feedback_spoken="执行异常",
                success=False,
                error=str(e),
            )

    def _transcribe(self, audio_path: str) -> Optional[str]:
        """调用 Whisper 识别音频

        重用 controller 的 _whisper_transcribe 方法，
        但需要将音频文件转换为 frames 格式
        """
        if not self.controller.whisper_model:
            raise RuntimeError("Whisper 模型未加载")

        # 读取 WAV 文件为 bytes frames
        frames = []
        with wave.open(audio_path, "rb") as wf:
            chunk_size = 1024
            while True:
                data = wf.readframes(chunk_size)
                if not data:
                    break
                frames.append(data)

        return self.controller._whisper_transcribe(frames)

    def _execute(self, text: str) -> List[str]:
        """解析并执行命令

        通过模拟 _process_input 的行为，捕获发送的串口命令。
        在测试模式下，_send_command 会自动更新状态。
        """
        # 记录 serial stage 开始（因为 _process_input 会调用 _send_command）
        self.metrics.record_stage_start("serial")

        # 为了捕获发送的命令，我们暂时监听 _speak 调用
        # 实际上 _process_input 不返回命令字符串，我们通过状态变化来判断
        # 这里简化处理: 直接调用 _process_input，然后根据输入文本推断可能的命令
        self.controller._process_input(text)

        self.metrics.record_stage_end("serial")

        # 根据输入文本推断执行了什么命令
        # 这是一个简化版本，实际测试中可以通过更精确的方式捕获
        return self._infer_commands(text)

    def _infer_commands(self, text: str) -> List[str]:
        """根据输入文本推断可能执行的串口命令

        这是一个简化的推断，仅用于测试报告。
        真实命令通过 _process_input 内部执行。
        """
        from voice_controller import ServoVoiceController
        # 借用正则解析逻辑来推断（不改变状态）
        ctrl = self.controller
        old_angle = dict(ctrl.current_angles)
        old_stepper = dict(ctrl.stepper_angles)
        old_running = dict(ctrl.stepper_running)

        # 调用 _parse_command 来推断命令（不执行）
        parsed = ctrl._parse_command(text)
        if not parsed:
            return []

        # 根据输入文本推断可能执行的串口命令
        # 这是一个简化版本，实际测试中可以通过更精确的方式捕获
        if parsed is None:
            return []
        if isinstance(parsed, tuple) and len(parsed) >= 1:
            return [parsed[0]]
        return []

    def _build_feedback(self, text: str, commands: List[str]) -> str:
        """构建 TTS 反馈文本"""
        if not commands:
            return "无法识别指令"
        if len(commands) == 1:
            return f"已执行"
        return f"已执行 {len(commands)} 个命令"

    def _speak(self, text: str):
        """调用 TTS（可被 suppress_tts 屏蔽）"""
        if not self.suppress_tts:
            self.controller._speak(text)

    def run_batch(self, audio_paths: List[str]) -> List[PipelineResult]:
        """批量运行 pipeline

        Args:
            audio_paths: 音频文件路径列表

        Returns:
            每个音频的 PipelineResult 列表
        """
        results = []
        for path in audio_paths:
            result = self.run(path)
            results.append(result)
        return results
