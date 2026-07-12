# 语音控制步进电机系统 V4

基于 Arduino + macOS 的语音控制系统，使用 **OpenAI Whisper** 离线语音识别 + **拼音归一化** 模糊匹配，实现高鲁棒性的步进电机语音控制。

**V4 特性**: 纯步进控制 + 拼音归一化同音字容错 + 可配置命名 + 批量指令 + 速度控制 + 连续旋转，单板双步进并可扩展到三板六步进。

## 近期变更（已对齐当前代码）

- 默认步进命名已扩展为 6 个设备：`0=张飞`，`1=赵云`，`2=前张飞`，`3=前赵云`，`4=右张飞`，`5=右赵云`（仍可在代码中自定义）。
- 当前程序默认会自动探测最多 `3` 块 Arduino 面板；每块面板控制 `2` 个步进，共最多 `6` 个步进，也可通过 `--boards` 或 `ARDUINO_BOARD_COUNT` 限制使用数量。
- 指令解析流程为：先 RegEx（拼音模糊匹配），失败后再调用 LLM fallback。
- 输入处理链路已做小范围重构：解析、日志写入、批量命令执行、步进命令执行已拆分为独立辅助函数，代码更易读也更便于复用。
- LLM 提示词已强化：纯“慢/中/快”优先识别为速度设置（`C`），并增强同音错字容错。
- 文件批处理模式执行结束后会自动输出统计并生成 JSON 报告到 `logs/`。
- 新增定向回归测试 `tests/test_voice_controller_flow.py`，覆盖 Regex 命中、LLM fallback、批量状态查询和步进状态更新。

## 功能特性

- 🎤 离线语音识别（Whisper large 模型）
- 📝 **拼音归一化**: 同音错字自动纠正（"不禁"→"步进", "国灵"→"归零"）
- 🔧 步进电机精确定位（0-360°）与连续旋转
- 🔊 语音反馈确认（TTS，macOS 原生 `say`）
- 🔘 按钮触发语音识别
- 📐 相对/绝对角度控制
- 🎙️ 速度调节：慢/中/快
- 🎛️ **多设备支持**: 默认自动检测最多 3 块 Arduino 面板，共 6 个步进，支持自定义命名和别名
- 📤 **批量指令**: 全部归零 / 全部归位 / 查询状态 / 所有停止
- 🤖 **双级解析**: RegEx（拼音模糊匹配）+ LLM fallback

## 硬件清单

- Arduino Uno × 1~3（每块面板控制 2 个步进）
- 28BYJ-48 步进电机 × 2~6
- ULN2003 步进驱动板 × 2~6
- 按钮开关
- 杜邦线若干
- 面包板

## 硬件接线

### 单块 Arduino 面板接线

当前 Python 程序会自动扫描多块 Arduino；如果你使用 2 块或 3 块面板，每块面板都按下表重复同样接线并分别烧录相同固件即可。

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

### 单块面板接线图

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

> ⚠️ **供电注意**: 每块面板带 2 个步进时，Arduino 5V 可能供电不足。建议每块面板配外部 5V 电源并与 Arduino 共地；多板同时运行时要按总电流预留余量。

## 软件安装

### 1. 安装系统依赖

`PyAudio` 在 macOS 上需要 `portaudio` 头文件和动态库。首次安装前先执行：

```bash
brew install portaudio
```

### 2. 安装 Python 依赖

```bash
cd arduino-servo-voice-control
uv sync
```

### 3. 预下载 Whisper 模型（推荐）

```bash
uv run install_whisper_model.py
```

> 首次下载后模型会自动缓存到 `~/.cache/whisper/`，后续启动直接使用。

### 4. 上传 Arduino 固件

```bash
# 打开 Arduino IDE
# 打开文件: servo_controller/servo_controller.ino
# 选择对应 Arduino 板型和串口
# 上传到每一块 Arduino Uno（多板时每块都烧录同一个固件）
```

### 5. (可选) 配置本地 LLM 解析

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

# 只使用 1 块 Arduino 面板（2 个步进）
uv run voice_controller.py --boards 1

# E2E 常用参数
uv run voice_controller.py --text --one-shot --no-feedback --status-json
uv run voice_controller.py --text --no-llm
```

参数补充（简要）：
- `--boards`：限制启用的 Arduino 面板数量；默认自动检测，最大 3 块。也可用环境变量 `ARDUINO_BOARD_COUNT` 设置。
- `--status-json`：每次执行后输出状态 JSON（E2E 读取）。
- `--no-feedback`：禁用 TTS。
- `--one-shot`：执行一条后退出。
- `--no-llm`：只用正则解析，不调用 LLM。

## 语音指令

### 基本控制

| 语音指令 | 动作 |
|---------|------|
| "转到90度" / "转到一百二十度" | 绝对角度定位 |
| "顺时针30度" / "逆时针45度" | 相对旋转 |
| "正转" / "反转" / "旋转" | 连续旋转 |
| "停止" | 停止旋转 |
| "归零" / "回零" | 回到0度位置 |
| "全部归零" / "全部归位" | 所有步进批量移动到统一位置 |
| "汇报状态" | 查询当前所有步进角度 |

### 速度控制

| 语音指令 | 动作 |
|---------|------|
| "慢速" / "中速" / "快速" | 设置当前设备速度 |
| "张飞快速" / "赵云慢速" / "三号中速" | 设置指定设备速度 |

### 设备选择

| 语音指令 | 目标设备 |
|---------|---------|
| （默认） | 步进 #0（张飞 / 一号） |
| "张飞" / "一号" | 步进 #0 |
| "赵云" / "二号" | 步进 #1 |
| "前张飞" / "三号" | 步进 #2 |
| "前赵云" / "四号" | 步进 #3 |
| "右张飞" / "五号" | 步进 #4 |
| "右赵云" / "六号" | 步进 #5 |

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

## 串口协议 V4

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
| D | `D,angle` | 批量移动到指定角度，例如 `D,0`=全部归零，`D,90`=全部归位 |
| E | `E` | 查询所有状态 |
| F | `F` | 停止所有步进 |

### 响应格式

- `OKS,id,angle` - 步进命令成功
- `ALL,S0:a,S1:b` - 单块面板上的所有步进状态（Python 端会汇总多板结果）
- `ERR,XX` - 错误码
- `BTN_PRESSED` - 按钮按下事件
- `READY` - Arduino 初始化完成

## 可配置命名

步进电机名称和别名可在 `voice_controller.py` 中修改：

```python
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
}
```

修改后：
- 正则解析自动适配新名称的拼音匹配
- 设备编号称呼（如“一号”到“六号”）仍然可用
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
│   └── servo_controller.ino # Arduino 固件（步进专用 V4）
├── tests/
│   ├── test_voice_controller_flow.py # 输入处理与执行分发的定向回归测试
│   ├── test_stepper_parse.py       # 拼音命令解析测试
│   ├── test_stepper_protocol.py    # 串口协议测试
│   ├── e2e/                        # 端到端命令与文本模式测试
│   └── integration/                # 集成与报表相关测试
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

## 许可证

MIT
