#!/usr/bin/env python3
"""
语音控制舵机 - 语音控制器 (使用 Whisper 离线语音识别)

运行在 macOS 端，通过 USB 串口与 Arduino 通信。
按钮触发 -> Whisper 录音识别 -> 解析指令 -> 串口控制舵机 -> TTS 语音反馈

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


class ServoVoiceController:
    """语音控制舵机控制器 - Whisper 离线语音识别"""

    # 串口配置
    BAUDRATE = 115200

    # Whisper 配置
    WHISPER_MODEL_NAME = os.getenv("WHISPER_MODEL_NAME", "medium")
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
        self.current_angle = 90
        self.current_angles = {0: 90, 1: 90}  # 2 个舵机
        self.stepper_angles = {0: 0, 1: 0}     # 2 个步进电机角度
        self.stepper_speeds = {0: 5, 1: 5}     # 步进速度
        self.stepper_running = {0: False, 1: False}  # 连续旋转状态
        self.running = True
        self.serial_conn: Optional[serial.Serial] = None
        self.whisper_model = None
        self.t2s = opencc.OpenCC('t2s')
        # 跳过 LLM 初始化当 no_llm=True
        if not self.no_llm:
            self.llm_parser = LLMCommandParser()
        else:
            self.llm_parser = None
        if not self.no_feedback:
            self.tts = pyttsx3.init()
            self._setup_tts()
        else:
            self.tts = None
        # 文本模式/文件模式不需要加载 Whisper 模型
        if not self.text_mode and not self.file_path:
            self._load_whisper_model()

        # ─── 日志系统 ───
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
                # macOS: 使用系统原生 say 命令，真正阻塞直到语音结束
                subprocess.run(["say", text], check=True, timeout=30)
            else:
                # 其他平台: fallback 到 pyttsx3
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
            resp = self.serial_conn.readline().decode().strip()
            if resp == "READY":
                print(f"✅ 已连接 ({port})")
                self._speak("系统启动完成")
            else:
                print(f"⚠️ 非预期响应: '{resp}'")
            # 同步 Arduino 实际状态（串口打开可能触发 DTR 复位）
            self._sync_arduino_state()
            return True
        except Exception as e:
            print(f"❌ 串口连接失败 ({port}): {e}")
            self._speak("连接失败，请重新检查")
            return False

    def _sync_arduino_state(self):
        """查询 Arduino 当前状态并同步到本地"""
        if not self.serial_conn or not self.serial_conn.is_open:
            return
        try:
            self.serial_conn.write(b'Q\n')
            resp = self.serial_conn.readline().decode().strip()
            if resp.startswith("ALL,"):
                self._parse_all_response(resp)
                print(f"🔄 状态同步: servo={dict(self.current_angles)}")
        except Exception as e:
            print(f"⚠️ 状态同步失败: {e}")

    def _send_command(self, cmd: str, servo_id: int = 0) -> Optional[int]:
        """发送串口命令，返回新角度或 None

        Args:
            cmd: V2/V3 串口命令字符串 (如 'R,0,30' 或 'T,0,90,5')
            servo_id: 设备 ID，用于解析响应 (作为后备使用)
        """
        serial_cmd = cmd

        if self.test_mode:
            parts = cmd.split(',')
            action = parts[0]
            actual_id = int(parts[1]) if len(parts) >= 2 else servo_id
            value = int(parts[2]) if len(parts) >= 3 else 0
            speed = int(parts[3]) if len(parts) >= 4 else 5

            # ── 步进命令 (V3) ──
            if action in ('T', 'U', 'V', 'W', 'X', 'C', 'Z'):
                if action == 'T':
                    self.stepper_angles[actual_id] = value % 360
                elif action == 'U':
                    self.stepper_angles[actual_id] = (self.stepper_angles[actual_id] + value) % 360
                elif action == 'V':
                    self.stepper_angles[actual_id] = (self.stepper_angles[actual_id] - value) % 360
                elif action == 'W':
                    self.stepper_angles[actual_id] = 0
                elif action == 'X':
                    # X direction: 1=CW, 2=CCW; keep 0 as backward-compatible stop
                    speed = max(1, min(10, speed))
                    if value in (1, 2):
                        self.stepper_running[actual_id] = True
                    elif value == 0:
                        self.stepper_running[actual_id] = False
                    else:
                        return None
                    self.stepper_speeds[actual_id] = speed
                elif action == 'C':
                    self.stepper_speeds[actual_id] = value
                elif action == 'Z':
                    self.stepper_running[actual_id] = False
                return self.stepper_angles[actual_id]

            # ── 舵机命令 (V2) ──
            if action == 'R':
                self.current_angles[actual_id] -= value
            elif action == 'L':
                self.current_angles[actual_id] += value
            elif action == 'A':
                self.current_angles[actual_id] = value
            elif action == 'H':
                self.current_angles[actual_id] = 0
            # S 命令: 查询状态，不修改角度

            self.current_angles[actual_id] = max(0, min(180, self.current_angles[actual_id]))
            if actual_id == 0:
                self.current_angle = self.current_angles[0]
            return self.current_angles[actual_id]

        if not self.serial_conn or not self.serial_conn.is_open:
            if not self._connect_serial():
                return None
        if not self.serial_conn or not self.serial_conn.is_open:
            return None
        try:
            self.serial_conn.write((serial_cmd + '\n').encode())
            resp = self.serial_conn.readline().decode().strip()
            return self._parse_response(resp, servo_id)
        except Exception as e:
            print(f"❌ 通信失败: {e}")
            self.serial_conn = None
            return None

    def _parse_response(self, resp: str, servo_id: int = 0) -> Optional[int]:
        """解析 Arduino 响应 — V2 + V3

        支持:
        - V2:  OK,ID,angle  → 返回 angle
        - V3:  OKS,ID,angle → 返回 angle (步进)
        - ERR: ERR,code     → 返回当前角度
        - ALL: ALL,0:a,1:b  → 更新所有角度，返回 None
        """
        if resp.startswith("ALL,"):
            self._parse_all_response(resp)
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
            return self.current_angles.get(servo_id, self.current_angle)
        elif resp.startswith("ERR,"):
            print(f"❌ 错误码: {resp}")
            return self.current_angles.get(servo_id, self.current_angle)
        else:
            print(f"⚠️ 非预期响应: '{resp}'")
            return self.current_angles.get(servo_id, self.current_angle)

    def _parse_all_response(self, resp: str):
        """解析 ALL,0:angle,1:angle,S0:sa,S1:sb 批量状态
        V3 扩展: 包含 S0/S1 步进状态
        """
        data = resp[4:]  # 去掉 'ALL,'
        for pair in data.split(","):
            if ':' not in pair:
                continue
            key, angle = pair.split(":")
            if key.startswith('S'):
                idx = int(key[1:])
                self.stepper_angles[idx] = int(angle)
            else:
                idx = int(key)
                self.current_angles[idx] = int(angle)
                if idx == 0:
                    self.current_angle = int(angle)

    def _send_batch_command(self, cmd: str) -> Optional[dict]:
        """发送批量命令 (D/Q)，返回所有舵机角度字典或 None"""
        if self.test_mode:
            action = cmd.split(',')[0]
            if action == 'D':
                value = int(cmd.split(',')[1]) if ',' in cmd else 0
                for i in range(2):
                    self.current_angles[i] = value
                self.current_angle = self.current_angles[0]
                return dict(self.current_angles)
            elif action in ('Q', 'E'):
                return dict(self.current_angles)
            return None

        if not self.serial_conn or not self.serial_conn.is_open:
            if not self._connect_serial():
                return None
        try:
            self.serial_conn.write((cmd + '\n').encode())
            resp = self.serial_conn.readline().decode().strip()
            self._parse_all_response(resp)
            return dict(self.current_angles)
        except Exception as e:
            print(f"❌ 批量命令失败: {e}")
            self.serial_conn = None
            return None

    # ─── 设备类型识别 — V3 步进 — ───

    def _extract_device_type(self, text: str) -> str:
        """识别设备类型: stepper / servo"""
        if '步进' in text:
            return 'stepper'
        if '电机' in text and '舵机' not in text:
            return 'stepper'
        if '舵机' in text:
            return 'servo'
        return 'servo'  # 默认

    def _extract_speed(self, text: str) -> Optional[int]:
        """从文本中提取速度: 慢=2, 中=5, 快=8, 未提及=None"""
        if '慢速' in text or text.endswith('慢'):
            return 2
        if '中速' in text or text.endswith('中'):
            return 5
        if '快速' in text or text.endswith('快'):
            return 8
        return None

    def _extract_stepper_id(self, text: str) -> int:
        """提取步进编号: 一/1→0, 二/2→1, 默认 0"""
        cn_map = {'一': 0, '二': 1}
        m = re.search(r'(一|二)号步进', text)
        if m:
            return cn_map[m.group(1)]
        m = re.search(r'步进(一|二)号', text)
        if m:
            return cn_map[m.group(1)]
        m = re.search(r'步进([1-2])', text)
        if m:
            return int(m.group(1)) - 1
        m = re.search(r'([1-2])号步进', text)
        if m:
            return int(m.group(1)) - 1
        return 0

    # ─── 指令解析 — 舵机 — ───

    def _extract_servo_id(self, text: str) -> Optional[int]:
        """从文本中提取舵机编号

        识别模式 (优先级从高到低):
        - "舵机一号/舵机二号" → ID 0/1
        - "舵机一/舵机二" → ID 0/1
        - "舵机1/舵机2" → ID 0/1 (自动 -1)
        - "一号/二号" → ID 0/1
        - 未识别 → None (使用默认舵机 #0)
        """
        cn_num_map = {'一': 0, '二': 1, '两': 1}

        # 模式 1: "舵机X号" (X 为中文数字) — 最高优先级
        m = re.search(r'舵机(一|二|两)号', text)
        if m:
            return cn_num_map[m.group(1)]

        # 模式 2: "舵机X" (X 为中文数字，无"号")
        m = re.search(r'舵机(一|二|两)(?!号)', text)
        if m:
            return cn_num_map[m.group(1)]

        # 模式 3: "舵机1/2"
        m = re.search(r'舵机([1-2])', text)
        if m:
            return int(m.group(1)) - 1

        # 模式 4: "X号" (无前缀)
        m = re.search(r'(一|二|两)号', text)
        if m:
            return cn_num_map[m.group(1)]

        return None

    def _is_servo_mentioned(self, text: str) -> bool:
        """文本中是否明确提及了舵机"""
        return bool(re.search(r'舵机|[12一二][号度]', text))

    def _cn_to_num(self, text: str) -> str:
        """将中文数字转换为阿拉伯数字

        支持复杂组合: 四十五(45), 一百二十(120), 九十(90)
        """
        cn_digits = {'零': 0, '一': 1, '二': 2, '三': 3, '四': 4,
                     '五': 5, '六': 6, '七': 7, '八': 8, '九': 9}
        cn_multipliers = {'十': 10, '百': 100, '千': 1000, '万': 10000, '亿': 100000000}

        # 逐字符解析，将连续的数字部分转为数值
        result = ""
        current_num = 0  # 当前正在构建的数值
        in_number = False  # 是否在数字序列中

        i = 0
        while i < len(text):
            ch = text[i]

            # 中文数字
            if ch in cn_digits:
                digit = cn_digits[ch]
                if i + 1 < len(text) and text[i + 1] in cn_multipliers:
                    mult = cn_multipliers[text[i + 1]]
                    current_num += digit * mult
                    i += 2
                    in_number = True
                    continue
                else:
                    current_num = current_num * 10 + digit
                    i += 1
                    in_number = True
                    continue

            # 阿拉伯数字
            if ch.isdigit():
                digit = int(ch)
                if i + 1 < len(text) and text[i + 1] in cn_multipliers:
                    mult = cn_multipliers[text[i + 1]]
                    current_num += digit * mult
                    i += 2
                    in_number = True
                    continue
                else:
                    current_num = current_num * 10 + digit
                    i += 1
                    in_number = True
                    continue

            # 乘数（前面没数字的情况，如"十"=10）
            if ch in cn_multipliers:
                current_num += cn_multipliers[ch]
                i += 1
                in_number = True
                continue

            # 非数字字符 — 如果前面有数值，先输出
            if in_number:
                result += str(current_num)
                current_num = 0
                in_number = False

            result += ch
            i += 1

        # 末尾的数值
        if in_number:
            result += str(current_num)

        return result

    def _extract_angle(self, text: str, servo_id: Optional[int]) -> int:
        """从文本中提取角度数字

        当指定了舵机编号时，排除舵机编号相关表达，
        取剩余数字中的第一个作为角度。
        """
        if servo_id is not None:
            # 清理所有可能的舵机编号表达，避免误取
            cleaned = re.sub(r'舵机[1-2一二两]', '', text)
            cleaned = re.sub(r'[1-2一二两]号', '', cleaned)
            # 先转换中文数字
            cleaned = self._cn_to_num(cleaned)
            numbers = re.findall(r'\d+', cleaned)
        else:
            # 转换中文数字
            cleaned = self._cn_to_num(text)
            numbers = re.findall(r'\d+', cleaned)
        return int(numbers[0]) if numbers else 0

    def _servo_id_to_cn(self, servo_id: int) -> str:
        """舵机 ID 转中文名称: 0→一, 1→二"""
        names = ['一', '二']
        if 0 <= servo_id < len(names):
            return names[servo_id]
        return str(servo_id)

    def _parse_command(self, text: str) -> Optional[tuple]:
        """解析语音/文本指令，返回 (cmd, desc, device_id, device_type, speed)

        device_id: -1 表示批量, 0/1 表示单机
        device_type: 'servo' | 'stepper' | 'batch'
        speed: int | None (步进速度，舵机始终为 None)
        """
        text = re.sub(r'[，。？！、；：''"" ]+', ' ', text.lower().strip())
        text = re.sub(r'\s+', ' ', text)
        print(f"   [解析] '{text}'")

        # ── 批量指令 (最高优先级) ──
        if any(kw in text for kw in ['全部归零', '所有归零', '全部回零', '所有回零']):
            return ('D,0', '所有设备已归零', -1, 'batch', None)
        if any(kw in text for kw in ['全部归位', '所有归位', '全部复位', '所有复位']):
            return ('D,90', '所有设备归位', -1, 'batch', None)
        if any(kw in text for kw in ['汇报状态', '所有状态', '全部状态']):
            return ('E', '查询所有设备状态', -1, 'batch', None)
        if '所有停止' in text:
            return ('F', '所有步进已停止', -1, 'batch', None)
        if '舵机状态' in text or text == '状态':
            return ('Q', '查询舵机状态', -1, 'batch', None)

        # ── 确定设备类型 ──
        device_type = self._extract_device_type(text)

        # ── 步进指令 ──
        if device_type == 'stepper':
            sid = self._extract_stepper_id(text)
            speed = self._extract_speed(text) or 5
            cn = self._servo_id_to_cn(sid)
            has_explicit_id = bool(re.search(r'[1一][号度]|[2二][号度]', text))
            prefix = f'{cn}号步进' if sid > 0 or has_explicit_id else '步进'
            spd_name = {2: '慢速', 5: '中速', 8: '快速'}.get(speed, '')

            if any(kw in text for kw in ['归零', '回零', '复位', '重置']):
                return (f'W,{sid},0', f'{prefix}已归零', sid, 'stepper', None)

            if '停止' in text:
                return (f'Z,{sid},0', f'{prefix}已停止', sid, 'stepper', None)

            # 提取角度数字（供后续多个分支复用）
            cleaned = re.sub(r'步进[1-2一二]|步进', '', text)
            cleaned = re.sub(r'[1-2一二]号步进|[1-2一二]号', '', cleaned)
            # 转换中文数字
            cleaned = self._cn_to_num(cleaned)
            numbers = re.findall(r'\d+', cleaned)
            angle = int(numbers[0]) if numbers else 0

            # 连续旋转（不含具体角度）
            if any(kw in text for kw in ['连续旋转', '一直转', '连续转', '不停']):
                desc = f'{prefix}快速连续旋转' if speed == 8 else f'{prefix}开始连续旋转'
                return (f'X,{sid},1,{speed}', desc, sid, 'stepper', speed)

            # 正转/反转：含角度时作为相对角度转动，不含角度时作为连续旋转
            if '正转' in text:
                if angle > 0:
                    desc = f'{prefix}顺时针转动 {angle} 度' + (f'({spd_name})' if speed != 5 else '')
                    return (f'U,{sid},{angle},{speed}', desc, sid, 'stepper', speed)
                desc = f'{prefix}快速正转' if speed == 8 else f'{prefix}开始正转'
                return (f'X,{sid},1,{speed}', desc, sid, 'stepper', speed)

            if '反转' in text:
                if angle > 0:
                    desc = f'{prefix}逆时针转动 {angle} 度' + (f'({spd_name})' if speed != 5 else '')
                    return (f'V,{sid},{angle},{speed}', desc, sid, 'stepper', speed)
                desc = f'{prefix}快速反转' if speed == 8 else f'{prefix}开始反转'
                return (f'X,{sid},2,{speed}', desc, sid, 'stepper', speed)

            # 单独设速: 文本以速度词结尾 且 不含角度动作词
            has_angle_kw = any(kw in text for kw in ['转到', '调到', '设置', '定位', '顺时针', '向右', '逆时针', '向左'])
            if not has_angle_kw and (text.endswith(('慢', '中', '快')) or text.endswith(('慢速', '中速', '快速'))):
                return (f'C,{sid},{speed}', f'{prefix}速度已设为{spd_name}', sid, 'stepper', speed)

            if any(kw in text for kw in ['顺时针', '向右', '右转', '往右']):
                desc = f'{prefix}顺时针转动 {angle} 度' + (f'({spd_name})' if speed != 5 else '')
                return (f'U,{sid},{angle},{speed}', desc, sid, 'stepper', speed)
            if any(kw in text for kw in ['逆时针', '向左', '左转', '往左']):
                desc = f'{prefix}逆时针转动 {angle} 度' + (f'({spd_name})' if speed != 5 else '')
                return (f'V,{sid},{angle},{speed}', desc, sid, 'stepper', speed)
            if any(kw in text for kw in ['转到', '调到', '设置', '定位']):
                desc = f'{prefix}已转到 {angle} 度' + (f'({spd_name})' if speed != 5 else '')
                return (f'T,{sid},{angle},{speed}', desc, sid, 'stepper', speed)

            return None

        # ── 舵机指令 ──
        servo_id = self._extract_servo_id(text)
        if servo_id is None:
            servo_id = 0

        if any(kw in text for kw in ['归零', '回零', '复位', '重置']):
            desc = f'{self._servo_id_to_cn(servo_id)}号舵机归零' if servo_id > 0 else '归零'
            return (f'H,{servo_id},0', desc, servo_id, 'servo', None)

        if any(kw in text for kw in ['中间', '中间位置']):
            desc = f'{self._servo_id_to_cn(servo_id)}号舵机转到 90 度' if servo_id > 0 else '转到 90 度'
            return (f'A,{servo_id},90', desc, servo_id, 'servo', None)

        angle = self._extract_angle(text, servo_id)
        servo_mentioned = self._is_servo_mentioned(text)

        if servo_mentioned or servo_id > 0:
            servo_name = f'{self._servo_id_to_cn(servo_id)}号舵机' if servo_id > 0 else '一号舵机'
            if any(kw in text for kw in ['顺时针', '向右', '右转', '往右']):
                return (f'R,{servo_id},{angle}', f'{servo_name}顺时针转动 {angle} 度', servo_id, 'servo', None)
            if any(kw in text for kw in ['逆时针', '向左', '左转', '往左']):
                return (f'L,{servo_id},{angle}', f'{servo_name}逆时针转动 {angle} 度', servo_id, 'servo', None)
            if any(kw in text for kw in ['转到', '调到', '设置', '定位']):
                return (f'A,{servo_id},{angle}', f'{servo_name}转到 {angle} 度', servo_id, 'servo', None)
        else:
            if any(kw in text for kw in ['顺时针', '向右', '右转', '往右']):
                return (f'R,0,{angle}', f'顺时针转动 {angle} 度', 0, 'servo', None)
            if any(kw in text for kw in ['逆时针', '向左', '左转', '往左']):
                return (f'L,0,{angle}', f'逆时针转动 {angle} 度', 0, 'servo', None)
            if any(kw in text for kw in ['转到', '调到', '设置', '定位']):
                return (f'A,0,{angle}', f'转到 {angle} 度', 0, 'servo', None)
            numbers = re.findall(r'\d+', text)
            if numbers and len(text.replace(' ', '')) <= 5:
                return (f'A,0,{angle}', f'转到 {angle} 度', 0, 'servo', None)

        return None

    def _warn_if_angle_clamped(self, cmd_str: str, servo_id: int, entry: dict):
        """检查指令是否会导致角度越界，若越界则 TTS 提示并记录到日志"""
        if servo_id < 0 or servo_id not in self.current_angles:
            return
        parts = cmd_str.split(',')
        if len(parts) < 3:
            return
        action = parts[0]
        try:
            value = int(parts[2])
        except ValueError:
            return

        current = self.current_angles[servo_id]
        if action == 'R':
            target = current - value
        elif action == 'L':
            target = current + value
        elif action == 'A':
            target = value
        else:
            return

        if target < 0:
            self._speak_and_log(entry, "目标角度超出范围，已限制到 0 度")
        elif target > 180:
            self._speak_and_log(entry, "目标角度超出范围，已限制到 180 度")

    def _process_input(self, text: str):
        """统一的指令处理入口（语音和文本共用）—— 先 Regex，失败再 LLM"""
        entry = self._new_log_entry(text)
        self._speak_and_log(entry, f"收到指令: {text}")

        # --- Phase 1: 先走现有正则解析 ---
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
        """执行已解析的命令元组 (cmd_str, msg, device_id, device_type, speed) —— 带日志记录"""
        cmd_str, msg, device_id, device_type, speed = cmd
        print(f"🔧 执行: {cmd_str} (设备={device_id}, 类型={device_type})")

        entry["parsed_command"] = cmd_str
        entry["parsed_desc"] = msg
        entry["device_id"] = device_id
        entry["device_type"] = device_type

        arduino_start = time.time()

        if device_type == 'batch':
            # 批量指令 — V3 扩展为所有设备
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
                    parts = [f'{self._servo_id_to_cn(i)}号:{angles[i]}度' for i in range(2) if i in angles]
                    for i in range(2):
                        parts.append(f'步进{i}:{self.stepper_angles[i]}度')
                    entry["arduino_success"] = True
                    self._speak_and_log(entry, f"{msg}：{'，'.join(parts)}")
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
                    parts = [f'{self._servo_id_to_cn(i)}号:{angles[i]}度' for i in range(2) if i in angles]
                    if 'D' in cmd_str.split(',')[0]:
                        entry["arduino_success"] = True
                        self._speak_and_log(entry, msg)
                    else:
                        entry["arduino_success"] = True
                        self._speak_and_log(entry, f"{msg}：{'，'.join(parts)}")
                else:
                    entry["arduino_success"] = False
                    entry["arduino_error"] = "批量命令失败"
                    self._speak_and_log(entry, "执行失败")

        elif device_type == 'servo':
            # 单舵机指令 — 先检查越界
            self._warn_if_angle_clamped(cmd_str, device_id, entry)
            entry["arduino_sent"] = cmd_str
            new_angle = self._send_command(cmd_str, device_id)
            if new_angle is not None:
                self.current_angles[device_id] = new_angle
                if device_id == 0:
                    self.current_angle = new_angle
                entry["arduino_success"] = True
                entry["arduino_response"] = f"OK,{device_id},{new_angle}"
                self._speak_and_log(entry, f"{msg}，当前角度 {new_angle} 度")
            else:
                entry["arduino_success"] = False
                entry["arduino_error"] = "舵机命令执行失败"
                self._speak_and_log(entry, "执行失败")

        elif device_type == 'stepper':
            # V3: 步进指令 — 实际发送并更新状态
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

        # E2E: 输出 JSON 状态
        if self.status_json:
            self._print_status_json()

        self._write_log(entry)

    def _print_status_json(self):
        """输出当前所有设备状态为 JSON"""
        import json
        status = {
            "servo_angles": dict(self.current_angles),
            "stepper_angles": dict(self.stepper_angles),
            "stepper_running": dict(self.stepper_running),
            "stepper_speeds": dict(self.stepper_speeds),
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
        print(f"  语音控制舵机 - {mode_name}")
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
        import sys
        self._init_connection("文本测试模式")
        print("\n⌨️ 输入指令，Ctrl+C 退出\n", flush=True)

        while self.running:
            print("🎤 指令: ", end="", flush=True)
            line = sys.stdin.readline()
            if not line:  # EOF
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
        """文件批处理模式：读取文本文件，逐行执行命令"""
        self._init_connection("文件批处理模式")
        print(f"\n📄 读取命令文件: {self.file_path}\n", flush=True)

        # 读取文件
        try:
            with open(self.file_path, 'r', encoding='utf-8') as f:
                lines = f.readlines()
        except Exception as e:
            print(f"❌ 无法读取文件: {e}")
            sys.exit(1)

        # 过滤空行和注释行
        commands = []
        for i, line in enumerate(lines, 1):
            stripped = line.strip()
            if not stripped or stripped.startswith('#'):
                continue
            commands.append((i, stripped))

        print(f"📋 共 {len(commands)} 条命令待执行\n")
        self._speak(f"开始执行 {len(commands)} 条命令")

        # 逐行执行
        for line_num, text in commands:
            if not self.running:
                print("⏹ 用户中断")
                break
            print(f"\n{'─' * 40}")
            print(f"[{line_num}/{len(commands)}] {text}")
            print(f"{'─' * 40}")
            self._process_input(text)
            time.sleep(0.1)  # 命令间短暂间隔（TTS 已在 _speak 中留缓冲）

        # 执行完毕，输出报告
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

        # 读取所有日志条目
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

        # 统计计算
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

        # 终端输出报告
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

        # TTS 播报摘要
        summary = f"共执行 {total} 条命令，解析成功率 {(1-overall_error_rate)*100:.0f}%，Arduino 成功率 {arduino_success_rate*100:.0f}%"
        self._speak(summary)

        # 保存报告为 JSON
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
    parser = argparse.ArgumentParser(description="语音控制舵机")
    parser.add_argument('--text', action='store_true', help='文本输入模式')
    parser.add_argument('--test', action='store_true', help='测试模式')
    parser.add_argument('--continuous', action='store_true', help='连续监听模式')
    parser.add_argument('--file', type=str, help='文件批处理模式：从指定文件读取命令')
    parser.add_argument('--status-json', action='store_true', help='E2E: 执行后输出 JSON 状态')
    parser.add_argument('--no-feedback', action='store_true', help='E2E: 禁用 TTS 语音反馈')
    parser.add_argument('--one-shot', action='store_true', help='E2E: 执行一次后退出')
    parser.add_argument('--no-llm', action='store_true', help='E2E: 禁用 LLM 解析，仅使用正则解析')
    args = parser.parse_args()

    controller = ServoVoiceController(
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
