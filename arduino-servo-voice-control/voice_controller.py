#!/usr/bin/env python3
"""
语音控制舵机 - macOS 控制端 (离线版)
功能: 按钮触发语音识别 -> 解析指令 -> 串口发送 -> 语音反馈

依赖安装:
    uv add pyserial pyttsx3 pyaudio vosk
    brew install --cask audio-mixer  (用于测试麦克风)

使用:
    uv run voice_controller.py

硬件接线:
    - 舵机信号线 -> Arduino D9
    - 按钮 -> Arduino D2 (一端接D2, 一端接GND)
    - Arduino 通过 USB 连接 Mac

Arduino 固件位置:
    servo_controller/servo_controller.ino
"""

import serial
import serial.tools.list_ports
import pyttsx3
import re
import time
import sys
import threading
import os
import json
from pathlib import Path

# Vosk - 离线语音识别
VOSK_AVAILABLE = False
try:
    from vosk import Model, KaldiRecognizer  # type: ignore
    import urllib.request  # type: ignore
    import zipfile  # type: ignore
    VOSK_AVAILABLE = True
except ImportError:
    pass

# macOS 的音频模块
PYAUDIO_AVAILABLE = False
try:
    import pyaudio  # type: ignore
    PYAUDIO_AVAILABLE = True
except ImportError:
    pass


class ServoVoiceController:
    """语音控制舵机主类"""
    
    BAUDRATE = 115200
    TIMEOUT = 2
    SERVO_MIN = 0
    SERVO_MAX = 180
    
    VoskModelDir: Path
    VOSK_MODEL_URL = "https://github.com/keddel/vosk-cn-model/raw/master/vosk-model-small-cn-0.42.zip"
    
    def __init__(self):
        self.ser = None
        self.tts = pyttsx3.init()
        self.tts.setProperty('rate', 180)
        self.tts.setProperty('volume', 0.9)
        
        VoskModelDir = self.get_model_dir()
        self._set_chinese_voice()
        
        self.current_angle = 90
        self.is_listening = False
        
        # 初始化 Vosk
        self.vosk_model: Model | None = None  # type: ignore
        if VOSK_AVAILABLE:
            self.vosk_model = self._load_or_download_vosk_model(VoskModelDir)
    
    def _set_chinese_voice(self) -> None:
        """尝试设置中文语音"""
        try:
            voices = self.tts.getProperty('voices')
            for voice in voices:
                name = voice.name.lower()
                if any(k in name for k in ['tingting', 'sinji', 'meijia', 'chinese', 'zh']):
                    self.tts.setProperty('voice', voice.id)
                    print(f"[TTS] 使用中文语音: {voice.name}")
                    return
            print("[TTS] 未找到中文语音，使用默认语音")
        except Exception as e:
            print(f"[TTS] 设置语音失败: {e}")
    
    def speak(self, text: str) -> None:
        """语音播报"""
        print(f"[TTS] {text}")
        self.tts.say(text)
        self.tts.runAndWait()
        
    def find_arduino_port(self) -> str | None:
        """自动查找 Arduino 串口"""
        ports = list(serial.tools.list_ports.comports())
        
        for port in ports:
            if 'usbmodem' in port.device or 'usbserial' in port.device:
                print(f"找到 Arduino: {port.device} - {port.description}")
                return port.device
                
        print("\n未自动检测到 Arduino，可用串口:")
        for i, port in enumerate(ports):
            print(f"  {i}: {port.device} - {port.description}")
            
        if not ports:
            print("错误: 未找到任何串口设备")
            return None
            
        choice = input("请选择串口编号 (或输入完整路径): ").strip()
        if choice.isdigit() and int(choice) < len(ports):
            return ports[int(choice)].device
        return choice  # 用户输入了完整路径
    
    def get_model_dir(self) -> Path:
        """获取 Vosk 模型存储目录"""
        script_dir = Path(__file__).parent.resolve()
        return script_dir / "vosk_models"
        
    def _load_or_download_vosk_model(self, model_dir: Path) -> Model | None:  # type: ignore
        """加载或下载 Vosk 中文离线语音模型"""
        model_path = model_dir / "vosk-model-small-cn-0.42"
        
        if model_path.exists() and (model_path / "model.conf").exists():
            print(f"📦 Vosk 中文模型已存在: {model_path}")
        else:
            print("\n📥 首次使用需要下载 Vosk 中文离线语音模型 (~70MB)...")
            print("   这可能需要几分钟，请耐心等待...")
            self._download_vosk_model(model_dir)
        
        if model_path.exists() and (model_path / "model.conf").exists():
            try:
                model = Model(str(model_path))  # type: ignore
                print("✅ Vosk 模型加载成功")
                return model
            except Exception as e:
                print(f"❌ Vosk 模型加载失败: {e}")
                return None
        print("❌ Vosk 模型文件不完整")
        return None
        
    def _download_vosk_model(self, model_dir: Path) -> None:
        """下载 Vosk 中文模型"""
        model_dir.mkdir(parents=True, exist_ok=True)
        model_zip = model_dir / "vosk-model-small-cn-0.42.zip"
        
        try:
            print("   下载中 (来自 GitHub)...")
            urllib.request.urlretrieve(  # type: ignore
                self.VOSK_MODEL_URL,
                model_zip,
                reporthook=self._download_progress
            )
            print("\n📂 解压模型文件...")
            
            with zipfile.ZipFile(model_zip, 'r') as zip_ref:  # type: ignore
                zip_ref.extractall(model_dir)
            
            model_zip.unlink()
            print("✅ Vosk 模型下载完成!")
        except Exception as e:
            print(f"❌ 模型下载失败: {e}")
            print(f"   请手动下载后放入: {model_dir}")
            
    def _download_progress(self, block_num: int, block_size: int, total_size: int) -> None:
        """下载进度回调"""
        if total_size > 0:
            percent = min(int(block_num * block_size * 100 / total_size), 100)
            sys.stdout.write(f"\r   进度: {percent}%")
            sys.stdout.flush()
            
    def get_firmware_path(self) -> Path:
        """获取 Arduino 固件路径"""
        script_dir = Path(__file__).parent.resolve()
        return script_dir / "servo_controller" / "servo_controller.ino"
    
    def check_firmware_exists(self) -> bool:
        """检查 Arduino 固件是否存在"""
        firmware_path = self.get_firmware_path()
        if firmware_path.exists():
            print(f"✅ Arduino 固件已找到: {firmware_path}")
            return True
        print(f"⚠️ Arduino 固件未找到，期望路径: {firmware_path}")
        print("   请确保 servo_controller/servo_controller.ino 存在")
        return False
            
    def connect(self) -> bool:
        """连接 Arduino"""
        port = self.find_arduino_port()
        if not port:
            return False
            
        try:
            self.ser = serial.Serial(port, self.BAUDRATE, timeout=self.TIMEOUT)
            time.sleep(2)
            
            self.ser.reset_input_buffer()
            self.ser.reset_output_buffer()
            
            start_time = time.time()
            while time.time() - start_time < 5:
                if self.ser.in_waiting:
                    line = self.ser.readline().decode('utf-8', errors='ignore').strip()
                    if line:
                        print(f"[Arduino] {line}")
                    if line == "READY":
                        print("✅ Arduino 连接成功!")
                        self.speak("系统已就绪，请按下按钮开始语音控制")
                        return True
                        
            print("⚠️ 未收到 READY 信号，但串口已打开")
            return True
            
        except serial.SerialException as e:
            print(f"❌ 串口连接失败: {e}")
            if "Resource busy" in str(e):
                print("   提示: 串口可能被 Arduino IDE Serial Monitor 占用，请先关闭它")
            return False
            
    def send_command(self, action: str, angle: int) -> str | None:
        """发送指令到 Arduino"""
        if not self.ser or not self.ser.is_open:
            print("❌ 串口未连接")
            return None
            
        cmd = f"{action},0,{angle}\n"
        try:
            self.ser.write(cmd.encode())
        except serial.SerialException as e:
            print(f"❌ 发送指令失败: {e}")
            return None
        
        start_time = time.time()
        while time.time() - start_time < 3:
            if self.ser.in_waiting:
                try:
                    response = self.ser.readline().decode('utf-8', errors='ignore').strip()
                    if response:
                        print(f"[Arduino] {response}")
                        return response
                except serial.SerialException as e:
                    print(f"❌ 读取响应失败: {e}")
                    return None
            time.sleep(0.01)
            
        print("⚠️ 未收到响应")
        return None
        
    def parse_command(self, text: str) -> tuple[str, int] | tuple[None, None]:
        """解析语音指令"""
        text = text.lower().strip()
        print(f"[解析] 识别文本: '{text}'")
        
        numbers = re.findall(r'\d+', text)
        angle = int(numbers[0]) if numbers else 0
        
        if '归零' in text or '回零' in text or '回零度' in text:
            return 'H', 0
            
        if '中间' in text or '正中' in text:
            return 'A', 90
            
        if '顺时针' in text or '向右' in text or '右转' in text:
            return 'R', angle
            
        if '逆时针' in text or '向左' in text or '左转' in text:
            return 'L', angle
            
        if '转到' in text or '定位到' in text or '设置到' in text:
            return 'A', angle
            
        if numbers and len(text) < 10:
            return 'A', angle
            
        return None, None
        
    def listen_and_execute(self) -> bool:
        """监听语音并执行 (Vosk 离线版)"""
        if not VOSK_AVAILABLE or self.vosk_model is None:
            print("❌ Vosk 不可用，语音识别功能已禁用")
            return False
        if not PYAUDIO_AVAILABLE:
            print("❌ PyAudio 不可用，请安装 PyAudio")
            return False
            
        print("\n🎤 请说出指令...")
        self.speak("请说出指令")
        
        audio_interface = pyaudio.PyAudio()  # type: ignore
        audio_format = pyaudio.paInt16  # 16位音频
        channels = 1
        rate = 16000
        chunk = 8000
        stream = audio_interface.open(
            format=audio_format,
            channels=channels,
            rate=rate,
            input=True,
            frames_per_buffer=chunk
        )
        
        # recognizer is always created here — Vosk model was verified in the guard above
        # (this is OUTSIDE the try block to satisfy type narrowers)
        assert self.vosk_model is not None
        recognizer_model = self.vosk_model
        recognizer: KaldiRecognizer = KaldiRecognizer(recognizer_model, rate)  # type: ignore
        recognizer.SetWords(True)

        try:

            frame_count = 0
            max_frames = 300
            empty_frames = 0
            max_empty = 500
            
            print("正在聆听 (说出 '停止' 结束)...")
            frames_text = []
            
            while True:
                audio = stream.read(chunk, exception_on_overflow=False)
                frame_count += 1
                
                if frame_count > max_frames:
                    print("\n⏱️ 超时，超过最大帧数，自动停止")
                    break
                
                if len(audio) == 0:
                    empty_frames += 1
                    if empty_frames > max_empty:
                        print("\n🔇 未检测到有效语音输入")
                        break
                    continue
                
                if recognizer.AcceptWaveform(audio):
                    result = json.loads(recognizer.Result())
                    text = result.get('text', '').strip()
                    if text:
                        frames_text.append(text)
                        print(f"   识别中: '{text}'")
                    if '停止' in result.get('text', ''):
                        print("🛑 检测到停止指令")
                        break
                else:
                    interim = recognizer.InterimResult()
                    if interim.get('text', '').strip():
                        pass  # 暂不打印中间结果
                    
            full_text = ' '.join([t.strip() for t in frames_text if t.strip()])
            
            if full_text:
                print(f"✅ 最终识别结果: '{full_text}'")
                action, angle = self.parse_command(full_text)
                
                if action is None:
                    print("❌ 未能理解指令")
                    self.speak("未能理解指令，请重试")
                    return False
                    
                print(f"解析结果: 动作={action}, 角度={angle}")
                response = self.send_command(action, angle)
                
                if response and response.startswith("OK"):
                    parts = response.split(',')
                    new_angle_val = int(parts[1]) if len(parts) > 1 else angle
                    self.current_angle = new_angle_val
                    
                    direction_text = {
                        'R': '顺时针', 'L': '逆时针',
                        'A': '转到', 'H': '归零'
                    }
                    
                    if action == 'H':
                        feedback = f"已归零，当前角度 {new_angle_val} 度"
                    elif action == 'A':
                        feedback = f"已转到 {new_angle_val} 度"
                    else:
                        feedback = f"已{direction_text.get(action, '')}转动，当前角度 {new_angle_val} 度"
                        
                    self.speak(feedback)
                    return True
                else:
                    self.speak("指令执行失败，请重试")
                    return False
            else:
                print("⚠️ 未识别到有效语音")
                self.speak("未识别到有效语音，请重试")
                return False
                
        except KeyboardInterrupt:
            print("\n🛑 识别被用户中断")
            self.speak("识别已中断")
            return False
        except Exception as e:
            print(f"❌ 语音识别错误: {e}")
            self.speak("语音识别出现错误")
            return False
        finally:
            stream.stop_stream()
            stream.close()
            audio_interface.terminate()
            
    def read_serial(self) -> None:
        """后台读取串口数据 (按钮事件)"""
        while self.ser and self.ser.is_open:
            try:
                if self.ser.in_waiting:
                    line = self.ser.readline().decode('utf-8', errors='ignore').strip()
                    if line:
                        print(f"[Arduino] {line}")
                    if line == "BTN_PRESSED" and not self.is_listening:
                        self.is_listening = True
                        self.listen_and_execute()
                        self.is_listening = False
            except Exception as e:
                print(f"串口读取错误: {e}")
                break
            time.sleep(0.05)
            
    def run(self) -> None:
        """主循环"""
        print("=" * 50)
        print("🎙️ 语音控制舵机系统 (离线版)")
        print("=" * 50)
        
        self.check_firmware_exists()
        print()
        
        if not self.connect():
            sys.exit(1)
            
        print("\n等待按钮按下...")
        print("提示: 按下 Arduino 上的按钮开始语音控制\n")
        
        serial_thread = threading.Thread(target=self.read_serial, daemon=True)
        serial_thread.start()
        
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            print("\n👋 正在关闭...")
            if self.ser:
                self.ser.close()
            self.speak("系统已关闭")


def test_mode() -> None:
    """测试模式: 命令行输入测试，无需硬件"""
    print("=" * 50)
    print("🧪 测试模式 - 命令行输入")
    print("=" * 50)
    print("输入语音指令文本，测试解析逻辑")
    print("输入 'quit' 退出\n")
    
    controller = ServoVoiceController()
    controller.current_angle = 90
    
    while True:
        text = input("语音文本: ").strip()
        if text.lower() == 'quit':
            break
            
        action, angle = controller.parse_command(text)
        if action:
            print(f"  -> 动作: {action}, 角度: {angle}")
            if action == 'R':
                new_angle = min(180, controller.current_angle + angle)
            elif action == 'L':
                new_angle = max(0, controller.current_angle - angle)
            elif action == 'A':
                new_angle = max(0, min(180, angle))
            elif action == 'H':
                new_angle = 0
            else:
                new_angle = controller.current_angle
            controller.current_angle = new_angle
            print(f"  -> 新角度: {new_angle}°")
        else:
            print("  -> 无法解析")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description='语音控制舵机')
    parser.add_argument('--test', action='store_true', help='测试模式 (无需硬件)')
    args = parser.parse_args()
    if args.test:
        test_mode()
    else:
        controller = ServoVoiceController()
        controller.run()
