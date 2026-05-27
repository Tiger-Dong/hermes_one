# 语音控制 Arduino 舵机

通过语音指令控制连接在 macOS 上的 Arduino 舵机，支持按钮触发和语音反馈。

## 硬件清单

| 组件 | 规格 | 数量 |
|------|------|------|
| Arduino | Uno | 1 |
| 舵机 | SG90 | 1 |
| 按钮 | 轻触开关 | 1 |
| 杜邦线 | — | 若干 |
| USB 数据线 | A-B | 1 |

## 接线图

```
Arduino Uno
    │
    ├── D9  ──────── 舵机信号线 (黄/橙)
    ├── 5V  ──────── 舵机电源线 (红)
    ├── GND ──────── 舵机地线 (棕/黑)
    │
    ├── D2  ──────── 按钮一端
    ├── GND ──────── 按钮另一端
    │
    └── USB ──────── Mac 电脑
```

## 软件依赖

```bash
# Python 依赖
pip install pyserial SpeechRecognition pyttsx3 pyaudio

# macOS 上 pyaudio 需要 portaudio
brew install portaudio
```

## 使用步骤

### 1. 烧录 Arduino 固件

1. 打开 Arduino IDE
2. 打开 `servo_controller.ino`
3. 选择工具 -> 板子 -> Arduino Uno
4. 选择正确的串口
5. 点击上传

### 2. 运行 Python 控制端

```bash
# 进入项目目录
cd arduino-servo-voice-control

# 运行主程序
python voice_controller.py

# 测试模式 (无需硬件，测试语音解析)
python voice_controller.py --test
```

### 3. 操作流程

1. 确保 Arduino 通过 USB 连接 Mac
2. 运行 `voice_controller.py`
3. 听到 "系统已就绪" 后，**按下按钮**
4. LED 亮起，听到 "请说出指令"
5. 说出指令，例如："顺时针转 30 度"
6. 舵机转动，听到语音反馈确认

## 支持的语音指令

| 指令示例 | 动作 |
|---------|------|
| "顺时针转 30 度" | 当前角度 +30° |
| "逆时针转 45 度" | 当前角度 -45° |
| "向右转 20 度" | 同顺时针 |
| "向左转 15 度" | 同逆时针 |
| "转到 90 度" | 绝对定位到 90° |
| "归零" | 回到 0° |
| "转到中间" | 转到 90° |

## 文件说明

| 文件 | 说明 |
|------|------|
| `servo_controller.ino` | Arduino 固件 |
| `voice_controller.py` | macOS 控制端 |
| `README.md` | 本文档 |

## 故障排查

| 问题 | 解决方案 |
|------|---------|
| 串口未找到 | 检查 USB 线，确认 Arduino 驱动已安装 |
| 语音识别失败 | 确保麦克风正常工作，环境安静 |
| 舵机不转 | 检查接线，确认 SG90 可由 Arduino 5V 驱动 |
| 按钮无响应 | 检查按钮接线，确认使用内部上拉 |
| 语音反馈无声 | 检查 Mac 音量，确认 pyttsx3 安装正确 |
