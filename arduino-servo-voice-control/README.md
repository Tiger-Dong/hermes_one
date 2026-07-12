# 步进电机文本控制系统 V5

基于 Arduino + macOS 的文本控制系统，直接从标准输入或文件读取英文命令，解析后通过串口执行步进控制。

**V5 特性**: stdin 文本输入 + 稳定 Step 映射持久化 + 速度控制 + 连续/步数移动 + 批量指令，单板双步进并可扩展到三板六步进。

## 近期变更（已对齐当前代码）

- 默认步进命名已扩展为 6 个设备：`0=张飞`，`1=赵云`，`2=前张飞`，`3=前赵云`，`4=右张飞`，`5=右赵云`（仍可在代码中自定义）。
- 当前程序默认会自动探测最多 `3` 块 Arduino 面板；每块面板控制 `2` 个步进，共最多 `6` 个步进，也可通过 `--boards` 或 `ARDUINO_BOARD_COUNT` 限制使用数量。
- 指令解析流程为：英文规则解析（忽略大小写），无 Whisper、无按钮依赖。
- 输入处理链路已做小范围重构：解析、日志写入、批量命令执行、步进命令执行已拆分为独立辅助函数，代码更易读也更便于复用。
- LLM 提示词已强化：纯“慢/中/快”优先识别为速度设置（`C`），并增强同音错字容错。
- 文件批处理模式执行结束后会自动输出统计并生成 JSON 报告到 `logs/`。
- 新增定向回归测试 `tests/test_voice_controller_flow.py`，覆盖 Regex 命中、LLM fallback、批量状态查询和步进状态更新。

## 功能特性

- ⌨️ 标准输入文本控制（stdin）
- 🧭 **稳定映射**: Step 1..N 与物理电机关系持久化到 `config/stepper_mapping.json`
- 🔧 步进电机精确定位（0-360°）与连续旋转
- 🔢 支持按步数移动（move N steps）
- 📐 相对/绝对角度控制
- ⚡ 速度调节：`slowly=2`, `default=5`, `quickly=9`
- 🎛️ **多设备支持**: 默认自动检测最多 3 块 Arduino 面板，共 6 个步进
- 📤 **批量指令**: 全部归零 / 全部归位 / 查询状态 / 所有停止

## 硬件清单

- Arduino Uno × 1~3（每块面板控制 2 个步进）
- 28BYJ-48 步进电机 × 2~6
- ULN2003 步进驱动板 × 2~6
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
| GND | 步进地线 |
| D12 | 预留 |
| D13 | LED 状态灯（板载）|

### 单块面板接线图

```
Arduino Uno
┌─────────────────┐
│  GND   ────├──┼── GND (步进 #0)
│            │  ├── GND (步进 #1)
│            │
│  5V     ───├──┼── VCC (步进 #0) [建议外部5V电源]
│            │  ├── VCC (步进 #1)
│  D2~D5  ──├──┼── IN1~IN4 (步进 #0)
│  D6~D9  ──├──┼── IN1~IN4 (步进 #1)
│  D12    ───├──┼── 预留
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

### 3. 上传 Arduino 固件

```bash
# 打开 Arduino IDE
# 打开文件: servo_controller/servo_controller.ino
# 选择对应 Arduino 板型和串口
# 上传到每一块 Arduino Uno（多板时每块都烧录同一个固件）
```

## 运行模式

```bash
# 标准输入模式（默认）
uv run voice_controller.py

# 测试模式（无需 Arduino）
uv run voice_controller.py --test

# 文件批处理模式
uv run voice_controller.py --file tests/e2e/test_commands_pinyin.txt

# 只使用 1 块 Arduino 面板（2 个步进）
uv run voice_controller.py --boards 1

# E2E 常用参数
uv run voice_controller.py --one-shot --no-feedback --status-json
```

参数补充（简要）：
- `--boards`：限制启用的 Arduino 面板数量；默认自动检测，最大 3 块。也可用环境变量 `ARDUINO_BOARD_COUNT` 设置。
- `--status-json`：每次执行后输出状态 JSON（E2E 读取）。
- `--no-feedback`：禁用 speak 输出。
- `--one-shot`：执行一条后退出。

## 英文命令格式

格式要点（忽略大小写）：
- 主体：`step 1|2|3...` 或 `step one|two|three...`
- 动作：`rotate` / `move` / `stop`
- rotate 方向：`clockwise` / `counterclockwise`（缺省 `clockwise`）
- move 方向：`forward` / `backward`（缺省 `forward`）
- rotate 数值：`N degrees`
- move 数值：`N steps`，省略数字表示持续 move
- 速度：`quickly`(9) / `slowly`(2)，缺省 5

示例：
- `step 1 rotate clockwise 20 degrees`
- `step 2 rotate 50 degrees slowly`
- `step two rotate counterclockwise 15 degrees`
- `step three move forward`
- `step 2 move forward quickly`
- `step four move forward 1000 steps`
- `step 2 move backward 100 steps`
- `step 2 move backward`
- `step 2 stop`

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
| Y | `Y,id,signed_steps,speed` | 按步数移动（正=forward, 负=backward） |
| C | `C,id,speed` | 设置速度（1-10） |
| Z | `Z,id,0` | 停止 |
| D | `D,angle` | 批量移动到指定角度，例如 `D,0`=全部归零，`D,90`=全部归位 |
| E | `E` | 查询所有状态 |
| F | `F` | 停止所有步进 |

### 响应格式

- `OKS,id,angle` - 步进命令成功
- `ALL,S0:a,S1:b` - 单块面板上的所有步进状态（Python 端会汇总多板结果）
- `ERR,XX` - 错误码
- `READY` - Arduino 初始化完成

## 稳定映射

Step 编号与物理设备的对应关系由 `config/stepper_mapping.json` 持久化。

- 首次启动时会自动为检测到的板卡分配 slot。
- 后续重启优先复用同一 fingerprint 到同一 slot。
- 每个 slot 对应两个 step：
  - slot 0 => step 1 / step 2
  - slot 1 => step 3 / step 4
  - slot 2 => step 5 / step 6

## 项目结构

```
arduino-servo-voice-control/
├── voice_controller.py      # 主程序（语音控制入口）
├── src/
│   ├── llm_parser.py        # LLM 指令解析器
│   └── ...
├── servo_controller/
│   └── servo_controller.ino # Arduino 固件（步进专用 V4）
├── tests/
│   ├── test_voice_controller_flow.py # 输入处理与执行分发的定向回归测试
│   ├── test_english_command_parse.py  # 英文命令解析测试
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
