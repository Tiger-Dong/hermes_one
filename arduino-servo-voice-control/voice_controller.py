#!/usr/bin/env python3
"""
语音控制步进电机 - 语音控制器 (使用 Whisper 离线语音识别 + 拼音归一化)

运行在 macOS 端，通过 USB 串口与 Arduino 通信。
按钮触发 -> Whisper 录音识别 -> 拼音归一化 -> 模糊匹配解析 -> 串口控制步进 -> TTS 语音反馈

使用:
    uv run voice_controller.py              # 正常模式（按钮触发）
    uv run voice_controller.py --text       # 文本测试模式（无需语音）
    uv run voice_controller.py --test       # 模拟模式（无 Arduino）
    uv run voice_controller.py --continuous # 连续监听模式（无需按钮）
"""

import os
import sys
import time
import signal
import argparse
import tempfile
import wave
import re
import json
import subprocess
import platform
from datetime import datetime
from typing import Optional
from pathlib import Path

import numpy as np
import pyaudio
import serial
import serial.tools.list_ports
import pyttsx3
import whisper
import opencc

from src.llm_parser import LLMCommandParser
from src.pinyin_utils import StepperCommandMatcher, to_pinyin


class StepperVoiceController:
    """语音控制步进电机控制器 - Whisper 离线语音识别 + 拼音归一化"""

    # 串口配置
    BAUDRATE = 115200

    # Whisper 配置
    WHISPER_MODEL_NAME = os.getenv("WHISPER_MODEL_NAME", "large")
    WHISPER_LANGUAGE = "zh"

    # 录音配置
    CHUNK = 1024
    FORMAT = pyaudio.paInt16
    CHANNELS = 1
    RATE = 16000

    # 静音检测
    SILENCE_THRESHOLD = 500
    SILENCE_DURATION = 1.5
    MAX_RECORDING = 20

    # 步进命名配置（可修改）
    STEPPER_NAMES = {0: "粗调", 1: "细调"}

    # 脉冲步数限制
    MAX_PULSE_STEPS = 5000
    MIN_PULSE_STEPS = 1

    def __init__(
        self,
        test_mode: bool = False,
        status_json: bool = False,
        no_feedback: bool = False,
        one_shot: bool = False,
        no_llm: bool = False,
        text_mode: bool = False,
        file_path: Optional[str] = None,
    ):
        self.test_mode = test_mode
        self.text_mode = text_mode
        self.file_path = file_path
        self.status_json = status_json
        self.no_feedback = no_feedback
        self.one_shot = one_shot
        self.no_llm = no_llm

        # 步进状态
        self.stepper_angles = {0: 0, 1: 0}
        self.stepper_speeds = {0: 5, 1: 5}
        self.stepper_running = {0: False, 1: False}
        self.connected_steppers = {0: True, 1: True}  # 由 INIT 握手更新

        self.running = True
        self.serial_conn: Optional[serial.Serial] = None
        self.whisper_model = None
        self.t2s = opencc.OpenCC('t2s')

        # 拼音指令匹配器
        self.matcher = StepperCommandMatcher(self.STEPPER_NAMES)

        # LLM 解析器
        if not self.no_llm:
            self.llm_parser = LLMCommandParser(stepper_names=self.STEPPER_NAMES)
        else:
            self.llm_parser = None

        # TTS
        if not self.no_feedback:
            self.tts = pyttsx3.init()
            self._setup_tts()
        else:
            self.tts = None

        # Whisper 模型（非文本模式）
        if not self.text_mode and not self.file_path:
            self._load_whisper_model()

        # 日志系统
        self.log_file: Optional[Path] = None
        self.log_entries: list[dict] = []
        self.command_seq = 0
        self.session_start_time = time.time()
        self._init_logging()

        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)

    def _signal_handler(self, signum, frame):
        self.running = False

    # ─── 日志系统 ───

    def _init_logging(self):
        """初始化日志系统，创建日志文件"""
        logs_dir = Path("logs")
        logs_dir.mkdir(exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.log_file = logs_dir / f"voice_controller_{timestamp}.jsonl"
        print(f"📝 日志文件: {self.log_file}")

    def _new_log_entry(self, raw_command: str) -> dict:
        """创建新的日志条目"""
        self.command_seq += 1
        return {
            "timestamp": datetime.now().isoformat(),
            "seq": self.command_seq,
            "raw_command": raw_command,
            "pinyin": to_pinyin(raw_command),
            "parser_type": None,
            "parse_start_time": None,
            "parse_end_time": None,
            "parse_duration_ms": None,
            "parsed_command": None,
            "parsed_desc": None,
            "device_id": None,
            "device_type": None,
            "parse_success": False,
            "parse_error": None,
            "arduino_sent": None,
            "arduino_response": None,
            "arduino_success": None,
            "arduino_error": None,
            "tts_messages": [],
        }

    def _write_log(self, entry: dict):
        """将日志条目写入文件"""
        try:
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception as e:
            print(f"⚠️ 日志写入失败: {e}")

    def _speak_and_log(self, entry: dict, text: str):
        """TTS 播报并记录到日志"""
        entry["tts_messages"].append(text)
        self._speak(text)

    # ─── TTS ───
    def _setup_tts(self):
        if self.tts is None:
            return
        self.tts.setProperty('rate', 180)
        self.tts.setProperty('volume', 0.9)
        for v in self.tts.getProperty('voices'):
            if any(kw in v.name.lower() for kw in ['tingting', 'sinji', 'meijia', 'zh', 'zh-cn']):
                self.tts.setProperty('voice', v.id)
                print(f"✅ TTS 语音: {v.name}")
                break

    # ─── Whisper 语音识别 ───

    def _load_whisper_model(self):
        print(f"🤖 加载 Whisper 模型 ({self.WHISPER_MODEL_NAME})...")
        try:
            self.whisper_model = whisper.load_model(self.WHISPER_MODEL_NAME)
            print("✅ Whisper 加载完成")
        except Exception as e:
            print(f"❌ 模型加载失败: {e}")
            sys.exit(1)

    def _record_audio(self) -> Optional[str]:
        pa = pyaudio.PyAudio()
        stream = pa.open(
            format=self.FORMAT, channels=self.CHANNELS, rate=self.RATE,
            input=True, frames_per_buffer=self.CHUNK,
        )
        frames = []
        silent_frames = 0
        start_time = time.time()
        print("🎤 正在录音... (说完后暂停自动结束)")

        try:
            while self.running:
                if time.time() - start_time > self.MAX_RECORDING:
                    print("⏱ 录音超时")
                    break

                data = stream.read(self.CHUNK)
                frames.append(data)
                rms = np.sqrt(np.mean(np.frombuffer(data, np.int16).astype(np.float32) ** 2))

                if rms < self.SILENCE_THRESHOLD:
                    silent_frames += 1
                    if silent_frames * (self.CHUNK / self.RATE) >= self.SILENCE_DURATION:
                        print("🔇 检测到静音")
                        break
                else:
                    silent_frames = 0
        finally:
            stream.stop_stream()
            stream.close()
            pa.terminate()

        return self._whisper_transcribe(frames) if frames else None

    def _whisper_transcribe(self, frames: list[bytes]) -> Optional[str]:
        if not self.whisper_model:
            return None
        fd, wav_path = tempfile.mkstemp(suffix='.wav')
        os.close(fd)
        try:
            with wave.open(wav_path, 'wb') as wf:
                wf.setnchannels(self.CHANNELS)
                wf.setsampwidth(2)
                wf.setframerate(self.RATE)
                wf.writeframes(b''.join(frames))

            result = self.whisper_model.transcribe(
                wav_path, language=self.WHISPER_LANGUAGE, verbose=False, fp16=False
            )
            text = result.get('text', '').strip().strip('.')
            return self.t2s.convert(text) if text else None
        except Exception as e:
            print(f"❌ 识别失败: {e}")
            return None
        finally:
            if os.path.exists(wav_path):
                os.unlink(wav_path)

    # ─── TTS ───

    def _speak(self, text: str):
        """TTS 播报 — 确保每次朗读完整结束后再返回

        macOS 上使用原生 `say` 命令（完全阻塞），跨平台 fallback 到 pyttsx3。
        """
        print(f"🔊 {text}")
        if self.no_feedback:
            return
        try:
            if platform.system() == "Darwin":
                subprocess.run(["say", text], check=True, timeout=30)
            else:
                if self.tts is None:
                    return
                self.tts.say(text)
                self.tts.runAndWait()
                time.sleep(0.3)
        except Exception as e:
            print(f"⚠️ TTS 失败: {e}")

    # ─── 串口通信 ───

    def _find_arduino_port(self) -> Optional[str]:
        for port in serial.tools.list_ports.comports():
            dev = (port.device or '').lower()
            if any(kw in dev for kw in ['usbmodem', 'acm']) and 'boot' not in dev:
                return port.device
        return None

    def _connect_serial(self) -> bool:
        if self.test_mode:
            print("🧪 测试模式")
            return True
        port = self._find_arduino_port()
        if not port:
            print("❌ 未检测到 Arduino")
            return False
        try:
            self.serial_conn = serial.Serial(port, self.BAUDRATE, timeout=2)
            print("⏳ 等待 Arduino 初始化...")
            time.sleep(2.5)
            # 等待 INIT 或 READY
            init_received = False
            deadline = time.time() + 3.0
            while time.time() < deadline:
                if self.serial_conn.in_waiting > 0:
                    resp = self.serial_conn.readline().decode().strip()
                    if resp.startswith("INIT,"):
                        self._parse_init_response(resp)
                        init_received = True
                        print(f"✅ INIT 握手成功，连接状态: {self.connected_steppers}")
                    elif resp == "READY":
                        print(f"✅ 已连接 ({port})")
                        if not init_received:
                            print("⚠️ 未收到 INIT，假设两台均连接")
                        self._speak("系统启动完成")
                        break
                time.sleep(0.1)
            else:
                print(f"⚠️ 等待 READY 超时，假设已连接")
            self._sync_arduino_state()
            return True
        except Exception as e:
            print(f"❌ 串口连接失败 ({port}): {e}")
            self._speak("连接失败，请重新检查")
            return False

    def _parse_init_response(self, resp: str):
        """解析 INIT,S0:1,S1:0 连接状态报告"""
        data = resp[5:]  # 去掉 'INIT,'
        for pair in data.split(","):
            if ':' not in pair:
                continue
            key, val = pair.split(":")
            if key.startswith('S'):
                idx = int(key[1:])
                self.connected_steppers[idx] = (val == "1")

    def _sync_arduino_state(self):
        """查询 Arduino 当前状态并同步到本地"""
        if not self.serial_conn or not self.serial_conn.is_open:
            return
        try:
            self.serial_conn.write(b'E\n')
            resp = self.serial_conn.readline().decode().strip()
            if resp.startswith("ALL,"):
                self._parse_all_response(resp)
                print(f"🔄 状态同步: stepper={dict(self.stepper_angles)}")
        except Exception as e:
            print(f"⚠️ 状态同步失败: {e}")

    def _send_command(self, cmd: str, device_id: int = 0) -> Optional[int]:
        """发送串口命令，返回新角度或 None"""
        # 脉冲命令步数限制检查
        parts = cmd.split(',')
        action = parts[0]
        if action == 'P' and len(parts) >= 3:
            steps = int(parts[2])
            if abs(steps) > self.MAX_PULSE_STEPS:
                print(f"❌ 脉冲步数超限: {steps} (最大±{self.MAX_PULSE_STEPS})")
                self._speak(f"步数超限，最大{self.MAX_PULSE_STEPS}步")
                return None
            if abs(steps) < self.MIN_PULSE_STEPS:
                print(f"❌ 脉冲步数不足: {steps}")
                self._speak("步数不能为零")
                return None

        if self.test_mode:
            actual_id = int(parts[1]) if len(parts) >= 2 else device_id
            value = int(parts[2]) if len(parts) >= 3 else 0
            speed = int(parts[3]) if len(parts) >= 4 else 5

            if action == 'T':
                self.stepper_angles[actual_id] = value % 360
            elif action == 'U':
                self.stepper_angles[actual_id] = (self.stepper_angles[actual_id] + value) % 360
            elif action == 'V':
                self.stepper_angles[actual_id] = (self.stepper_angles[actual_id] - value) % 360
            elif action == 'W':
                self.stepper_angles[actual_id] = 0
            elif action == 'X':
                speed = max(1, min(10, speed))
                if value in (1, 2):
                    self.stepper_running[actual_id] = True
                elif value == 0:
                    self.stepper_running[actual_id] = False
                self.stepper_speeds[actual_id] = speed
            elif action == 'C':
                self.stepper_speeds[actual_id] = value
            elif action == 'Z':
                self.stepper_running[actual_id] = False
            elif action == 'P':
                # 测试模式也模拟脉冲
                self.stepper_angles[actual_id] = (self.stepper_angles[actual_id] + value) % 360
            return self.stepper_angles[actual_id]

        if not self.serial_conn or not self.serial_conn.is_open:
            if not self._connect_serial():
                return None
        if not self.serial_conn or not self.serial_conn.is_open:
            return None
        try:
            self.serial_conn.write((cmd + '\n').encode())
            resp = self.serial_conn.readline().decode().strip()
            return self._parse_response(resp, device_id)
        except Exception as e:
            print(f"❌ 通信失败: {e}")
            self.serial_conn = None
            return None

    def _parse_response(self, resp: str, device_id: int = 0) -> Optional[int]:
        """解析 Arduino 响应"""
        if resp.startswith("ALL,"):
            self._parse_all_response(resp)
            return None
        if resp.startswith("OKS,"):
            parts = resp.split(",")
            if len(parts) == 3:
                return int(parts[2])
            print(f"⚠️ 非预期步进响应: '{resp}'")
            return None
        if resp.startswith("ERR,"):
            err_parts = resp.split(",")
            err_code = err_parts[1] if len(err_parts) > 1 else "??"
            if err_code == "05" and len(err_parts) > 2:
                dev_id = int(err_parts[2])
                print(f"❌ 错误: 步进{dev_id}未连接")
                self._speak(f"步进{dev_id}未连接")
            else:
                print(f"❌ 错误码: {resp}")
            return self.stepper_angles.get(device_id, 0)
        else:
            print(f"⚠️ 非预期响应: '{resp}'")
            return self.stepper_angles.get(device_id, 0)

    def _parse_all_response(self, resp: str):
        """解析 ALL,S0:a,S1:b 批量状态"""
        data = resp[4:]  # 去掉 'ALL,'
        for pair in data.split(","):
            if ':' not in pair:
                continue
            key, angle = pair.split(":")
            if key.startswith('S'):
                idx = int(key[1:])
                self.stepper_angles[idx] = int(angle)

    def _send_batch_command(self, cmd: str) -> Optional[dict]:
        """发送批量命令 (D/E/F)"""
        if self.test_mode:
            action = cmd.split(',')[0]
            if action == 'D':
                value = int(cmd.split(',')[1]) if ',' in cmd else 0
                for i in range(2):
                    self.stepper_angles[i] = value
                    self.stepper_running[i] = False
                return dict(self.stepper_angles)
            elif action == 'E':
                return dict(self.stepper_angles)
            elif action == 'F':
                for i in range(2):
                    self.stepper_running[i] = False
                return dict(self.stepper_angles)
            return None

        if not self.serial_conn or not self.serial_conn.is_open:
            if not self._connect_serial():
                return None
        try:
            self.serial_conn.write((cmd + '\n').encode())
            resp = self.serial_conn.readline().decode().strip()
            self._parse_all_response(resp)
            return dict(self.stepper_angles)
        except Exception as e:
            print(f"❌ 批量命令失败: {e}")
            self.serial_conn = None
            return None

    # ─── 指令解析 ───

    def _parse_command(self, text: str) -> Optional[tuple]:
        """解析语音/文本指令，返回 (cmd, desc, device_id, device_type, speed)

        使用拼音归一化 + 模糊匹配，支持同音字容错。
        """
        print(f"   [解析] '{text}'")
        return self.matcher.match(text)

    # ─── 指令处理 ───

    def _process_input(self, text: str):
        """统一的指令处理入口（语音和文本共用）—— 先 Regex，失败再 LLM"""
        entry = self._new_log_entry(text)
        self._speak_and_log(entry, f"收到指令: {text}")

        # --- Phase 1: 拼音模糊匹配 ---
        entry["parse_start_time"] = time.time()
        try:
            cmd = self._parse_command(text)
            entry["parse_end_time"] = time.time()
            entry["parse_duration_ms"] = round((entry["parse_end_time"] - entry["parse_start_time"]) * 1000, 2)

            if cmd:
                entry["parser_type"] = "regex"
                entry["parse_success"] = True
                entry["parsed_command"] = cmd[0]
                entry["parsed_desc"] = cmd[1]
                entry["device_id"] = cmd[2]
                entry["device_type"] = cmd[3]
                self._execute_parsed_command(cmd, entry)
                self._write_log(entry)
                return
            else:
                entry["parser_type"] = "regex"
                entry["parse_success"] = False
                entry["parse_error"] = "RegEx 无法解析"
                print("🤖 RegEx 无法解析，尝试 LLM...", flush=True)
        except Exception as e:
            entry["parse_end_time"] = time.time()
            entry["parse_duration_ms"] = round((entry["parse_end_time"] - entry["parse_start_time"]) * 1000, 2)
            entry["parser_type"] = "regex"
            entry["parse_success"] = False
            entry["parse_error"] = f"RegEx 异常: {e}"
            print(f"⚠️ RegEx 解析异常: {e}, 尝试 LLM...", flush=True)

        # --- Phase 2: Regex 失败后尝试 LLM ---
        if not self.no_llm and self.llm_parser and self.llm_parser.available:
            entry["parse_start_time"] = time.time()
            try:
                llm_results = self.llm_parser.parse(text)
                entry["parse_end_time"] = time.time()
                entry["parse_duration_ms"] = round((entry["parse_end_time"] - entry["parse_start_time"]) * 1000, 2)

                if llm_results:
                    print(f"🤖 LLM 解析成功，共 {len(llm_results)} 条命令", flush=True)
                    entry["parser_type"] = "llm"
                    entry["parse_success"] = True
                    entry["parse_error"] = None
                    for cmd in llm_results:
                        self._execute_parsed_command(cmd, entry)
                    self._write_log(entry)
                    return
                else:
                    entry["parser_type"] = "llm"
                    entry["parse_success"] = False
                    entry["parse_error"] = "LLM 无法解析"
            except Exception as e:
                entry["parse_end_time"] = time.time()
                entry["parse_duration_ms"] = round((entry["parse_end_time"] - entry["parse_start_time"]) * 1000, 2)
                entry["parser_type"] = "llm"
                entry["parse_success"] = False
                entry["parse_error"] = f"LLM 异常: {e}"

        self._speak_and_log(entry, f"无法理解命令: {text}")
        self._write_log(entry)

    def _execute_parsed_command(self, cmd, entry: dict):
        """执行已解析的命令元组 (cmd_str, msg, device_id, device_type, speed)"""
        cmd_str, msg, device_id, device_type, speed = cmd
        print(f"🔧 执行: {cmd_str} (设备={device_id}, 类型={device_type})")

        entry["parsed_command"] = cmd_str
        entry["parsed_desc"] = msg
        entry["device_id"] = device_id
        entry["device_type"] = device_type

        arduino_start = time.time()

        if device_type == 'batch':
            entry["arduino_sent"] = cmd_str
            if cmd_str.startswith('D'):
                angles = self._send_batch_command(cmd_str)
                if angles is not None:
                    for i in range(2):
                        self.stepper_angles[i] = 0
                        self.stepper_running[i] = False
                    entry["arduino_success"] = True
                    self._speak_and_log(entry, msg)
                else:
                    entry["arduino_success"] = False
                    entry["arduino_error"] = "批量归零失败"
                    self._speak_and_log(entry, "执行失败")
            elif cmd_str == 'E':
                angles = self._send_batch_command('E')
                if angles is not None:
                    parts = [f'{self.STEPPER_NAMES[i]}:{self.stepper_angles[i]}度' for i in range(2)]
                    entry["arduino_success"] = True
                    self._speak_and_log(entry, f"{msg}：{', '.join(parts)}")
                else:
                    entry["arduino_success"] = False
                    entry["arduino_error"] = "查询失败"
                    self._speak_and_log(entry, "执行失败")
            elif cmd_str == 'F':
                if not self.test_mode and self.serial_conn and self.serial_conn.is_open:
                    try:
                        self.serial_conn.write(b'F\n')
                    except Exception as e:
                        entry["arduino_error"] = str(e)
                for i in range(2):
                    self.stepper_running[i] = False
                entry["arduino_success"] = True
                self._speak_and_log(entry, msg)
            else:
                angles = self._send_batch_command(cmd_str)
                if angles is not None:
                    entry["arduino_success"] = True
                    self._speak_and_log(entry, msg)
                else:
                    entry["arduino_success"] = False
                    entry["arduino_error"] = "批量命令失败"
                    self._speak_and_log(entry, "执行失败")

        elif device_type == 'stepper':
            # 检查电机是否已连接
            if not self.connected_steppers.get(device_id, True):
                print(f"❌ 步进{device_id}未连接，跳过执行")
                self._speak_and_log(entry, f"步进{device_id}未连接")
                entry["arduino_success"] = False
                entry["arduino_error"] = f"步进{device_id}未连接"
                self._write_log(entry)
                return

            entry["arduino_sent"] = cmd_str
            new_angle = self._send_command(cmd_str, device_id)
            if new_angle is not None:
                self.stepper_angles[device_id] = new_angle
                action = cmd_str.split(',')[0]
                if action == 'X':
                    direction = int(cmd_str.split(',')[2])
                    if direction in (1, 2):
                        self.stepper_running[device_id] = True
                    elif direction == 0:
                        self.stepper_running[device_id] = False
                elif action == 'Z':
                    self.stepper_running[device_id] = False
                entry["arduino_success"] = True
                entry["arduino_response"] = f"OKS,{device_id},{new_angle}"
                self._speak_and_log(entry, msg)
            else:
                entry["arduino_success"] = False
                entry["arduino_error"] = "步进命令执行失败"
                self._speak_and_log(entry, "执行失败")

        if self.status_json:
            self._print_status_json()

        self._write_log(entry)

    def _print_status_json(self):
        """输出当前所有设备状态为 JSON"""
        status = {
            "stepper_angles": dict(self.stepper_angles),
            "stepper_running": dict(self.stepper_running),
            "stepper_speeds": dict(self.stepper_speeds),
            "connected_steppers": dict(self.connected_steppers),
        }
        print(f"[E2E_STATUS] {json.dumps(status, ensure_ascii=False)}", flush=True)

    # ─── 按钮监听 ───

    def _wait_for_button(self) -> bool:
        if self.test_mode:
            return True
        if not self.serial_conn or not self.serial_conn.is_open:
            print("❌ 串口未连接，无法监听按钮")
            return False
        print("⏳ 等待按钮...")
        while self.running:
            try:
                if self.serial_conn.in_waiting > 0:
                    line = self.serial_conn.readline().decode().strip()
                    if line == "BTN_PRESSED":
                        print("🔘 按钮按下!")
                        return True
                    elif line and not line.startswith(("OK,", "ERR,")):
                        print(f"   [Arduino] {line}")
                time.sleep(0.01)
            except Exception as e:
                print(f"❌ 串口错误: {e}")
                self.serial_conn = None
                return False
        return False

    # ─── 运行模式 ───

    def _init_connection(self, mode_name: str):
        """通用初始化：打印标题 + 连接串口"""
        print("=" * 50)
        print(f"  语音控制步进电机 - {mode_name}")
        print("=" * 50)
        if not self.test_mode and not self._connect_serial():
            print("❌ 无法连接 Arduino，退出")
            sys.exit(1)

    def run(self):
        """按钮触发模式"""
        self._init_connection("Whisper 离线语音识别")
        print("\n🎩 按下 Arduino 按钮开始录音，Ctrl+C 退出\n")

        while self.running:
            if not self._wait_for_button():
                if not self.running:
                    break
                if not self._connect_serial():
                    time.sleep(2)
                    continue
            self.listen_and_control()
        self.cleanup()

    def run_text(self):
        """文本测试模式"""
        self._init_connection("文本测试模式")
        print("\n⌨️ 输入指令，Ctrl+C 退出\n", flush=True)

        while self.running:
            print("🎤 指令: ", end="", flush=True)
            line = sys.stdin.readline()
            if not line:
                break
            text = line.strip()
            if text:
                self._process_input(text)
                if self.one_shot:
                    break
        self.cleanup()

    def run_continuous(self):
        """连续监听模式"""
        self._init_connection("连续监听模式")
        print("\n🎩 直接说话即可控制，Ctrl+C 退出\n")
        self._speak("连续监听模式已启动")

        while self.running:
            self.listen_and_control()
            time.sleep(0.5)
        self.cleanup()

    def listen_and_control(self):
        """录音 -> 识别 -> 执行"""
        text = self._record_audio()
        if not text:
            self._speak("没听清，请再说一次")
            return
        self._process_input(text)

    def run_file(self):
        """文件批处理模式"""
        self._init_connection("文件批处理模式")
        print(f"\n📄 读取命令文件: {self.file_path}\n", flush=True)

        try:
            with open(self.file_path, 'r', encoding='utf-8') as f:
                lines = f.readlines()
        except Exception as e:
            print(f"❌ 无法读取文件: {e}")
            sys.exit(1)

        commands = []
        for i, line in enumerate(lines, 1):
            stripped = line.strip()
            if not stripped or stripped.startswith('#'):
                continue
            commands.append((i, stripped))

        print(f"📋 共 {len(commands)} 条命令待执行\n")
        self._speak(f"开始执行 {len(commands)} 条命令")

        for line_num, text in commands:
            if not self.running:
                print("⏹ 用户中断")
                break
            print(f"\n{'─' * 40}")
            print(f"[{line_num}/{len(commands)}] {text}")
            print(f"{'─' * 40}")
            self._process_input(text)
            time.sleep(0.1)

        print(f"\n{'=' * 50}")
        print("📊 批处理执行完毕")
        print(f"{'=' * 50}")
        self._generate_report()
        self.cleanup()

    def _generate_report(self):
        """根据日志生成统计分析报告"""
        if not self.log_file or not self.log_file.exists():
            print("⚠️ 无日志文件，无法生成报告")
            return

        entries = []
        try:
            with open(self.log_file, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if line:
                        entries.append(json.loads(line))
        except Exception as e:
            print(f"⚠️ 读取日志失败: {e}")
            return

        if not entries:
            print("⚠️ 日志为空")
            return

        total = len(entries)
        llm_entries = [e for e in entries if e.get("parser_type") == "llm"]
        regex_entries = [e for e in entries if e.get("parser_type") == "regex"]

        llm_total = len(llm_entries)
        llm_failed = sum(1 for e in llm_entries if not e.get("parse_success"))
        llm_error_rate = llm_failed / llm_total if llm_total > 0 else 0
        llm_times = [e.get("parse_duration_ms", 0) for e in llm_entries if e.get("parse_duration_ms") is not None]
        llm_avg_time = sum(llm_times) / len(llm_times) if llm_times else 0

        regex_total = len(regex_entries)
        regex_failed = sum(1 for e in regex_entries if not e.get("parse_success"))
        regex_error_rate = regex_failed / regex_total if regex_total > 0 else 0
        regex_times = [e.get("parse_duration_ms", 0) for e in regex_entries if e.get("parse_duration_ms") is not None]
        regex_avg_time = sum(regex_times) / len(regex_times) if regex_times else 0

        total_failed = sum(1 for e in entries if not e.get("parse_success"))
        overall_error_rate = total_failed / total if total > 0 else 0

        arduino_entries = [e for e in entries if e.get("arduino_sent") is not None]
        arduino_success = sum(1 for e in arduino_entries if e.get("arduino_success"))
        arduino_success_rate = arduino_success / len(arduino_entries) if arduino_entries else 0

        total_time = time.time() - self.session_start_time

        print("\n📈 执行统计报告")
        print(f"{'─' * 40}")
        print(f"  总命令数:        {total}")
        print(f"  总耗时:          {total_time:.1f} 秒")
        print(f"")
        print(f"  LLM 解析:")
        print(f"    次数:          {llm_total}")
        print(f"    错误率:        {llm_error_rate*100:.1f}% ({llm_failed}/{llm_total})")
        print(f"    平均耗时:      {llm_avg_time:.1f} ms")
        print(f"")
        print(f"  RegEx 解析:")
        print(f"    次数:          {regex_total}")
        print(f"    错误率:        {regex_error_rate*100:.1f}% ({regex_failed}/{regex_total})")
        print(f"    平均耗时:      {regex_avg_time:.1f} ms")
        print(f"")
        print(f"  总体解析错误率:  {overall_error_rate*100:.1f}% ({total_failed}/{total})")
        print(f"  Arduino 成功率:  {arduino_success_rate*100:.1f}% ({arduino_success}/{len(arduino_entries)})")
        print(f"{'─' * 40}")

        summary = f"共执行 {total} 条命令，解析成功率 {(1-overall_error_rate)*100:.0f}%，Arduino 成功率 {arduino_success_rate*100:.0f}%"
        self._speak(summary)

        report = {
            "timestamp": datetime.now().isoformat(),
            "log_file": str(self.log_file),
            "total_commands": total,
            "total_time_seconds": round(total_time, 2),
            "llm": {
                "count": llm_total,
                "error_rate": round(llm_error_rate, 4),
                "failed_count": llm_failed,
                "avg_parse_time_ms": round(llm_avg_time, 2),
            },
            "regex": {
                "count": regex_total,
                "error_rate": round(regex_error_rate, 4),
                "failed_count": regex_failed,
                "avg_parse_time_ms": round(regex_avg_time, 2),
            },
            "overall": {
                "parse_error_rate": round(overall_error_rate, 4),
                "parse_failed_count": total_failed,
            },
            "arduino": {
                "total_sent": len(arduino_entries),
                "success_count": arduino_success,
                "success_rate": round(arduino_success_rate, 4),
            },
        }
        report_path = self.log_file.parent / f"report_{self.log_file.stem.replace('voice_controller_', '')}.json"
        try:
            with open(report_path, 'w', encoding='utf-8') as f:
                json.dump(report, f, ensure_ascii=False, indent=2)
            print(f"📄 报告已保存: {report_path}")
        except Exception as e:
            print(f"⚠️ 保存报告失败: {e}")

    def cleanup(self):
        if self.serial_conn and self.serial_conn.is_open:
            self.serial_conn.close()
        print("\n👋 已退出")


def main():
    parser = argparse.ArgumentParser(description="语音控制步进电机")
    parser.add_argument('--text', action='store_true', help='文本输入模式')
    parser.add_argument('--test', action='store_true', help='测试模式')
    parser.add_argument('--continuous', action='store_true', help='连续监听模式')
    parser.add_argument('--file', type=str, help='文件批处理模式：从指定文件读取命令')
    parser.add_argument('--status-json', action='store_true', help='E2E: 执行后输出 JSON 状态')
    parser.add_argument('--no-feedback', action='store_true', help='E2E: 禁用 TTS 语音反馈')
    parser.add_argument('--one-shot', action='store_true', help='E2E: 执行一次后退出')
    parser.add_argument('--no-llm', action='store_true', help='E2E: 禁用 LLM 解析，仅使用正则解析')
    args = parser.parse_args()

    controller = StepperVoiceController(
        test_mode=args.test,
        text_mode=args.text,
        file_path=args.file,
        status_json=args.status_json,
        no_feedback=args.no_feedback,
        one_shot=args.one_shot,
        no_llm=args.no_llm,
    )
    try:
        if args.file:
            controller.run_file()
        elif args.text:
            controller.run_text()
        elif args.continuous:
            controller.run_continuous()
        else:
            controller.run()
    except KeyboardInterrupt:
        controller.running = False
        controller.cleanup()


if __name__ == "__main__":
    main()
