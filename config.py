"""全局配置：模型服务、超时与路径常量。

本题所有可调参数集中在这里：换模型、换端口、改数据目录都只动这个文件。

超时可以用环境变量临时覆盖，方便“超时”这一类异常的自测：
    set WORDCARD_TIMEOUT=1
    py main.py
"""

from __future__ import annotations

import os
from pathlib import Path

# ---------- 本地模型服务 ----------
# 注意：用 127.0.0.1 而不是 localhost。
# Windows 下 localhost 可能先解析到 IPv6 的 ::1，而 Ollama 只监听 IPv4，
# 会出现 "Connection refused" 的假故障。
OLLAMA_HOST = "http://127.0.0.1:11434"
API_PATH = "/v1/chat/completions"
CHAT_URL = OLLAMA_HOST + API_PATH

# 必须与 `ollama list` 中显示的模型名完全一致。
MODEL_NAME = "qwen2.5:1.5b"

# 默认 60 秒。自测 E2（超时）时用环境变量改小，不用改代码：
#   PowerShell: $env:WORDCARD_TIMEOUT="1"; py main.py
DEFAULT_TIMEOUT_SECONDS = 60.0
_env_timeout = os.environ.get("WORDCARD_TIMEOUT", "").strip()
try:
    TIMEOUT_SECONDS = float(_env_timeout) if _env_timeout else DEFAULT_TIMEOUT_SECONDS
except ValueError:
    TIMEOUT_SECONDS = DEFAULT_TIMEOUT_SECONDS

TEMPERATURE = 0.3

# 模型偶发漏字段时的自动重试次数（0 表示不重试）。
# 实测 qwen2.5:1.5b 约 13% 的请求会漏“提醒”行，重试一次基本能拿到完整卡片。
LLM_RETRY_TIMES = 1

# ---------- 路径 ----------
# 以本文件所在目录定位，保证从任意工作目录启动都能找到 data/
PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data"
LIBRARY_PATH = DATA_DIR / "words.json"

# 批量导入时若未通过 --file 指定，默认读取这个清单
WORDLIST_PATH = PROJECT_ROOT / "samples" / "words.txt"

# ---------- 卡片字段 ----------
# 与提示词中的行首标签严格一致，解析时按这些标签提取
CARD_LABELS = ("单词", "音标", "释义", "例句", "提醒")

# 必须由模型给出的字段。单词不在此列：调用方本来就知道是哪个词，
# 让模型回显只会多一个失败点（实测 qwen2.5:1.5b 经常省略这一行）。
CARD_REQUIRED_LABELS = ("音标", "释义", "例句", "提醒")

# 模型被要求“实在不确定就写未知”时，会真的写出这些占位词。
# 它们不算有效内容，解析时按“该字段未填写”处理，交给缺字段逻辑报错，
# 而不是把“未知”当成释义存进词库。
PLACEHOLDER_VALUES = ("未知", "不知道", "不确定", "无", "暂无", "N/A", "n/a", "-", "—", "/", "…")

# 备份文件的时间戳格式：words.json.bak-20261209_2158
BACKUP_STAMP_FORMAT = "%Y%m%d_%H%M%S"

