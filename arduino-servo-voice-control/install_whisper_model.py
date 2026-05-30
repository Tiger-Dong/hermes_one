#!/usr/bin/env python3
"""
Whisper 语音模型预下载脚本

在首次运行语音控制程序前，建议先运行此脚本预下载 Whisper 模型，
避免首次运行时因下载模型而等待过久。

使用:
    uv run install_whisper_model.py

默认下载 base 模型 (~150MB)，中文识别效果好且速度快。
模型会自动缓存在 ~/.cache/whisper/ 目录。
"""

import sys


def main():
    model_size = "medium"  # 可选 tiny, base, small, medium, large
    print(f"🤖 正在下载 Whisper 模型 ({model_size}, ~150MB)...")
    print("   首次下载后会自动缓存，后续启动直接使用缓存")
    print("   这可能需要几分钟，请耐心等待...\n")

    try:
        import whisper
        model = whisper.load_model(model_size)
        print(f"\n✅ Whisper 模型 ({model_size}) 下载并缓存完成!")
        print("   缓存位置: ~/.cache/whisper/")
        print("   现在可以运行: uv run voice_controller.py")
    except Exception as e:
        print(f"\n❌ 模型下载失败: {e}")
        print("   首次运行 voice_controller.py 时会自动尝试下载")
        print("   也可手动下载后放入: ~/.cache/whisper/")
        sys.exit(1)


if __name__ == "__main__":
    main()
