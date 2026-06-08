# 语音控制步进电机系统 V5

基于 Arduino + macOS 的语音控制系统，使用 **OpenAI Whisper** 离线语音识别 + **拼音归一化** 模糊匹配，实现高鲁棒性的步进电机语音控制。

**V5 特性**: 纯步进双电机控制 + 拼音归一化同音字容错 + 可配置命名 + 批量指令 + 速度控制 + 连续旋转 + **脉冲步进（前进/后退 N步）** + **INIT 握手连接检测**。

## 功能特性

- 🎤 离线语音识别（Whisper large 模型）
- 📝 **拼音归一化**: 同音错字自动纠正（"不禁"→"步进", "国灵"→"归零"）
- 🔧 步进电机精确定位（0-360°）与连续旋转
- 🦶 **脉冲步进**: 前进/后退 N步（最大±5000步），支持速度组合
- 🔊 语音反馈确认（TTS，macOS 原生 `say`）
- 🔘 按钮触发语音识别
- 📐 相对/绝对角度控制
- 🎙️ 速度调节：慢/中/快
- 🎛️ **多设备支持**: 2 个步进独立控制，支持自定义命名
- 🔌 **连接检测**: 启动时 INIT 握手，自动标记未连接电机
- 📤 **批量指令**: 全部归零 / 汇报状态 / 所有停止
- 🤖 **双级解析**: RegEx（拼音模糊匹配）+ LLM fallback

## 硬件清单

- Arduino Uno
- 28BYJ-48 步进电机 × 2
- ULN2003 步进驱动板 × 2
- 按钮开关
- 杜邦线若干
- 面包板

## 硬件接线

### Arduino 端

| Arduino 引脚 | 连接设备 |
|-------------|---------|
| D2~D5 | 步进 #0 IN1~IN4 (ULN2003) |
| D6~D9 | 步进 #1 IN1~IN4 (ULN2003) |
| D10 | 已释放（可用作通用 GPIO）|
| D11 | 已释放（可用作通用 GPIO）|
| 5V | 步进电源线（建议外部电源）|
| GND | 步进地线 + 按钮 |
| D12 | 按钮（一端接D12，一端接GND）|
| D13 | LED 状态灯（板载）|

### 接线图

```
Arduino Uno
┌─────────────────┐
│  GND   ────├──┼── GND (步进 #0)
│            │  ├── GND (步进 #1)
│            │  ├── GND (按钮)
│  5V     ───├──┼── VCC (步进 #0) [建议外部5V电源]
│            │  ├── VCC (步进 #1)
│  D2~D5  ──├──┼── IN1~IN4 (步进 #0)
│  D6~D9  ──├──┼── IN1~IN4 (步进 #1)
│  D12    ───├──┼── 按钮
│  D13    ───├──┼── LED (板载)
└─────────────────┘
```

> ⚠️ **供电注意**: 双步进工作时，Arduino 5V 可能供电不足。建议使用外部 5V 2A 以上电源，共地连接。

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

> 首次下载后模型会自动缓存到 `~/.cache/whisper/`，后续启动直接使用。

### 3. 上传 Arduino 固件

```bash
# 打开 Arduino IDE
# 打开文件: servo_controller/servo_controller.ino
# 选择对应 Arduino 板型和串口
# 上传到 Arduino Uno
```

### 4. (可选) 配置本地 LLM 解析

系统支持使用本地 MLX LLM 解析自然语言指令，替代正则表达式解析。

**前提**: 已启动 MLX server：

```bash
omlx serve
```

**配置环境变量**（可选，使用默认值可不设置）：

```bash
export MLX_BASE_URL="http://localhost:8000/v1"
export MLX_API_KEY="swqslwlCloud"
export MLX_MODEL="Qwen3.5-9B-MLX-8bit"
```

## 运行模式

```bash
# 按钮触发模式（默认）
uv run voice_controller.py

# 文本测试模式（无需语音）
uv run voice_controller.py --text

# 测试模式（无需 Arduino）
uv run voice_controller.py --test

# 连续监听模式（无需按钮）
uv run voice_controller.py --continuous

# 文件批处理模式
uv run voice_controller.py --file tests/e2e/test_commands_pinyin.txt
```

## 语音指令

### 基本控制

| 语音指令 | 动作 |
|---------|------|
| "转到90度" / "转到一百二十度" | 绝对角度定位 |
| "顺时针30度" / "逆时针45度" | 相对旋转 |
| "正转" / "反转" / "旋转" | 连续旋转 |
| "停止" | 停止旋转 |
| "归零" / "回零" | 回到0度位置 |
| "全部归零" | 所有步进归零 |

### 脉冲步进（新增）

| 语音指令 | 动作 | 说明 |
|---------|------|------|
| "前进100步" / "后退50步" | 脉冲步进 | 正负脉冲控制 |
| "正转200步" / "反转150步" | 脉冲步进 | 同前进/后退 |
| "慢速前进300步" | 脉冲+速度 | 组合指令 |
| "粗调前进500步" | 指定设备脉冲 | 设备+脉冲组合 |

> 脉冲步数限制：最大 ±5000 步，零步会被拒绝。

### 速度控制

| 语音指令 | 动作 |
|---------|------|
| "慢速" / "中速" / "快速" | 设置当前设备速度 |
| "粗调快速" / "细调慢速" | 设置指定设备速度 |

### 设备选择

| 语音指令 | 目标设备 |
|---------|---------|
| （默认） | 步进 #0（粗调） |
| "粗调" / "一号" | 步进 #0 |
| "细调" / "二号" | 步进 #1 |

### 同音字容错示例

系统使用拼音归一化，以下错误输入均可正确识别：

| 错误输入 | 拼音 | 正确识别为 |
|---------|------|-----------|
| "不禁归零" | bu jin gui ling | 步进归零 |
| "部近玄转" | bu jin xuan zhuan | 步进旋转 |
| "国灵" | gui ling | 归零 |
| "正传" | zheng zhuan | 正转 |
| "反传" | fan zhuan | 反转 |
| "庭止" | ting zhi | 停止 |
| "顺序针" | shun shi zhen | 顺时针 |

## 串口协议 V5

### 命令格式

| 命令 | 格式 | 说明 |
|-----|------|------|
| T | `T,id,angle,speed` | 绝对角度（0-360°） |
| U | `U,id,angle,speed` | 顺时针相对角度 |
| V | `V,id,angle,speed` | 逆时针相对角度 |
| W | `W,id,0` | 归零 |
| X | `X,id,direction,speed` | 连续旋转（1=CW, 2=CCW） |
| C | `C,id,speed` | 设置速度（1-10） |
| Z | `Z,id,0` | 停止 |
| **P** | **`P,id,steps,speed`** | **脉冲步进（新增，steps 可为负）** |
| D | `D,0` | 全部归零 |
| E | `E` | 查询所有状态 |
| F | `F` | 停止所有步进 |

### 响应格式

- `INIT,S0:1,S1:0` - 启动时连接状态报告（新增）
- `OKS,id,angle` - 步进命令成功
- `ALL,S0:a,S1:b` - 所有步进状态
- `ERR,05,id` - 步进未连接错误（新增）
- `ERR,XX` - 其他错误码
- `BTN_PRESSED` - 按钮按下事件
- `READY` - Arduino 初始化完成

## 可配置命名

步进电机名称可在 `voice_controller.py` 中修改：

```python
STEPPER_NAMES = {0: "粗调", 1: "细调"}
```

修改后：
- 正则解析自动适配新名称的拼音匹配
- LLM Prompt 动态注入新名称
- TTS 反馈自动使用新名称

## 项目结构

```
arduino-servo-voice-control/
├── voice_controller.py      # 主程序（语音控制入口）
├── src/
│   ├── llm_parser.py        # LLM 指令解析器
│   └── pinyin_utils.py      # 拼音归一化 + 模糊匹配
├── servo_controller/
│   └── servo_controller.ino # Arduino 固件（步进专用 V5）
├── tests/e2e/
│   ├── test_commands_pinyin.txt  # 同音字容错测试集
│   └── test_phase7.txt           # Phase 7 脉冲步进测试集
├── generate_test_commands.py    # 测试命令生成器
├── analyze_log.py               # 离线日志分析工具
├── pyproject.toml
└── README.md
```

## 日志与分析

运行时日志保存在 `logs/` 目录（已加入 `.gitignore`）：

```bash
# 查看日志
python analyze_log.py logs/voice_controller_*.jsonl

# 导出报表
python analyze_log.py logs/voice_controller_*.jsonl --json report.json --csv report.csv
```

## 开发计划

- [x] Phase 1: 基础语音控制
- [x] Phase 2: 步进电机支持
- [x] Phase 3: 连续旋转 + 速度控制
- [x] Phase 4: LLM 自然语言解析
- [x] Phase 5: 批量处理 + 日志 + 测试工具
- [x] Phase 6: 去舵机化 + 拼音归一化 + 命名变量
- [x] **Phase 7: 脉冲步进 + INIT 握手 + 连接检测**

## 许可证

MIT
