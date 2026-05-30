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
import math
import signal
import argparse
import tempfile
import wave
import re
from pathlib import Path
from typing import Optional, TYPE_CHECKING
import opencc

if TYPE_CHECKING:
    from whisper import WhisperModel

import numpy as np
import pyaudio
import serial
import serial.tools.list_ports
import pyttsx3
import whisper


class ServoVoiceController:
    """语音控制舵机控制器 - Whisper 离线语音识别"""

    # 串口配置
    BAUDRATE = 9600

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
    MAX_RECORDING = 15

    def __init__(self, test_mode: bool = False):
        self.test_mode = test_mode
        self.current_angle = 90
        self.running = True
        self.serial_conn: Optional[serial.Serial] = None
        self.whisper_model = None
        self.tts = pyttsx3.init()        
        self._setup_tts()
        self.t2s_converter = opencc.OpenCC('t2s') # tc2.json
        self._load_whisper_model()

        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)

    def _signal_handler(self, signum, frame):
        self.running = False

    def _setup_tts(self):
        self.tts.setProperty('rate', 180)  # 语速
        self.tts.setProperty('volume', 0.9)  # 音量
        voices = self.tts.getProperty('voices')
        for v in voices:
            name = v.name.lower()
            if any(kw in name for kw in ['tingting', 'sinji', 'meijia', 'xiao', 'zh', 'zh-cn', ]): # 'albert' can't speak chinese
                self.tts.setProperty('voice', v.id)
                print(f"✅ TTS 语音设置为: {v.name}")
                break

    # ─── Whisper 语音识别 ───

    def _load_whisper_model(self):
        try:
            print(f"🤖 正在加载 Whisper 模型 ({self.WHISPER_MODEL_NAME})...")
            self.whisper_model = whisper.load_model(self.WHISPER_MODEL_NAME)
            print(f"✅ Whisper 模型 ({self.WHISPER_MODEL_NAME}) 加载完成!")
        except Exception as e:
            print(f"\n❌ 模型下载失败: {e}")
            print("   首次运行 voice_controller.py 时会自动尝试下载")
            print("   也可手动下载后放入: ~/.cache/whisper/")
            sys.exit(1)

    def _record_audio(self) -> Optional[str]:
        pa = pyaudio.PyAudio()
        stream = pa.open(
            format=self.FORMAT,
            channels=self.CHANNELS,
            rate=self.RATE,
            input=True,
            frames_per_buffer=self.CHUNK,
        )

        frames = []
        silent_frames = 0
        start_time = time.time()

        print("🎤 正在录音... (说完后暂停即可自动结束)")

        try:
            while self.running:
                elapsed = time.time() - start_time
                if elapsed > self.MAX_RECORDING:
                    print(f"⏱ 录音超时 ({self.MAX_RECORDING}s)，自动结束")
                    break

                data = stream.read(self.CHUNK)
                frames.append(data)

                audio_np = np.frombuffer(data, dtype=np.int16)
                rms = np.sqrt(np.mean(audio_np.astype(np.float32) ** 2))

                if rms < self.SILENCE_THRESHOLD:
                    silent_frames += 1
                    silence_secs = silent_frames * (self.CHUNK / self.RATE)
                    if silence_secs >= self.SILENCE_DURATION:
                        print("🔇 检测到静音，停止录音")
                        break
                else:
                    silent_frames = 0

        finally:
            stream.stop_stream()
            stream.close()
            pa.terminate()

        if not frames:
            return None
        return self._whisper_transcribe(frames)

    def _whisper_transcribe(self, frames: list[bytes]) -> Optional[str]:
        if not self.whisper_model:
            print("❌ Whisper 模型未加载")
            return None
        wav_path = None
        try:
            fd, wav_path = tempfile.mkstemp(suffix='.wav')
            os.close(fd)

            with wave.open(wav_path, 'wb') as wf:
                wf.setnchannels(self.CHANNELS)
                wf.setsampwidth(2)
                wf.setframerate(self.RATE)
                wf.writeframes(b''.join(frames))

            result = self.whisper_model.transcribe(
                wav_path,
                language=self.WHISPER_LANGUAGE,
                verbose=False,
                fp16=False
            )
            text = result.get('text', '').strip().strip('.')
            # 对识别出的文本进行转换
            simplified_text = self.t2s_converter.convert(text)
            return simplified_text if simplified_text else None
        except Exception as e:
            print(f"❌ Whisper 识别失败: {e}")
            return None
        finally:
            if wav_path and os.path.exists(wav_path):
                os.unlink(wav_path)

    # ─── TTS 语音反馈 ───

    def _speak(self, text: str):
        print(f"🔊 {text}")
        try:
            self.tts.say(text)
            self.tts.runAndWait()
        except Exception as e:
            print(f"⚠️ TTS 失败: {e}")

    # ─── 串口通信 ───

    def _find_arduino_port(self) -> Optional[str]:
        ports = serial.tools.list_ports.comports()
        for port in ports:
            if any(kw in (port.device or '').lower() for kw in ['usbmodem', 'acm']):
                if 'boot' not in (port.device or '').lower():
                    return port.device
        return None

    def _connect_serial(self) -> bool:
        if self.test_mode:
            print("🧪 测试模式 - 跳过串口连接")
            return True
        port = self._find_arduino_port()
        if not port:
            print("❌ 未检测到 Arduino！请检查 USB 连接")
            self._speak("未检测到 Arduino，请检查 USB 连接")
            return False

        try:
            self.serial_conn = serial.Serial(port, self.BAUDRATE, timeout=2)
            # Arduino 重启后需要等待初始化完成
            print("⏳ 等待 Arduino 初始化...")
            time.sleep(2.5)
            self.serial_conn.reset_input_buffer()

            # 读取 READY 信号
            resp = self.serial_conn.readline().decode().strip()
            if resp == "READY":
                print(f"✅ Arduino 已连接 ({port}, {self.BAUDRATE}bps)")
                self._speak("系统启动完成，请按下按钮开始")
                return True
            else:
                print(f"⚠️ 连接成功但收到非预期响应: '{resp}'，继续尝试")
                return True
        except Exception as e:
            print(f"❌ 串口连接失败 ({port}): {e}")
            self._speak("连接失败，请重新检查")
            return False

    def _send_command(self, cmd: str) -> Optional[int]:
        if self.test_mode:
            if cmd.startswith("R,"):
                self.current_angle += int(cmd.split(",")[2])
            elif cmd.startswith("L,"):
                self.current_angle -= int(cmd.split(",")[2])
            elif cmd.startswith("A,"):
                self.current_angle = int(cmd.split(",")[2])
            elif cmd.startswith("H,"):
                self.current_angle = 0
            self.current_angle = max(0, min(180, self.current_angle))
            return self.current_angle

        if not self.serial_conn or not self.serial_conn.is_open:
            if not self._connect_serial():
                return None

        try:
            self.serial_conn.write((cmd + '\n').encode())
            resp = self.serial_conn.readline().decode().strip()

            if resp.startswith("OK,"):
                return int(resp.split(",")[1])
            elif resp.startswith("ERR,"):
                err_code = resp.split(",")[1] if "," in resp else "未知"
                print(f"❌ Arduino 错误码: ERR_{err_code}")
                self._speak(f"执行错误，代码 {err_code}")
                return self.current_angle
            else:
                print(f"⚠️ Arduino 非预期响应: '{resp}'")
                return self.current_angle
        except Exception as e:
            print(f"❌ 串口通信失败: {e}")
            try:
                if self.serial_conn and self.serial_conn.is_open:
                    self.serial_conn.close()
            except Exception:
                pass
            self.serial_conn = None
            return None

    # ─── 指令解析 ───

    def _parse_command(self, text: str) -> Optional[tuple]:
        """解析语音指令，返回 (action, angle) 元组

        action: 'cw' 顺时针, 'ccw' 逆时针, 'abs' 绝对角度, 'home' 归零
        """
        text = text.lower().strip()
        # 去除标点，统一空格
        text = re.sub(r'[，。？！、；：''"" ]+', ' ', text)
        text = re.sub(r'\s+', ' ', text)

        print(f"   [解析] 清洗后文本: '{text}'")

        # 归零 / 回零
        if any(kw in text for kw in ['归零', '回零', '回到零位', '复位', '重置']):
            return ('home', 0)

        # 转到中间
        if any(kw in text for kw in ['转到中间', '到中间', '中间位置', '中间']):
            return ('abs', 90)

        # 提取数字
        numbers = re.findall(r'\d+', text)
        angle = int(numbers[0]) if numbers else 0

        # 顺时针 / 向右
        if any(kw in text for kw in ['顺时针', '向右', '右转', '往右']):
            return ('cw', angle)

        # 逆时针 / 向左
        if any(kw in text for kw in ['逆时针', '向左', '左转', '往左']):
            return ('ccw', angle)

        # 绝对角度 - "转到 X 度" / "调到 X 度" / "X 度"
        if any(kw in text for kw in ['转到', '调到', '设置', '定位']):
            return ('abs', angle)

        # 如果只有数字，默认当作绝对角度
        if numbers and len(text.replace(' ', '')) <= 5:
            return ('abs', angle)

        return None

    def _execute_command(self, action: str, angle: int):
        if action == 'cw':
            cmd = f"R,0,{angle}"
            msg = f"顺时针转动 {angle} 度"
        elif action == 'ccw':
            cmd = f"L,0,{angle}"
            msg = f"逆时针转动 {angle} 度"
        elif action == 'abs':
            cmd = f"A,0,{angle}"
            msg = f"转到 {angle} 度"
        elif action == 'home':
            cmd = "H,0,0"
            msg = "归零"
        else:
            return

        new_angle = self._send_command(cmd)
        if new_angle is not None:
            self.current_angle = new_angle
            feedback = f"{msg}，当前角度 {new_angle} 度"
            self._speak(feedback)
        else:
            self._speak("执行失败，请重试")

    # ─── 按钮信号监听 ───

    def _wait_for_button(self) -> bool:
        """等待 Arduino 按钮按下信号，返回 True 表示按钮被按下"""
        if self.test_mode:
            # 测试模式：直接返回 True，不等待按钮
            return True

        if not self.serial_conn or not self.serial_conn.is_open:
            print("❌ 串口未连接，无法监听按钮")
            return False

        print("⏳ 等待按钮按下...")
        while self.running:
            try:
                if self.serial_conn.in_waiting > 0:
                    line = self.serial_conn.readline().decode().strip()
                    if line == "BTN_PRESSED":
                        print("🔘 检测到按钮按下!")
                        return True
                    elif line == "BTN_RELEASED":
                        # 按钮释放信号，忽略
                        pass
                    elif line.startswith("OK,"):
                        # 忽略状态响应
                        pass
                    elif line.startswith("ERR,"):
                        # 忽略错误响应
                        pass
                    elif line:
                        print(f"   [Arduino] {line}")
                time.sleep(0.01)  # 10ms 轮询，降低 CPU 占用
            except serial.SerialException as e:
                print(f"❌ 串口错误: {e}")
                self.serial_conn = None
                return False
            except Exception as e:
                print(f"⚠️ 读取串口异常: {e}")
                time.sleep(0.1)
        return False

    # ─── 语音识别 -> 控制 ───

    def listen_and_control(self):
        if not self.whisper_model:
            self._load_whisper_model()

        text = self._record_audio()
        if not text:
            self._speak("没听清，请再说一次")
            return

        print(f"📝 识别结果: {text}")
        cmd = self._parse_command(text)

        if cmd:
            action, angle = cmd
            print(f"🔧 执行指令: {action} {angle}")
            self._execute_command(action, angle)
        else:
            self._speak(f"听到你说：{text}，但无法理解指令")

    def text_control(self):
        while self.running:
            try:
                text = input("🎤 请输入指令: ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not text:
                continue

            print(f"📝 识别结果: {text}")
            cmd = self._parse_command(text)
            if cmd:
                action, angle = cmd
                print(f"🔧 执行指令: {action} {angle}")
                self._execute_command(action, angle)
            else:
                self._speak("无法理解指令，请重试")

    # ─── 连续监听模式（无需按钮）───

    def run_continuous(self):
        """连续监听模式 - 无需按钮，直接说话触发"""
        print("=" * 50)
        print("  语音控制舵机 - 连续监听模式")
        print("=" * 50)

        if not self.test_mode:
            if not self._connect_serial():
                print("❌ 无法连接 Arduino，退出")
                sys.exit(1)

        print("\n🎙️ 连续监听模式：直接说话即可控制舵机")
        print("   说完后暂停 1.5 秒自动结束录音")
        print("   Ctrl+C 退出\n")

        self._speak("连续监听模式已启动，请直接说出指令")

        while self.running:
            self.listen_and_control()
            time.sleep(0.5)  # 短暂间隔，避免过于频繁

        self.cleanup()

    # ─── 主循环 ───

    def run(self):
        print("=" * 50)
        print("  语音控制舵机 - Whisper 离线语音识别")
        print("=" * 50)

        if not self.test_mode:
            if not self._connect_serial():
                print("❌ 无法连接 Arduino，退出")
                sys.exit(1)

        print("\n🎙️ 按钮触发模式：按下 Arduino 按钮后开始录音")
        print("   Ctrl+C 退出\n")

        while self.running:
            # 等待按钮按下
            if not self._wait_for_button():
                if not self.running:
                    break
                # 串口断开，尝试重连
                if not self._connect_serial():
                    time.sleep(2)
                    continue

            # 按钮按下后开始录音和识别
            self.listen_and_control()

        self.cleanup()

    def run_text(self):
        print("=" * 50)
        print("  语音控制舵机 - 文本测试模式")
        print("=" * 50)

        if not self.test_mode:
            if not self._connect_serial():
                print("❌ 无法连接 Arduino，退出")
                sys.exit(1)

        self.text_control()
        self.cleanup()

    def cleanup(self):
        if self.serial_conn and self.serial_conn.is_open:
            self.serial_conn.close()
        print("\n👋 已退出")


def main():
    parser = argparse.ArgumentParser(description="语音控制舵机")
    parser.add_argument('--text', action='store_true', help='文本输入模式')
    parser.add_argument('--test', action='store_true', help='测试模式（无需 Arduino）')
    parser.add_argument('--continuous', action='store_true', help='连续监听模式（无需按钮）')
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
