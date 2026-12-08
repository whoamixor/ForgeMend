import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
os.environ.setdefault("BOT_TOKEN", "1:test")
for k in ("GEMINI_API_KEY", "GROQ_API_KEY", "NVIDIA_API_KEY", "IFLOW_API_KEY", "QWEN_API_KEY", "KIRO_API_KEY"):
    os.environ.pop(k, None)
