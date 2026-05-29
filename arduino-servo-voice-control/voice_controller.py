#!/usr/bin/env python3
"""
语音控制舵机 - macOS 控制端
功能: 按钮触发语音识别 -> 解析指令 -> 串口发送 -> 语音反馈

依赖安装:
    uv add pyserial SpeechRecognition pyttsx3 pyaudio
    brew install portaudio  (用于 pyaudio)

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
import speech_recognition as sr
import pyttsx3
import re
import time
import sys
import threading
from pathlib import Path


class ServoVoiceController:
    """语音控制舵机主类"""
    
    # 串口配置
    BAUDRATE = 115200
    TIMEOUT = 2
    
    # 舵机参数
    SERVO_MIN = 0
    SERVO_MAX = 180
    
    def __init__(self):
        self.ser = None
        self.recognizer = sr.Recognizer()
        self.microphone = sr.Microphone()
        self.tts = pyttsx3.init()
        self.tts.setProperty('rate', 180)  # 语速
        self.tts.setProperty('volume', 0.9)  # 音量
        
        # 尝试设置中文语音
        self._set_chinese_voice()
        
        # 当前角度 (从 Arduino 同步)
        self.current_angle = 90
        self.is_listening = False
        
    def _set_chinese_voice(self):
        """尝试设置中文语音"""
        try:
            voices = self.tts.getProperty('voices')
            # 查找中文语音 (Tingting, Sinji, Meijia 等)
            for voice in voices:
                name = voice.name.lower()
                if any(k in name for k in ['tingting', 'sinji', 'meijia', 'chinese', 'zh']):
                    self.tts.setProperty('voice', voice.id)
                    print(f"[TTS] 使用中文语音: {voice.name}")
                    return
            print("[TTS] 未找到中文语音，使用默认语音")
        except Exception as e:
            print(f"[TTS] 设置语音失败: {e}")
        
    def speak(self, text):
        """语音播报"""
        print(f"[TTS] {text}")
        self.tts.say(text)
        self.tts.runAndWait()
        
    def find_arduino_port(self):
        """自动查找 Arduino 串口"""
        ports = list(serial.tools.list_ports.comports())
        
        for port in ports:
            # macOS 上 Arduino 通常显示为 /dev/tty.usbmodem* 或 /dev/tty.usbserial*
            # 也检查 /dev/cu.usbmodem* (macOS 常用)
            if 'usbmodem' in port.device or 'usbserial' in port.device:
                print(f"找到 Arduino: {port.device} - {port.description}")
                return port.device
                
        # 如果没有找到，列出所有串口让用户选择
        print("\n未自动检测到 Arduino，可用串口:")
        for i, port in enumerate(ports):
            print(f"  {i}: {port.device} - {port.description}")
            
        if not ports:
            print("错误: 未找到任何串口设备")
            return None
            
        choice = input("请选择串口编号 (或输入完整路径): ").strip()
        
        if choice.isdigit() and int(choice) < len(ports):
            return ports[int(choice)].device
        else:
            return choice  # 用户输入了完整路径
    
    def get_firmware_path(self):
        """获取 Arduino 固件路径"""
        script_dir = Path(__file__).parent.resolve()
        firmware_path = script_dir / "servo_controller" / "servo_controller.ino"
        return firmware_path
    
    def check_firmware_exists(self):
        """检查 Arduino 固件是否存在"""
        firmware_path = self.get_firmware_path()
        if firmware_path.exists():
            print(f"✅ Arduino 固件已找到: {firmware_path}")
            return True
        else:
            print(f"⚠️ Arduino 固件未找到，期望路径: {firmware_path}")
            print("   请确保 servo_controller/servo_controller.ino 存在")
            return False
            
    def connect(self):
        """连接 Arduino"""
        port = self.find_arduino_port()
        if not port:
            return False
            
        try:
            self.ser = serial.Serial(port, self.BAUDRATE, timeout=self.TIMEOUT)
            time.sleep(2)  # 等待 Arduino 复位
            
            # 清空缓冲区
            self.ser.reset_input_buffer()
            self.ser.reset_output_buffer()
            
            # 等待 READY 信号
            start_time = time.time()
            while time.time() - start_time < 5:
                if self.ser.in_waiting:
                    line = self.ser.readline().decode('utf-8', errors='ignore').strip()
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
            
    def send_command(self, action, angle):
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
        
        # 读取响应
        start_time = time.time()
        while time.time() - start_time < 3:
            if self.ser.in_waiting:
                try:
                    response = self.ser.readline().decode('utf-8', errors='ignore').strip()
                    if response:  # 只返回非空响应
                        print(f"[Arduino] {response}")
                        return response
                except serial.SerialException as e:
                    print(f"❌ 读取响应失败: {e}")
                    return None
            time.sleep(0.01)
            
        print("⚠️ 未收到响应")
        return None
        
    def parse_command(self, text):
        """解析语音指令
        
        支持的指令:
        - "顺时针转 30 度" -> ('R', 30)
        - "逆时针转 45 度" -> ('L', 45)
        - "向右转 20 度"   -> ('R', 20)
        - "向左转 15 度"   -> ('L', 15)
        - "转到 90 度"     -> ('A', 90)
        - "归零" / "回零"  -> ('H', 0)
        - "转到中间"       -> ('A', 90)
        """
        text = text.lower().strip()
        print(f"[解析] 识别文本: '{text}'")
        
        # 提取数字
        numbers = re.findall(r'\d+', text)
        angle = int(numbers[0]) if numbers else 0
        
        # 判断方向/动作 (按优先级排序)
        
        # 1. 归零指令
        if '归零' in text or '回零' in text or '回零度' in text:
            return 'H', 0
            
        # 2. 中间位置
        if '中间' in text or '正中' in text:
            return 'A', 90
            
        # 3. 相对转动指令 (顺时针/逆时针)
        if '顺时针' in text or '向右' in text or '右转' in text:
            return 'R', angle
            
        if '逆时针' in text or '向左' in text or '左转' in text:
            return 'L', angle
            
        # 4. 绝对定位指令 (转到/定位到)
        if '转到' in text or '定位到' in text or '设置到' in text:
            return 'A', angle
            
        # 5. 模糊匹配: 如果只有数字，默认是绝对角度
        if numbers and len(text) < 10:
            return 'A', angle
            
        return None, None
        
    def listen_and_execute(self):
        """监听语音并执行"""
        print("\n🎤 请说出指令...")
        self.speak("请说出指令")
        
        with self.microphone as source:
            # 降噪
            self.recognizer.adjust_for_ambient_noise(source, duration=0.5)
            
            try:
                print("正在聆听...")
                audio = self.recognizer.listen(source, timeout=5, phrase_time_limit=5)
                
                # 使用 Google 语音识别 (需要联网)
                print("正在识别...")
                text = self.recognizer.recognize_google(audio, language='zh-CN')
                print(f"识别结果: '{text}'")
                
                # 解析指令
                action, angle = self.parse_command(text)
                
                if action is None:
                    print("❌ 未能理解指令")
                    self.speak("未能理解指令，请重试")
                    return False
                    
                print(f"解析结果: 动作={action}, 角度={angle}")
                
                # 发送指令
                response = self.send_command(action, angle)
                
                if response and response.startswith("OK"):
                    parts = response.split(',')
                    new_angle = int(parts[1]) if len(parts) > 1 else angle
                    self.current_angle = new_angle
                    
                    # 语音反馈
                    direction_text = {
                        'R': '顺时针',
                        'L': '逆时针',
                        'A': '转到',
                        'H': '归零'
                    }.get(action, '')
                    
                    if action == 'H':
                        feedback = f"已归零，当前角度 {new_angle} 度"
                    elif action == 'A':
                        feedback = f"已转到 {new_angle} 度"
                    else:
                        feedback = f"已{direction_text}转动，当前角度 {new_angle} 度"
                        
                    self.speak(feedback)
                    return True
                else:
                    self.speak("指令执行失败，请重试")
                    return False
                    
            except sr.WaitTimeoutError:
                print("⏱️ 等待超时，未检测到语音")
                self.speak("未检测到语音，请重试")
                return False
                
            except sr.UnknownValueError:
                print("❌ 无法识别语音")
                self.speak("无法识别语音，请重试")
                return False
                
            except sr.RequestError as e:
                print(f"❌ 语音识别服务错误: {e}")
                self.speak("语音识别服务暂时不可用")
                return False
                
    def read_serial(self):
        """后台读取串口数据 (按钮事件)"""
        while self.ser and self.ser.is_open:
            try:
                if self.ser.in_waiting:
                    line = self.ser.readline().decode('utf-8', errors='ignore').strip()
                    if line:  # 只打印非空行
                        print(f"[Arduino] {line}")
                    
                    if line == "BTN_PRESSED" and not self.is_listening:
                        self.is_listening = True
                        self.listen_and_execute()
                        self.is_listening = False
                        
            except Exception as e:
                print(f"串口读取错误: {e}")
                break
            time.sleep(0.05)
            
    def run(self):
        """主循环"""
        print("=" * 50)
        print("🎙️ 语音控制舵机系统")
        print("=" * 50)
        
        # 检查固件路径
        self.check_firmware_exists()
        print()
        
        if not self.connect():
            sys.exit(1)
            
        print("\n等待按钮按下...")
        print("提示: 按下 Arduino 上的按钮开始语音控制\n")
        
        # 启动串口监听线程
        serial_thread = threading.Thread(target=self.read_serial, daemon=True)
        serial_thread.start()
        
        # 主线程保持运行
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            print("\n👋 正在关闭...")
            if self.ser:
                self.ser.close()
            self.speak("系统已关闭")


def test_mode():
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
            
            # 模拟角度计算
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
