# 语音控制舵机系统

基于 Arduino + macOS 的语音控制舵机系统，使用 **OpenAI Whisper** 离线语音识别。

## 功能特性

- 🎙️ 离线语音识别（Whisper base 模型）
- 🤖 舵机角度控制（0-180°）
- 🔊 语音反馈确认（TTS）
- 🔘 按钮触发语音识别
- 📐 相对/绝对角度控制

## 硬件清单

- Arduino Uno
- SG90 舵机
- 按钮开关
- 杜邦线若干

## 硬件接线

### Arduino 端

| Arduino 引脚 | 连接设备 |
|-------------|---------|
| D9 (PWM) | 舵机信号线 (黄/橙) |
| 5V | 舵机电源线 (红) |
| GND | 舵机地线 (棕/黑) |
| D2 | 按钮 (一端接D2, 一端接GND) |
| D13 | LED 状态灯 (可选) |

### 连接方式

```
Arduino Uno         SG90 舵机
┌─────────────┐     ┌─────────────┐
│  GND        ├────┤  GND (棕/黑) │
│  5V         ├────┤  VCC (红)    │
│  D9 (PWM)   ├────┤  Signal (黄) │
│  D2         ├────┤  按钮        │
└─────────────┘     └─────────────┘
```

## 软件安装

### 1. 安装 Python 依赖

```bash
cd arduino-servo-voice-control
uv sync
```

### 2. 预下载 Whisper 模型（推荐）

```bash
uv run install_whisper_model.py
```

> 默认下载 **base** 模型 (~150MB)，中文识别效果好且速度快。
> 首次下载后模型会自动缓存到 `~/.cache/whisper/`，后续启动直接使用。
> 
> 不预下载也可以，首次运行 `voice_controller.py` 时会自动下载。

### 3. 上传 Arduino 固件

```bash
# 打开 Arduino IDE
# 打开文件: servo_controller/servo_controller.ino
# 选择对应 Arduino 板型和串口
# 上传到 Arduino Uno
```

## 使用方法

### 1. 运行语音控制程序

```bash
uv run voice_controller.py              # 按钮触发模式（默认）
uv run voice_controller.py --text       # 文本测试模式：手动输入指令
uv run voice_controller.py --test       # 模拟模式：无需 Arduino 硬件
uv run voice_controller.py --continuous # 连续监听模式：无需按钮直接说话
```

### 2. 语音指令

| 指令格式 | 示例 | 功能 |
|---------|------|------|
| 转到 {角度} | 转到90 | 转到指定角度 |
| 顺时针 {角度} | 顺时针45 | 顺时针转动指定角度 |
| 逆时针 {角度} | 逆时针45 | 逆时针转动指定角度 |
| 向右 {角度} | 向右30 | 同顺时针 |
| 向左 {角度} | 向左30 | 同逆时针 |
| 归零 | 归零/回零 | 归零位 |
| 中间 | 转到中间 | 转到中间位置(90°) |

### 3. 操作流程（按钮模式）

1. 确保 Arduino 已连接并通过 USB 供电
2. 运行 `uv run voice_controller.py`
3. 程序自动检测 Arduino 串口
4. **按下 Arduino 上的按钮**触发语音识别
5. 说出指令（说完后暂停约 1.5 秒自动结束录音）
6. 系统语音反馈执行结果
7. LED 灯熄灭，等待下次按钮按下

### 4. 连续监听模式

如果不想用按钮，可以直接使用连续监听模式：

```bash
uv run voice_controller.py --continuous
```

此模式下无需按钮，直接说话即可控制舵机。说完后暂停 1.5 秒自动结束录音。

## 故障排除

### 问题：程序无法识别 Arduino

**解决方案：** 确认 USB 连接正常，Arduino 固件已上传

### 问题：语音识别无反应

**解决方案：**
1. 确认 Whisper 模型已下载（运行 `uv run install_whisper_model.py`）
2. 确认麦克风正常工作
3. 如果是 Apple Silicon 芯片，Whisper 会自动使用 MPS 加速
4. 首次加载模型可能需要较长时间

### 问题：舵机不转动

**解决方案：**
1. 检查接线是否正确
2. 确认 Arduino 固件已上传
3. 检查串口通信是否正常

### 问题：模型加载慢

**解决方案：**
1. 首次加载会下载模型 (~150MB)，建议先运行 `uv run install_whisper_model.py`
2. macOS Apple Silicon 会自动使用 GPU 加速 (MPS)
3. 如需要更快的推理，可尝试将 `voice_controller.py` 中的模型改为 `small`

## Whisper 模型选择

| 模型 | 大小 | 适用场景 |
|------|------|---------|
| tiny | ~75MB | 最低配置，识别精度一般 |
| **base** (默认) | ~150MB | 中文识别效果好，推荐 |
| small | ~460MB | 更高精度，内存占用稍大 |
| medium | ~1.5GB | 高精度，需要较大内存 |

如需更换模型，修改 `voice_controller.py` 中的 `WHISPER_MODEL_NAME` 变量，然后重新下载模型。

## 项目结构

```
arduino-servo-voice-control/
├── servo_controller/
│   └── servo_controller.ino      # Arduino 固件
├── voice_controller.py            # macOS 控制端 (Whisper 语音识别)
├── install_whisper_model.py       # Whisper 模型预下载脚本
├── pyproject.toml                 # Python 依赖配置
├── README.md                      # 本文档
└── 需求文档.md                     # 需求文档
```

## 许可证

MIT

--- 
# debug

## 系统乱喊
* self.tts.setProperty('voice', v.id) 选择了 Albert, 不能说中文，一说就乱
## 识别出现繁体字
* install opencc