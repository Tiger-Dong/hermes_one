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
from typing import Optional

import numpy as np
import pyaudio
import serial
import serial.tools.list_ports
import pyttsx3
import whisper
import opencc


class ServoVoiceController:
    """语音控制舵机控制器 - Whisper 离线语音识别"""

    # 串口配置
    BAUDRATE = 115200

    # Whisper 配置
    WHISPER_MODEL_NAME = "medium"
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

    def __init__(self, test_mode: bool = False):
        self.test_mode = test_mode
        self.current_angle = 90
        self.current_angles = {0: 90, 1: 90, 2: 90, 3: 90}  # 多舵机角度
        self.running = True
        self.serial_conn: Optional[serial.Serial] = None
        self.whisper_model = None
        self.tts = pyttsx3.init()
        self.t2s = opencc.OpenCC('t2s')
        self._setup_tts()
        self._load_whisper_model()

        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)

    def _signal_handler(self, signum, frame):
        self.running = False

    def _setup_tts(self):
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
        print(f"🔊 {text}")
        try:
            self.tts.say(text)
            self.tts.runAndWait()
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
                return True
            print(f"⚠️ 非预期响应: '{resp}'")
            return True
        except Exception as e:
            print(f"❌ 串口连接失败 ({port}): {e}")
            self._speak("连接失败，请重新检查")
            return False

    def _send_command(self, cmd: str, servo_id: int = 0) -> Optional[int]:
        """发送串口命令，返回新角度或 None

        Args:
            cmd: 串口命令字符串 (如 'R,30' 或 'R,0,30')
            servo_id: 舵机 ID，默认 0。用于构建 V2 格式命令和解析响应
        """
        # 判断是否需要追加舵机 ID
        comma_count = cmd.count(',')
        if comma_count == 1:
            # V1 格式: action,value → 转为 V2: action,id,value
            parts = cmd.split(',', 1)
            serial_cmd = f"{parts[0]},{servo_id},{parts[1]}"
        else:
            # V2 格式 (已含舵机ID) 或 Q/S 等单参数命令 → 直接发送
            serial_cmd = cmd

        if self.test_mode:
            # 模拟执行 — 直接从 cmd 解析 (不经过 serial_cmd 重建)
            action = cmd.split(',')[0]

            # 确定实际的舵机 ID 和值
            if comma_count >= 2:
                # V2 格式: action,id,value
                parts = cmd.split(',')
                actual_id = int(parts[1])
                value = int(parts[2])
            elif comma_count == 1:
                # V1 格式: action,value (用传入的 servo_id)
                actual_id = servo_id
                value = int(cmd.split(',')[1])
            else:
                actual_id = servo_id
                value = 0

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
            # 同步 current_angle (向后兼容)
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
        """解析 Arduino 响应

        支持:
        - V2:  OK,ID,angle  → 返回 angle
        - V1:  OK,angle     → 返回 angle
        - ERR: ERR,code     → 返回当前角度
        - ALL: ALL,0:a,1:b,2:c,3:d → 更新所有角度，返回 None
        """
        if resp.startswith("ALL,"):
            # 批量状态响应: ALL,0:angle,1:angle,...
            self._parse_all_response(resp)
            return None
        if resp.startswith("OK,"):
            parts = resp.split(",")
            if len(parts) == 3:
                # V2 格式: OK,ID,angle
                angle = int(parts[2])
            elif len(parts) == 2:
                # V1 格式: OK,angle
                angle = int(parts[1])
            else:
                print(f"⚠️ 非预期响应: '{resp}'")
                return self.current_angles.get(servo_id, self.current_angle)
            return angle
        elif resp.startswith("ERR,"):
            print(f"❌ 错误码: {resp}")
            return self.current_angles.get(servo_id, self.current_angle)
        else:
            print(f"⚠️ 非预期响应: '{resp}'")
            return self.current_angles.get(servo_id, self.current_angle)

    def _parse_all_response(self, resp: str):
        """解析 ALL,0:angle,1:angle,... 批量状态"""
        data = resp[4:]  # 去掉 'ALL,'
        for pair in data.split(","):
            if ':' in pair:
                idx, angle = pair.split(":")
                idx = int(idx)
                self.current_angles[idx] = int(angle)
                if idx == 0:
                    self.current_angle = int(angle)

    def _send_batch_command(self, cmd: str) -> Optional[dict]:
        """发送批量命令 (D/Q)，返回所有舵机角度字典或 None"""
        if self.test_mode:
            action = cmd.split(',')[0]
            if action == 'D':
                value = int(cmd.split(',')[1]) if ',' in cmd else 0
                for i in range(4):
                    self.current_angles[i] = value
                if self.current_angles[0] == 0:
                    self.current_angle = 0
                else:
                    self.current_angle = self.current_angles[0]
                return dict(self.current_angles)
            elif action == 'Q':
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

    # ─── 指令解析 ───

    def _extract_servo_id(self, text: str) -> Optional[int]:
        """从文本中提取舵机编号

        识别模式 (优先级从高到低):
        - "舵机一号/舵机二号/..." → ID 0/1/2/3
        - "舵机一/舵机二/..." → ID 0/1/2/3
        - "舵机1/舵机2/..." → ID 0/1/2/3 (自动 -1)
        - "一号/二号/..." → ID 0/1/2/3
        - 未识别 → None (使用默认舵机 #0)
        """
        cn_num_map = {'一': 0, '二': 1, '两': 1, '三': 2, '四': 3}

        # 模式 1: "舵机X号" (X 为中文数字) — 最高优先级
        m = re.search(r'舵机(一|二|两|三|四)号', text)
        if m:
            return cn_num_map[m.group(1)]

        # 模式 2: "舵机X" (X 为中文数字，无"号")
        m = re.search(r'舵机(一|二|两|三|四)(?!号)', text)
        if m:
            return cn_num_map[m.group(1)]

        # 模式 3: "舵机1/2/3/4"
        m = re.search(r'舵机([1-4])', text)
        if m:
            return int(m.group(1)) - 1

        # 模式 4: "X号" (无前缀)
        m = re.search(r'(一|二|两|三|四)号', text)
        if m:
            return cn_num_map[m.group(1)]

        return None

    def _is_servo_mentioned(self, text: str) -> bool:
        """文本中是否明确提及了舵机"""
        return bool(re.search(r'舵机|一[号度]|二[号度]|三[号度]|四[号度]', text))

    def _extract_angle(self, text: str, servo_id: Optional[int]) -> int:
        """从文本中提取角度数字

        当指定了舵机编号时，排除舵机编号数字（如"舵机2"中的2），
        取剩余数字中的第一个作为角度。
        """
        if servo_id is not None and servo_id > 0:
            # 移除舵机编号相关数字，避免误取
            cleaned = re.sub(r'舵机[1-4]', '', text)
            numbers = re.findall(r'\d+', cleaned)
        else:
            numbers = re.findall(r'\d+', text)
        return int(numbers[0]) if numbers else 0

    def _servo_id_to_cn(self, servo_id: int) -> str:
        """舵机 ID 转中文名称: 0→一, 1→二, ..."""
        names = ['一', '二', '三', '四']
        if 0 <= servo_id < len(names):
            return names[servo_id]
        return str(servo_id)

    def _parse_command(self, text: str) -> Optional[tuple]:
        """解析语音/文本指令，返回 (串口命令, 中文描述, 舵机ID)

        舵机ID: -1 表示批量操作, 0 表示默认舵机, 1-3 表示指定舵机
        """
        text = re.sub(r'[，。？！、；：''"" ]+', ' ', text.lower().strip())
        text = re.sub(r'\s+', ' ', text)
        print(f"   [解析] '{text}'")

        # ── 批量指令 ──
        if any(kw in text for kw in ['全部归零', '所有归零', '全部回零', '所有回零']):
            return ('D,0', '所有舵机归零', -1)
        if any(kw in text for kw in ['全部归位', '所有归位', '全部复位', '所有复位']):
            return ('D,90', '所有舵机归位', -1)
        if any(kw in text for kw in ['汇报状态', '舵机状态', '所有状态', '全部状态', '状态']):
            return ('Q', '查询所有舵机状态', -1)

        # ── 提取舵机编号 ──
        servo_id = self._extract_servo_id(text)
        if servo_id is None:
            servo_id = 0

        # ── 特殊指令 ──
        if any(kw in text for kw in ['归零', '回零', '复位', '重置']):
            if servo_id == 0:
                return ('H,0', '归零', 0)
            else:
                return (f'H,{servo_id},0', f'{self._servo_id_to_cn(servo_id)}号舵机归零', servo_id)

        if any(kw in text for kw in ['中间', '中间位置']):
            if servo_id == 0:
                return ('A,90', '转到 90 度', 0)
            else:
                return (f'A,{servo_id},90', f'{self._servo_id_to_cn(servo_id)}号舵机转到 90 度', servo_id)

        # ── 方向 + 角度指令 ──
        angle = self._extract_angle(text, servo_id)
        servo_mentioned = self._is_servo_mentioned(text)

        if servo_mentioned or servo_id > 0:
            # 指定舵机 → V2 格式
            if servo_id == 0:
                servo_name = '一号舵机'
            else:
                servo_name = f'{self._servo_id_to_cn(servo_id)}号舵机'
            if any(kw in text for kw in ['顺时针', '向右', '右转', '往右']):
                return (f'R,{servo_id},{angle}', f'{servo_name}顺时针转动 {angle} 度', servo_id)
            if any(kw in text for kw in ['逆时针', '向左', '左转', '往左']):
                return (f'L,{servo_id},{angle}', f'{servo_name}逆时针转动 {angle} 度', servo_id)
            if any(kw in text for kw in ['转到', '调到', '设置', '定位']):
                return (f'A,{servo_id},{angle}', f'{servo_name}转到 {angle} 度', servo_id)
        else:
            # 未指定舵机 → V1 格式 (向后兼容)
            if any(kw in text for kw in ['顺时针', '向右', '右转', '往右']):
                return (f'R,{angle}', f'顺时针转动 {angle} 度', 0)
            if any(kw in text for kw in ['逆时针', '向左', '左转', '往左']):
                return (f'L,{angle}', f'逆时针转动 {angle} 度', 0)
            if any(kw in text for kw in ['转到', '调到', '设置', '定位']):
                return (f'A,{angle}', f'转到 {angle} 度', 0)
            # 纯数字短文本
            numbers = re.findall(r'\d+', text)
            if numbers and len(text.replace(' ', '')) <= 5:
                return (f'A,{angle}', f'转到 {angle} 度', 0)

        return None

    def _process_input(self, text: str):
        """统一的指令处理入口（语音和文本共用）"""
        print(f"📝 识别结果: {text}")
        cmd = self._parse_command(text)
        if cmd:
            cmd_str, msg, servo_id = cmd
            print(f"🔧 执行: {cmd_str} (舵机={servo_id})")

            if servo_id == -1:
                # 批量指令
                angles = self._send_batch_command(cmd_str)
                if angles:
                    # 构建批量播报文案
                    parts = [f'{self._servo_id_to_cn(i)}号:{angles[i]}度' for i in range(4) if i in angles]
                    if 'D' in cmd_str.split(',')[0]:
                        self._speak(msg)
                    else:
                        self._speak(f"{msg}：{'，'.join(parts)}")
                else:
                    self._speak("执行失败")
            else:
                # 单舵机指令
                new_angle = self._send_command(cmd_str, servo_id)
                if new_angle is not None:
                    self.current_angles[servo_id] = new_angle
                    if servo_id == 0:
                        self.current_angle = new_angle
                    self._speak(f"{msg}，当前角度 {new_angle} 度")
                else:
                    self._speak("执行失败")
        else:
            self._speak(f"听到：{text}，但无法理解")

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
        print("\n🎙️ 按下 Arduino 按钮开始录音，Ctrl+C 退出\n")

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
        print("\n⌨️ 输入指令，Ctrl+C 退出\n")

        while self.running:
            try:
                text = input("🎤 指令: ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if text:
                self._process_input(text)
        self.cleanup()

    def run_continuous(self):
        """连续监听模式"""
        self._init_connection("连续监听模式")
        print("\n🎙️ 直接说话即可控制，Ctrl+C 退出\n")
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

    def cleanup(self):
        if self.serial_conn and self.serial_conn.is_open:
            self.serial_conn.close()
        print("\n👋 已退出")


def main():
    parser = argparse.ArgumentParser(description="语音控制舵机")
    parser.add_argument('--text', action='store_true', help='文本输入模式')
    parser.add_argument('--test', action='store_true', help='测试模式')
    parser.add_argument('--continuous', action='store_true', help='连续监听模式')
    args = parser.parse_args()

    controller = ServoVoiceController(test_mode=args.test)
    try:
        if args.text:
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
