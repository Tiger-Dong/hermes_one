"""
拼音归一化工具 — 将中文语音输入转换为拼音后进行模糊匹配。

解决问题：
- "不禁归零" 与 "步进归零" 拼音相同 (bu jin gui ling)
- "部近玄转" 与 "步进旋转" 拼音相同 (bu jin xuan zhuan)
- 同音字替换在拼音层完全消失

命名配置由 voice_controller.py 传入，本模块不定义默认名称。
"""

import re
from typing import Optional
from difflib import SequenceMatcher

try:
    from pypinyin import pinyin, Style
except ImportError:
    pinyin = None
    Style = None


def to_pinyin(text: str, sep: str = " ") -> str:
    """
    将中文文本转换为拼音字符串。

    - 全部小写，空格分隔
    - 保留数字和英文原样
    - 标点、语气词丢弃
    """
    if not text:
        return ""

    # 标点和多余空格统一处理
    text = re.sub(r"[\uff0c\u3002\uff1f\uff01\u3001\uff1b\uff1a\u2018\u2019\u201c\u201d\s]+", " ", text)
    text = text.strip().lower()

    if pinyin is None:
        # fallback: 无 pypinyin 时返回原文本
        return text

    result = []
    digit_buffer = []

    for ch in text:
        if ch == " ":
            continue
        if ch.isdigit():
            digit_buffer.append(ch)
            continue
        if digit_buffer:
            result.append("".join(digit_buffer))
            digit_buffer = []
        if "\u4e00" <= ch <= "\u9fff":
            py = pinyin(ch, style=Style.NORMAL, heteronym=False, errors="ignore")
            if py:
                result.append(py[0][0])
        else:
            result.append(ch)

    if digit_buffer:
        result.append("".join(digit_buffer))

    return sep.join(result)


def pinyin_similarity(a: str, b: str) -> float:
    """计算两个拼音字符串的相似度 (0.0 ~ 1.0)"""
    a = a.strip()
    b = b.strip()
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def fuzzy_contains(text_pinyin: str, keyword_pinyin: str, threshold: float = 0.75) -> bool:
    """
    模糊包含检测：判断 keyword_pinyin 是否以一定相似度包含在 text_pinyin 中。

    策略：将 text 切成与 keyword 同长度的滑动窗口，分别计算相似度，
    取最高值与 threshold 比较。
    """
    text_tokens = text_pinyin.split()
    keyword_tokens = keyword_pinyin.split()

    if not keyword_tokens:
        return False

    kw_len = len(keyword_tokens)
    best = 0.0

    for i in range(len(text_tokens) - kw_len + 1):
        window = " ".join(text_tokens[i : i + kw_len])
        sim = pinyin_similarity(window, keyword_pinyin)
        if sim > best:
            best = sim

    return best >= threshold


def extract_number(text_pinyin: str, default: int = 0, exclude_prefix: str = "") -> int:
    """从拼音文本中提取阿拉伯数字。

    Args:
        text_pinyin: 拼音文本
        default: 未找到数字时的默认值
        exclude_prefix: 要排除的前缀数字（如设备编号"1"）
    """
    numbers = re.findall(r"\d+", text_pinyin)
    for num_str in numbers:
        num = int(num_str)
        if exclude_prefix and str(num) == exclude_prefix:
            continue
        return num
    return default


# 中文数字字符映射
_CN_CHAR_MAP = {
    '一': 1, '二': 2, '两': 2, '三': 3, '四': 4,
    '五': 5, '六': 6, '七': 7, '八': 8, '九': 9,
    '十': 10, '百': 100, '千': 1000,
}

# 中文数字正则模式（从大到小，避免部分匹配）
_CN_NUMBER_PATTERNS = [
    (r'([\u4e00\u4e8c\u4e24\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d])百([\u4e00\u4e8c\u4e24\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d])十([\u4e00\u4e8c\u4e24\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d])',
     lambda g: _CN_CHAR_MAP[g[0]] * 100 + _CN_CHAR_MAP[g[1]] * 10 + _CN_CHAR_MAP[g[2]]),
    (r'([\u4e00\u4e8c\u4e24\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d])百([\u4e00\u4e8c\u4e24\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d])十',
     lambda g: _CN_CHAR_MAP[g[0]] * 100 + _CN_CHAR_MAP[g[1]] * 10),
    (r'([\u4e00\u4e8c\u4e24\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d])百',
     lambda g: _CN_CHAR_MAP[g[0]] * 100),
    (r'([\u4e00\u4e8c\u4e24\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d])十([\u4e00\u4e8c\u4e24\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d])',
     lambda g: _CN_CHAR_MAP[g[0]] * 10 + _CN_CHAR_MAP[g[1]]),
    (r'([\u4e00\u4e8c\u4e24\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d])十',
     lambda g: _CN_CHAR_MAP[g[0]] * 10),
    (r'十([\u4e00\u4e8c\u4e24\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d])',
     lambda g: 10 + _CN_CHAR_MAP[g[0]]),
    (r'十', lambda g: 10),
]


def _extract_cn_number_from_text(text: str, exclude_prefix: str = "") -> int:
    """从原始中文文本中提取数字（支持阿拉伯数字和中文数字）。

    支持："两百" → 200, "三十" → 30, "一百二十三" → 123
    """
    # 1. 先尝试阿拉伯数字
    numbers = re.findall(r'\d+', text)
    for num_str in numbers:
        num = int(num_str)
        if exclude_prefix and str(num) == exclude_prefix:
            continue
        return num

    # 2. 中文数字正则匹配（从大到小）
    for pattern, converter in _CN_NUMBER_PATTERNS:
        m = re.search(pattern, text)
        if m:
            return converter(m.groups())

    # 3. 单个数字字
    m = re.search(r'[\u4e00\u4e8c\u4e24\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d]', text)
    if m:
        return _CN_CHAR_MAP[m.group()]

    return 0


class StepperCommandMatcher:
    """
    步进电机指令模糊匹配器。

    支持可配置的设备命名，命名由外部传入，本类不再内置默认值。
    """

    # 命令模式：(拼音关键词, action, 需要角度, 需要速度, 默认值)
    PATTERNS = [
        # 绝对角度
        ("zhuan dao", "T", True, True, None),
        ("ding wei", "T", True, True, None),
        # 相对顺时针
        ("shun shi zhen", "U", True, True, None),
        ("xiang you", "U", True, True, None),
        # 相对逆时针
        ("ni shi zhen", "V", True, True, None),
        ("xiang zuo", "V", True, True, None),
        # 连续正转
        ("zheng zhuan", "X", False, True, 1),
        # 连续反转
        ("fan zhuan", "X", False, True, 2),
        # 连续旋转（无方向时默认正转）
        ("xuan zhuan", "X", False, True, 1),
        ("lian xu xuan zhuan", "X", False, True, 1),
        # 停止
        ("ting zhi", "Z", False, False, 0),
        # 归零
        ("gui ling", "W", False, False, 0),
        ("hui ling", "W", False, False, 0),
        # 设速度
        ("man su", "C", False, False, 2),
        ("zhong su", "C", False, False, 5),
        ("kuai su", "C", False, False, 8),
        # 脉冲步进（前进/后退 N步）
        ("qian jin", "P", True, True, None),   # 前进 N步 → 正脉冲
        ("hou tui", "P", True, True, None),    # 后退 N步 → 负脉冲
        ("zheng zhuan bu", "P", True, True, None),  # 正转 N步
        ("fan zhuan bu", "P", True, True, None),    # 反转 N步
    ]

    # 批量命令
    BATCH_PATTERNS = [
        ("quan bu gui ling", "D", 0, "全部归零"),
        ("quan bu gui wei", "D", 90, "全部归位"),
        ("suo you gui ling", "D", 0, "全部归零"),
        ("hui bao zhuang tai", "E", None, "查询状态"),
        ("suo you ting zhi", "F", None, "全部停止"),
    ]

    # 速度关键词
    SPEED_KEYWORDS = {
        "man": 2,
        "man su": 2,
        "zhong": 5,
        "zhong su": 5,
        "kuai": 8,
        "kuai su": 8,
    }

    def __init__(self, stepper_names: dict):
        """
        Args:
            stepper_names: 步进命名映射，如 {0: "粗调", 1: "细调"}
                           必须传入，不再内置默认值。
        """
        if not stepper_names:
            raise ValueError("stepper_names 不能为空，请从 voice_controller.STEPPER_NAMES 传入")
        self.stepper_names = dict(stepper_names)

        # 预计算名称的拼音，用于快速匹配
        self._name_pinyins = {}
        for dev_id, name in self.stepper_names.items():
            self._name_pinyins[dev_id] = to_pinyin(name)

        # 也包含默认编号呼称的拼音
        self._id_pinyins = {
            0: to_pinyin("一号"),
            1: to_pinyin("二号"),
        }
        # 阿拉伯数字编号也要匹配（"1号" → "1 hao"）
        self._id_num_pinyins = {
            0: to_pinyin("1号"),
            1: to_pinyin("2号"),
        }
        # 预计算编号数字字符串，用于排除
        self._id_number_strs = {0: "1", 1: "2"}

        # 各设备的当前速度和方向（由 voice_controller 更新）
        self.current_speeds = {0: 5, 1: 5}
        self.current_dirs = {0: 1, 1: 1}  # 1=CW, 2=CCW

    def _extract_device_id(self, text_pinyin: str) -> int:
        """从拼音文本中提取设备 ID。

        优先匹配自定义名称，再匹配默认编号。
        """
        best_id = 0
        best_sim = 0.0

        # 检查自定义名称
        for dev_id, name_py in self._name_pinyins.items():
            sim = pinyin_similarity(text_pinyin, name_py)
            # 也检查是否包含
            if fuzzy_contains(text_pinyin, name_py, threshold=0.85):
                return dev_id
            if sim > best_sim and sim > 0.5:
                best_sim = sim
                best_id = dev_id

        # 检查编号呼称（中文数字：一号/二号）
        for dev_id, id_py in self._id_pinyins.items():
            if fuzzy_contains(text_pinyin, id_py, threshold=0.85):
                return dev_id
            sim = pinyin_similarity(text_pinyin, id_py)
            if sim > best_sim and sim > 0.5:
                best_sim = sim
                best_id = dev_id

        # 检查编号呼称（阿拉伯数字：1号/2号）
        for dev_id, id_py in self._id_num_pinyins.items():
            if fuzzy_contains(text_pinyin, id_py, threshold=0.85):
                return dev_id
            sim = pinyin_similarity(text_pinyin, id_py)
            if sim > best_sim and sim > 0.5:
                best_sim = sim
                best_id = dev_id

        return best_id

    # 速度关键词
    SPEED_KEYWORDS = {
        "man": 2,
        "man su": 2,
        "zhong": 5,
        "zhong su": 5,
        "kuai": 8,
        "kuai su": 8,
    }

    def _extract_speed(self, text_pinyin: str) -> Optional[int]:
        """从拼音文本中提取速度。返回 None 表示未检测到速度词。"""
        for kw_py, speed in self.SPEED_KEYWORDS.items():
            if fuzzy_contains(text_pinyin, kw_py, threshold=0.85):
                return speed
        return None

    def match(self, text: str) -> Optional[tuple]:
        """
        解析文本指令，返回 (cmd_str, desc, device_id, device_type, speed)。

        device_type 固定为 "stepper"，批量命令为 "batch"。
        """
        # 先转为拼音
        py = to_pinyin(text)

        # 1. 检查批量命令
        for kw_py, action, value, desc in self.BATCH_PATTERNS:
            if fuzzy_contains(py, kw_py, threshold=0.85):
                if value is not None:
                    return (f"{action},{value}", desc, -1, "batch", None)
                return (action, desc, -1, "batch", None)

        # 2. 提取设备 ID
        device_id = self._extract_device_id(py)
        device_name = self.stepper_names.get(device_id, f"步进{device_id}")

        # 3. 匹配单个命令 —— 优先检查脉冲命令（前进/后退等），避免被速度词抢占
        best_pattern = None
        best_sim = 0.0
        is_pulse_cmd = False

        for kw_py, action, needs_angle, needs_speed, default_value in self.PATTERNS:
            if fuzzy_contains(py, kw_py, threshold=0.8):
                sim = pinyin_similarity(py, kw_py)
                # 脉冲命令（P）优先级更高
                if action == "P":
                    is_pulse_cmd = True
                    best_pattern = (kw_py, action, needs_angle, needs_speed, default_value)
                    break  # P命令一旦匹配立即采用，不继续比较
                if sim > best_sim:
                    best_sim = sim
                    best_pattern = (kw_py, action, needs_angle, needs_speed, default_value)

        if best_pattern is None:
            return None

        _, action, needs_angle, needs_speed, default_value = best_pattern

        # 4. 提取参数
        # 检测设备编号，用于排除该数字避免被当步数/角度
        exclude_num = ""
        for dev_id, id_py in self._id_pinyins.items():
            if fuzzy_contains(py, id_py, threshold=0.85):
                exclude_num = self._id_number_strs.get(dev_id, "")
                break
        if not exclude_num:
            for dev_id, id_py in self._id_num_pinyins.items():
                if fuzzy_contains(py, id_py, threshold=0.85):
                    exclude_num = self._id_number_strs.get(dev_id, "")
                    break

        # 优先从原始文本提取中文数字（避免拼音同音字混淆）
        cn_number = _extract_cn_number_from_text(text, exclude_prefix=exclude_num)

        if cn_number > 0:
            angle = cn_number
            steps = cn_number
        else:
            angle = extract_number(py, default=0, exclude_prefix=exclude_num)
            steps = extract_number(py, default=0, exclude_prefix=exclude_num)

        # 速度：命令中显式提到速度词则更新，否则沿用当前记忆值
        # 对于脉冲命令，速度词只作为参数，不单独触发速度设置
        explicit_speed = self._extract_speed(py)
        if explicit_speed is not None and action != "P":
            self.current_speeds[device_id] = explicit_speed
        speed = self.current_speeds.get(device_id, 5)

        # 5. 构建命令
        if action == "X":
            # 方向：命令中显式提到方向词则更新，否则沿用当前记忆值
            if "fan" in py or "ni" in py:
                self.current_dirs[device_id] = 2
            elif "zheng" in py or "shun" in py:
                self.current_dirs[device_id] = 1
            direction = self.current_dirs.get(device_id, 1)
            cmd_str = f"{action},{device_id},{direction},{speed}"
            dir_desc = "正转" if direction == 1 else "反转"
            desc = f"{device_name}{dir_desc}"
        elif action == "C":
            value = default_value if default_value is not None else 5
            cmd_str = f"{action},{device_id},{value}"
            spd_desc = {2: "慢速", 5: "中速", 8: "快速"}.get(value, str(value))
            desc = f"{device_name}设为{spd_desc}"
        elif action in ("W", "Z"):
            cmd_str = f"{action},{device_id},0"
            desc = f"{device_name}归零" if action == "W" else f"{device_name}已停止"
        elif action == "P":
            # 脉冲步进：前进/正转=正步数，后退/反转=负步数
            if "hou" in py or "fan" in py or "tui" in py:
                steps = -steps
            cmd_str = f"{action},{device_id},{steps},{speed}"
            dir_desc = "后退" if steps < 0 else "前进"
            desc = f"{device_name}{dir_desc}{abs(steps)}步"
        elif needs_angle:
            cmd_str = f"{action},{device_id},{angle},{speed}"
            action_desc = {
                "T": f"转到{angle}度",
                "U": f"顺时针{angle}度",
                "V": f"逆时针{angle}度",
            }.get(action, action)
            desc = f"{device_name}{action_desc}"
        else:
            cmd_str = f"{action},{device_id},0"
            desc = f"{device_name}执行{action}"

        return (cmd_str, desc, device_id, "stepper", speed if needs_speed else None)
