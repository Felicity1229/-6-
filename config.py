"""
配置管理
读取 .env 文件中的 API Key 等配置
"""
import os
from pathlib import Path

# 项目根目录
ROOT_DIR = Path(__file__).parent

# .env 文件路径
ENV_FILE = ROOT_DIR / ".env"


def _load_env():
    """简易 .env 加载（避免依赖 python-dotenv）"""
    if not ENV_FILE.exists():
        return
    with open(ENV_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


_load_env()

# ── DeepSeek API ──
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_MODEL = "deepseek-chat"  # DeepSeek-V3

# ── Agent 配置 ──
# 当没有 API Key 时，是否使用模拟 LLM 回复（方便开发测试）
USE_MOCK_LLM = not bool(DEEPSEEK_API_KEY)

# ── UI 配置 ──
APP_NAME = "美团生活规划助手"
VERSION = "1.0.0"
