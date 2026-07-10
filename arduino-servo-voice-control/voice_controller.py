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
    BOARD_STEPPER_COUNT = 2
    BOARD_COUNT = 3
    STEPPER_COUNT = BOARD_STEPPER_COUNT * BOARD_COUNT
    STEPS_PER_REV = 4096
    SERIAL_READ_SLICE = 0.2
    SERIAL_RESPONSE_MARGIN = 1.0
    SERIAL_RESPONSE_MIN_TIMEOUT = 2.0
    PORT_INCLUDE_KEYWORDS = (
        'arduino',
        'usbmodem',
        'usbserial',
        'wchusbserial',
        'ch340',
        'wch',
        'cp210',
        'ftdi',
        'usb serial',
        'usb-serial',
        'slab_usbtouart',
        'acm',
    )
    PORT_EXCLUDE_KEYWORDS = (
        'boot',
        'bluetooth',
        'incoming-port',
        'incoming port',
        'debug-console',
        'debug console',
    )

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
    MIN_VOICED_FRAMES = 3

    # Whisper 抗幻觉配置
    WHISPER_NO_SPEECH_THRESHOLD = 0.6
    WHISPER_LOGPROB_THRESHOLD = -1.0
    WHISPER_COMPRESSION_RATIO_THRESHOLD = 2.4
    WHISPER_TEMPERATURE = 0.0
    WHISPER_HALLUCINATION_PATTERNS = (
        "关注",
        "订阅",
        "点赞",
        "转发",
        "收藏",
        "谢谢观看",
        "感谢观看",
        "下期见",
    )

    # 步进命名配置（可修改）
    STEPPER_NAMES = {
        0: "张飞",
        1: "赵云",
        2: "前张飞",
        3: "前赵云",
        4: "右张飞",
        5: "右赵云",
    }
    STEPPER_ALIASES = {
        0: ["章飞"],
        1: ["照云"],
        2: ["前章飞"],
        3: ["前照云"],
        4: ["右章飞", "又张飞"],
        5: ["右照云", "又赵云"],
    }

    def __init__(
        self,
        test_mode: bool = False,
        status_json: bool = False,
        no_feedback: bool = False,
        one_shot: bool = False,
        no_llm: bool = False,
        text_mode: bool = False,
        file_path: Optional[str] = None,
        board_count: Optional[int] = None,
    ):
        self.test_mode = test_mode
        self.text_mode = text_mode
        self.file_path = file_path
        self.status_json = status_json
        self.no_feedback = no_feedback
        self.one_shot = one_shot
        self.no_llm = no_llm
        self.board_count = self._resolve_board_count(board_count)
        self.stepper_count = self.board_count * self.BOARD_STEPPER_COUNT

        # 步进状态
        self.stepper_angles = {i: 0 for i in range(self.STEPPER_COUNT)}
        self.stepper_speeds = {i: 5 for i in range(self.STEPPER_COUNT)}
        self.stepper_running = {i: False for i in range(self.STEPPER_COUNT)}

        self.running = True
        self.serial_conn: Optional[serial.Serial] = None
        self.serial_conns: dict[int, serial.Serial] = {}
        self.whisper_model = None
        self.t2s = opencc.OpenCC('t2s')
        self.macos_tts_voice: Optional[str] = None

        # 拼音指令匹配器
        self.matcher = StepperCommandMatcher(self.STEPPER_NAMES, self.STEPPER_ALIASES)

        # LLM 解析器
        if not self.no_llm:
            self.llm_parser = LLMCommandParser(
                stepper_names=self.STEPPER_NAMES,
                stepper_aliases=self.STEPPER_ALIASES,
            )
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

    def _resolve_board_count(self, board_count: Optional[int]) -> int:
        if board_count is not None:
            return max(1, min(board_count, self.BOARD_COUNT))

        env_board_count = os.getenv("ARDUINO_BOARD_COUNT")
        if env_board_count:
            try:
                return max(1, min(int(env_board_count), self.BOARD_COUNT))
            except ValueError:
                pass

        return self.BOARD_COUNT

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
        self.macos_tts_voice = self._detect_macos_tts_voice()
        self.tts.setProperty('rate', 180)
        self.tts.setProperty('volume', 0.9)
        for v in self.tts.getProperty('voices'):
            if any(kw in v.name.lower() for kw in ['tingting', 'sinji', 'meijia', 'zh', 'zh-cn']):
                self.tts.setProperty('voice', v.id)
                print(f"✅ TTS 语音: {v.name}")
                if self.macos_tts_voice is None:
                    self.macos_tts_voice = v.name
                break

        if platform.system() == "Darwin" and self.macos_tts_voice:
            print(f"✅ macOS TTS 语音: {self.macos_tts_voice}")

    def _detect_macos_tts_voice(self) -> Optional[str]:
        if platform.system() != "Darwin":
            return None

        preferred = os.getenv("MACOS_TTS_VOICE")
        if preferred:
            return preferred

        try:
            result = subprocess.run(
                ["say", "-v", "?"],
                check=True,
                capture_output=True,
                text=True,
                timeout=5,
            )
        except Exception:
            return None

        available = set()
        for line in result.stdout.splitlines():
            parts = line.split()
            if parts:
                available.add(parts[0])

        for voice in ["Tingting", "Meijia", "Sin-Ji"]:
            if voice in available:
                return voice

        return None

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
        voiced_frames = 0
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
                    voiced_frames += 1
        finally:
            stream.stop_stream()
            stream.close()
            pa.terminate()

        if voiced_frames < self.MIN_VOICED_FRAMES:
            print("🔇 有效语音过短，跳过识别")
            return None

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
                wav_path,
                language=self.WHISPER_LANGUAGE,
                verbose=False,
                fp16=False,
                temperature=self.WHISPER_TEMPERATURE,
                condition_on_previous_text=False,
                no_speech_threshold=self.WHISPER_NO_SPEECH_THRESHOLD,
                logprob_threshold=self.WHISPER_LOGPROB_THRESHOLD,
                compression_ratio_threshold=self.WHISPER_COMPRESSION_RATIO_THRESHOLD,
            )
            text = result.get('text', '').strip().strip('.')
            if not text:
                return None

            text = self.t2s.convert(text)
            if self._looks_like_whisper_hallucination(text):
                print(f"⚠️ 检测到疑似 Whisper 幻觉输出，已忽略: {text}")
                return None

            return text
        except Exception as e:
            print(f"❌ 识别失败: {e}")
            return None
        finally:
            if os.path.exists(wav_path):
                os.unlink(wav_path)

    def _looks_like_whisper_hallucination(self, text: str) -> bool:
        normalized = re.sub(r"\s+", "", text)
        if not normalized:
            return False

        hits = sum(1 for pattern in self.WHISPER_HALLUCINATION_PATTERNS if pattern in normalized)
        if hits >= 2:
            return True

        if len(normalized) >= 12 and any(pattern in normalized for pattern in self.WHISPER_HALLUCINATION_PATTERNS):
            return True

        return False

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
                say_cmd = ["say"]
                if self.macos_tts_voice:
                    say_cmd.extend(["-v", self.macos_tts_voice])
                say_cmd.append(text)
                subprocess.run(say_cmd, check=True, timeout=30)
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
        ports = self._find_arduino_ports()
        return ports[0] if ports else None

    def _port_metadata(self, port) -> str:
        parts = [
            getattr(port, 'device', ''),
            getattr(port, 'description', ''),
            getattr(port, 'manufacturer', ''),
            getattr(port, 'product', ''),
            getattr(port, 'interface', ''),
            getattr(port, 'hwid', ''),
        ]
        return ' '.join(str(part).lower() for part in parts if part)

    def _score_arduino_port(self, port) -> int:
        text = self._port_metadata(port)
        if any(keyword in text for keyword in self.PORT_EXCLUDE_KEYWORDS):
            return -1

        score = 0
        if 'arduino' in text:
            score += 5
        if any(keyword in text for keyword in ('usbmodem', 'usbserial', 'wchusbserial', 'acm')):
            score += 4
        if any(keyword in text for keyword in ('ch340', 'wch', 'cp210', 'ftdi', 'usb serial', 'usb-serial', 'slab_usbtouart')):
            score += 3
        if getattr(port, 'vid', None) is not None or getattr(port, 'pid', None) is not None:
            score += 1

        return score if score > 0 else -1

    def _raw_usb_device_nodes(self) -> list[str]:
        nodes = []
        for pattern in ('/dev/cu.*', '/dev/tty.*'):
            for path in Path('/').glob(pattern.lstrip('/')):
                node = str(path)
                lower = node.lower()
                if any(keyword in lower for keyword in self.PORT_EXCLUDE_KEYWORDS):
                    continue
                if any(keyword in lower for keyword in self.PORT_INCLUDE_KEYWORDS):
                    nodes.append(node)
        return sorted(dict.fromkeys(nodes))

    def _visible_serial_ports(self) -> list[str]:
        visible = []
        for port in serial.tools.list_ports.comports():
            text = self._port_metadata(port)
            if any(keyword in text for keyword in self.PORT_EXCLUDE_KEYWORDS):
                continue
            visible.append(f"{port.device} ({port.description})")
        return visible

    def _find_arduino_ports(self) -> list[str]:
        env_ports = os.getenv("ARDUINO_PORTS")
        if env_ports:
            ports = [p.strip() for p in env_ports.split(",") if p.strip()]
            return ports

        ranked_ports: list[tuple[int, str]] = []
        for port in serial.tools.list_ports.comports():
            score = self._score_arduino_port(port)
            if score >= 0:
                ranked_ports.append((score, port.device))

        ranked_ports.sort(key=lambda item: (-item[0], item[1]))
        ports = [device for _, device in ranked_ports]

        for node in self._raw_usb_device_nodes():
            if node not in ports:
                ports.append(node)

        return ports

    def _probe_serial_connection(self, port: str) -> tuple[Optional[serial.Serial], Optional[str]]:
        """打开串口并用 READY 或只读状态查询确认面板可用。"""
        try:
            conn = serial.Serial(port=port, baudrate=self.BAUDRATE, timeout=2, write_timeout=2)
        except Exception as exc:
            return None, f"{port}: {exc}"

        try:
            time.sleep(2.5)
            startup = conn.readline().decode(errors='ignore').strip()
            if startup == "READY":
                return conn, None

            if startup:
                print(f"⚠️ {port} 启动响应非 READY: '{startup}'")

            conn.write(b'E\n')
            status = self._read_command_response(conn, -1, self.SERIAL_RESPONSE_MIN_TIMEOUT + 1.0)
            if status.startswith("ALL,"):
                print(f"ℹ️ {port} 未返回 READY，但状态查询可用")
                return conn, None

            conn.close()
            detail = startup or status or "无响应"
            return None, f"{port}: 握手失败 ({detail})"
        except Exception as exc:
            try:
                conn.close()
            except Exception:
                pass
            return None, f"{port}: {exc}"

    def _connect_serial(self) -> bool:
        if self.test_mode:
            print("🧪 测试模式")
            return True
        ports = self._find_arduino_ports()
        if not ports:
            print("❌ 未检测到 Arduino 面板")
            visible = self._visible_serial_ports()
            if visible:
                print("   当前可见串口:")
                for port in visible:
                    print(f"   - {port}")
            print("   如面板已上电但仍不可见，优先检查数据线是否支持数据传输，以及 CH340/CP210 驱动是否已安装")
            return False

        requested_boards = self.board_count
        errors: list[str] = []
        try:
            self.serial_conns = {}
            print(f"🔎 候选串口: {', '.join(ports)}")
            board_id = 0
            for port in ports:
                if board_id >= requested_boards:
                    break
                print(f"⏳ 等待 Arduino 面板 {board_id} 初始化...")
                conn, error = self._probe_serial_connection(port)
                if conn is None:
                    errors.append(error or f"{port}: 未知错误")
                    continue
                print(f"✅ 面板 {board_id} 已连接 ({port})")
                self.serial_conns[board_id] = conn
                board_id += 1

            if not self.serial_conns:
                for err in errors:
                    print(f"❌ 串口连接失败: {err}")
                return False

            for err in errors:
                print(f"⚠️ 已跳过串口: {err}")

            self.board_count = len(self.serial_conns)
            self.stepper_count = self.board_count * self.BOARD_STEPPER_COUNT
            if self.board_count < requested_boards:
                print(f"⚠️ 仅连接到 {self.board_count} 块面板，进入部分面板模式")

            self.serial_conn = self.serial_conns.get(0)
            self._speak("系统启动完成")
            self._sync_arduino_state()
            return True
        except Exception as e:
            print(f"❌ 串口连接失败: {e}")
            self._speak("连接失败，请重新检查")
            return False

    def _sync_arduino_state(self):
        """查询 Arduino 当前状态并同步到本地"""
        if not self.serial_conns:
            return
        try:
            for board_id, conn in self.serial_conns.items():
                if not conn.is_open:
                    continue
                conn.write(b'E\n')
                resp = conn.readline().decode().strip()
                if resp.startswith("ALL,"):
                    self._parse_all_response(resp, board_id)
            print(f"🔄 状态同步: stepper={dict(self.stepper_angles)}")
        except Exception as e:
            print(f"⚠️ 状态同步失败: {e}")

    def _board_index_for_device(self, device_id: int) -> int:
        return device_id // self.BOARD_STEPPER_COUNT

    def _local_device_id(self, device_id: int) -> int:
        return device_id % self.BOARD_STEPPER_COUNT

    def _global_device_id(self, board_id: int, local_device_id: int) -> int:
        return board_id * self.BOARD_STEPPER_COUNT + local_device_id

    def _estimate_serial_timeout(self, cmd: str, device_id: int) -> float:
        parts = cmd.split(',')
        action = parts[0] if parts else ''
        speed = int(parts[3]) if len(parts) >= 4 else 5
        speed = max(1, min(10, speed))

        if action not in {'T', 'U', 'V', 'W'}:
            return self.SERIAL_RESPONSE_MIN_TIMEOUT

        delay_ms = 20 + (speed - 1) * (2 - 20) / 9
        current_angle = self.stepper_angles.get(device_id, 0)
        if action == 'T' and len(parts) >= 3:
            target_angle = int(parts[2]) % 360
            diff = target_angle - current_angle
            if diff > 180:
                diff -= 360
            if diff < -180:
                diff += 360
            angle_delta = abs(diff)
        elif action == 'W':
            angle_delta = min(abs(current_angle), abs(360 - current_angle))
        else:
            angle_delta = abs(int(parts[2])) if len(parts) >= 3 else 0

        steps = angle_delta * self.STEPS_PER_REV / 360.0
        move_seconds = steps * delay_ms / 1000.0
        return max(self.SERIAL_RESPONSE_MIN_TIMEOUT, move_seconds + self.SERIAL_RESPONSE_MARGIN)

    def _read_command_response(self, conn: serial.Serial, board_id: int, timeout_seconds: float) -> str:
        deadline = time.time() + timeout_seconds
        previous_timeout = conn.timeout
        conn.timeout = min(self.SERIAL_READ_SLICE, timeout_seconds)
        try:
            while time.time() < deadline:
                resp = conn.readline().decode(errors='ignore').strip()
                if not resp:
                    continue
                if resp == "BTN_PRESSED":
                    continue
                if resp.startswith(("OKS,", "OK,", "ERR,", "ALL,")):
                    return resp
                print(f"   [Arduino {board_id}] {resp}")
        finally:
            conn.timeout = previous_timeout

        return ""

    def _rewrite_command_for_board(self, cmd: str, device_id: int) -> str:
        parts = cmd.split(',')
        if len(parts) >= 2:
            parts[1] = str(self._local_device_id(device_id))
        return ','.join(parts)

    def _get_board_conn(self, board_id: int) -> Optional[serial.Serial]:
        if self.test_mode:
            return None
        return self.serial_conns.get(board_id)

    def _send_command(self, cmd: str, device_id: int = 0) -> Optional[int]:
        """发送串口命令，返回新角度或 None"""
        if device_id >= self.stepper_count:
            print(f"⚠️ 设备 {device_id} 超出当前已连接步进数 {self.stepper_count}")
            return None
        if self.test_mode:
            parts = cmd.split(',')
            action = parts[0]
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
            return self.stepper_angles[actual_id]

        board_id = self._board_index_for_device(device_id)
        conn = self._get_board_conn(board_id)
        if not conn or not conn.is_open:
            if not self._connect_serial():
                return None
        conn = self._get_board_conn(board_id)
        if not conn or not conn.is_open:
            return None
        try:
            board_cmd = self._rewrite_command_for_board(cmd, device_id)
            conn.write((board_cmd + '\n').encode())
            resp = self._read_command_response(
                conn,
                board_id,
                self._estimate_serial_timeout(cmd, device_id),
            )
            return self._parse_response(resp, device_id, board_id)
        except Exception as e:
            print(f"❌ 通信失败: {e}")
            self.serial_conns.pop(board_id, None)
            if board_id == 0:
                self.serial_conn = None
            return None

    def _parse_response(self, resp: str, device_id: int = 0, board_id: Optional[int] = None) -> Optional[int]:
        """解析 Arduino 响应"""
        if resp.startswith("ALL,"):
            self._parse_all_response(resp, board_id or self._board_index_for_device(device_id))
            return None
        if resp.startswith("OKS,"):
            parts = resp.split(",")
            if len(parts) == 3:
                return int(parts[2])
            print(f"⚠️ 非预期步进响应: '{resp}'")
            return None
        if resp.startswith("OK,"):
            parts = resp.split(",")
            if len(parts) == 3:
                return int(parts[2])
            print(f"⚠️ 非预期响应: '{resp}'")
            return self.stepper_angles.get(device_id, 0)
        if resp == "":
            print("⚠️ Arduino 响应超时")
            return self.stepper_angles.get(device_id, 0)
        elif resp.startswith("ERR,"):
            print(f"❌ 错误码: {resp}")
            return self.stepper_angles.get(device_id, 0)
        else:
            print(f"⚠️ 非预期响应: '{resp}'")
            return self.stepper_angles.get(device_id, 0)

    def _parse_all_response(self, resp: str, board_id: int = 0):
        """解析 ALL,S0:a,S1:b 批量状态"""
        data = resp[4:]  # 去掉 'ALL,'
        for pair in data.split(","):
            if ':' not in pair:
                continue
            key, angle = pair.split(":")
            idx_text = key[1:] if key.startswith('S') else key
            if idx_text.isdigit():
                local_id = int(idx_text)
                idx = self._global_device_id(board_id, local_id)
                if idx in self.stepper_angles:
                    self.stepper_angles[idx] = int(angle)

    def _send_batch_command(self, cmd: str) -> Optional[dict]:
        """发送批量命令 (D/E/F)"""
        if self.test_mode:
            action = cmd.split(',')[0]
            if action == 'D':
                value = int(cmd.split(',')[1]) if ',' in cmd else 0
                for i in range(self.stepper_count):
                    self.stepper_angles[i] = value
                    self.stepper_running[i] = False
                return dict(self.stepper_angles)
            elif action == 'E':
                return dict(self.stepper_angles)
            elif action == 'F':
                for i in range(self.stepper_count):
                    self.stepper_running[i] = False
                return dict(self.stepper_angles)
            return None

        if not self.serial_conns:
            if not self._connect_serial():
                return None
        try:
            action = cmd.split(',')[0]
            if action == 'F':
                for board_id, conn in self.serial_conns.items():
                    if conn.is_open:
                        conn.write((cmd + '\n').encode())
                        self._read_command_response(conn, board_id, self.SERIAL_RESPONSE_MIN_TIMEOUT)
                    for local_id in range(self.BOARD_STEPPER_COUNT):
                        self.stepper_running[self._global_device_id(board_id, local_id)] = False
                return dict(self.stepper_angles)

            for board_id, conn in self.serial_conns.items():
                if not conn.is_open:
                    continue
                conn.write((cmd + '\n').encode())
                resp = self._read_command_response(conn, board_id, self.SERIAL_RESPONSE_MIN_TIMEOUT + 6.0)
                if resp.startswith('ALL,'):
                    self._parse_all_response(resp, board_id)

            if action == 'D':
                for i in range(self.stepper_count):
                    self.stepper_running[i] = False
            return dict(self.stepper_angles)
        except Exception as e:
            print(f"❌ 批量命令失败: {e}")
            self.serial_conns = {}
            self.serial_conn = None
            return None

    # ─── 指令解析 ───

    def _parse_command(self, text: str) -> Optional[tuple]:
        """解析语音/文本指令，返回 (cmd, desc, device_id, device_type, speed)

        使用拼音归一化 + 模糊匹配，支持同音字容错。
        """
        print(f"   [解析] '{text}'")
        return self.matcher.match(text)

    def _attempt_parse(self, entry: dict, parser_type: str, text: str, parser):
        """执行一次解析尝试，并统一记录耗时、结果和错误。"""
        parser_labels = {
            "regex": "RegEx",
            "llm": "LLM",
        }
        parser_label = parser_labels.get(parser_type, parser_type.upper())
        entry["parse_start_time"] = time.time()
        try:
            result = parser(text)
        except Exception as e:
            entry["parse_end_time"] = time.time()
            entry["parse_duration_ms"] = round((entry["parse_end_time"] - entry["parse_start_time"]) * 1000, 2)
            entry["parser_type"] = parser_type
            entry["parse_success"] = False
            entry["parse_error"] = f"{parser_label} 异常: {e}"
            return None

        entry["parse_end_time"] = time.time()
        entry["parse_duration_ms"] = round((entry["parse_end_time"] - entry["parse_start_time"]) * 1000, 2)
        entry["parser_type"] = parser_type
        entry["parse_success"] = bool(result)
        entry["parse_error"] = None if result else f"{parser_label} 无法解析"
        return result

    def _record_parsed_command(self, entry: dict, cmd):
        """将已解析命令的核心信息写入日志上下文。"""
        entry["parsed_command"] = cmd[0]
        entry["parsed_desc"] = cmd[1]
        entry["device_id"] = cmd[2]
        entry["device_type"] = cmd[3]

    def _mark_arduino_failure(self, entry: dict, error: str):
        entry["arduino_success"] = False
        entry["arduino_error"] = error
        self._speak_and_log(entry, "执行失败")

    def _update_stepper_running_state(self, device_id: int, cmd_str: str):
        action = cmd_str.split(',')[0]
        if action == 'X':
            direction = int(cmd_str.split(',')[2])
            if direction in (1, 2):
                self.stepper_running[device_id] = True
            elif direction == 0:
                self.stepper_running[device_id] = False
        elif action == 'Z':
            self.stepper_running[device_id] = False

    def _execute_batch_command(self, cmd_str: str, msg: str, entry: dict):
        entry["arduino_sent"] = cmd_str

        if cmd_str == 'F':
            self._send_batch_command('F')
            for i in range(self.stepper_count):
                self.stepper_running[i] = False
            entry["arduino_success"] = True
            self._speak_and_log(entry, msg)
            return

        angles = self._send_batch_command(cmd_str)
        if angles is None:
            error = "查询失败" if cmd_str == 'E' else "批量归零失败" if cmd_str.startswith('D') else "批量命令失败"
            self._mark_arduino_failure(entry, error)
            return

        if cmd_str.startswith('D'):
            for i in range(self.stepper_count):
                self.stepper_running[i] = False
            entry["arduino_success"] = True
            self._speak_and_log(entry, msg)
            return

        if cmd_str == 'E':
            parts = [f'{self.STEPPER_NAMES[i]}:{self.stepper_angles[i]}度' for i in range(self.stepper_count)]
            entry["arduino_success"] = True
            self._speak_and_log(entry, f"{msg}：{', '.join(parts)}")
            return

        entry["arduino_success"] = True
        self._speak_and_log(entry, msg)

    def _execute_stepper_command(self, cmd_str: str, msg: str, device_id: int, entry: dict):
        entry["arduino_sent"] = cmd_str
        new_angle = self._send_command(cmd_str, device_id)
        if new_angle is None:
            self._mark_arduino_failure(entry, "步进命令执行失败")
            return

        self.stepper_angles[device_id] = new_angle
        self._update_stepper_running_state(device_id, cmd_str)
        entry["arduino_success"] = True
        entry["arduino_response"] = f"OKS,{device_id},{new_angle}"
        self._speak_and_log(entry, msg)

    # ─── 指令处理 ───

    def _process_input(self, text: str):
        """统一的指令处理入口（语音和文本共用）—— 先 Regex，失败再 LLM"""
        entry = self._new_log_entry(text)
        self._speak_and_log(entry, f"收到指令: {text}")

        # --- Phase 1: 拼音模糊匹配 ---
        cmd = self._attempt_parse(entry, "regex", text, self._parse_command)
        if cmd:
            self._record_parsed_command(entry, cmd)
            self._execute_parsed_command(cmd, entry)
            self._write_log(entry)
            return
        if entry["parse_error"] and "异常" in entry["parse_error"]:
            print(f"⚠️ RegEx 解析异常: {entry['parse_error'].split(': ', 1)[1]}, 尝试 LLM...", flush=True)
        else:
            print("🤖 RegEx 无法解析，尝试 LLM...", flush=True)

        # --- Phase 2: Regex 失败后尝试 LLM ---
        if not self.no_llm and self.llm_parser and self.llm_parser.available:
            llm_results = self._attempt_parse(entry, "llm", text, self.llm_parser.parse)
            if llm_results:
                print(f"🤖 LLM 解析成功，共 {len(llm_results)} 条命令", flush=True)
                for cmd in llm_results:
                    self._execute_parsed_command(cmd, entry)
                self._write_log(entry)
                return

        self._speak_and_log(entry, f"无法理解命令: {text}")
        self._write_log(entry)

    def _execute_parsed_command(self, cmd, entry: dict):
        """执行已解析的命令元组 (cmd_str, msg, device_id, device_type, speed)"""
        cmd_str, msg, device_id, device_type, speed = cmd
        print(f"🔧 执行: {cmd_str} (设备={device_id}, 类型={device_type})")

        self._record_parsed_command(entry, cmd)

        if device_type == 'batch':
            self._execute_batch_command(cmd_str, msg, entry)

        elif device_type == 'stepper':
            self._execute_stepper_command(cmd_str, msg, device_id, entry)

        if self.status_json:
            self._print_status_json()

        self._write_log(entry)

    def _print_status_json(self):
        """输出当前所有设备状态为 JSON"""
        status = {
            "stepper_angles": dict(self.stepper_angles),
            "stepper_running": dict(self.stepper_running),
            "stepper_speeds": dict(self.stepper_speeds),
        }
        print(f"[E2E_STATUS] {json.dumps(status, ensure_ascii=False)}", flush=True)

    # ─── 按钮监听 ───

    def _wait_for_button(self) -> bool:
        if self.test_mode:
            return True
        if not self.serial_conns:
            print("❌ 串口未连接，无法监听按钮")
            return False
        print("⏳ 等待按钮...")
        while self.running:
            try:
                for board_id, conn in self.serial_conns.items():
                    if conn.in_waiting > 0:
                        line = conn.readline().decode().strip()
                        if line == "BTN_PRESSED":
                            print(f"🔘 按钮按下! (面板 {board_id})")
                            return True
                        elif line and not line.startswith(("OK,", "ERR,")):
                            print(f"   [Arduino {board_id}] {line}")
                time.sleep(0.01)
            except Exception as e:
                print(f"❌ 串口错误: {e}")
                self.serial_conns = {}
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
        for conn in list(self.serial_conns.values()):
            if conn and conn.is_open:
                conn.close()
        print("\n👋 已退出")


def main():
    parser = argparse.ArgumentParser(description="语音控制步进电机")
    parser.add_argument('--text', action='store_true', help='文本输入模式')
    parser.add_argument('--test', action='store_true', help='测试模式')
    parser.add_argument('--continuous', action='store_true', help='连续监听模式')
    parser.add_argument('--file', type=str, help='文件批处理模式：从指定文件读取命令')
    parser.add_argument('--boards', type=int, default=None, help='仅使用指定数量的 Arduino 面板，默认自动检测')
    parser.add_argument('--status-json', action='store_true', help='E2E: 执行后输出 JSON 状态')
    parser.add_argument('--no-feedback', action='store_true', help='E2E: 禁用 TTS 语音反馈')
    parser.add_argument('--one-shot', action='store_true', help='E2E: 执行一次后退出')
    parser.add_argument('--no-llm', action='store_true', help='E2E: 禁用 LLM 解析，仅使用正则解析')
    args = parser.parse_args()

    controller = StepperVoiceController(
        test_mode=args.test,
        text_mode=args.text,
        file_path=args.file,
        board_count=args.boards,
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


ServoVoiceController = StepperVoiceController
