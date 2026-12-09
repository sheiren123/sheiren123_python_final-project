"""与本地 Ollama 服务通信：构造提示词、发送 HTTP 请求、解析固定字段。

本模块是整个程序唯一访问网络的地方。上层只需调用 generate_card(word)，
不需要知道 HTTP 细节，也不需要处理超时与连接失败。

对外异常体系：
    LLMError            所有模型相关错误的基类
    ├── ServiceUnavailable  连不上服务（Ollama 没启动）
    ├── LLMTimeout          请求超时
    ├── HTTPError           服务返回非 200
    └── BadResponse         返回内容不是约定的四行格式
"""

from __future__ import annotations

import re

import requests

import config


# --------------------------------------------------------------------------
# 异常
# --------------------------------------------------------------------------
class LLMError(Exception):
    """模型调用的可读错误基类，由 main 负责转换成提示语。"""


class ServiceUnavailable(LLMError):
    """连不上本地模型服务，通常是 ollama 没启动。"""


class LLMTimeout(LLMError):
    """请求超过 config.TIMEOUT_SECONDS 仍未返回。"""


class HTTPError(LLMError):
    """服务有响应，但 HTTP 状态码不是 200。"""

    def __init__(self, message: str, status_code: int = 0) -> None:
        super().__init__(message)
        self.status_code = status_code


class BadResponse(LLMError):
    """模型有返回，但缺字段或结构不符，无法组成卡片。"""

    def __init__(self, message: str, missing: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.missing = missing


# --------------------------------------------------------------------------
# 提示词
# --------------------------------------------------------------------------
SYSTEM_PROMPT = """你是一个英语单词卡片生成器。请严格只输出下面四行，不要标题、不要序号、不要 Markdown 符号、不要代码块、不要任何解释或补充说明。

音标：<国际音标，用斜杠包裹，例如 /əˈbændən/>
释义：<中文释义，不超过 30 字>
例句：<一个简单的英文句子，不超过 15 词，后面紧跟中文翻译>
提醒：<这个单词的一个固定搭配（介词或短语），或一个常见用法错误，用一句话说明>

硬性要求：
1. 每行必须以“音标：”“释义：”“例句：”“提醒：”开头，冒号前不要加空格，不要加粗、不要加反引号。
2. 四行必须齐全，字段名不能省略；内容也不要单独成行。
3. 不要输出“单词：”这一行，单词由调用方自己记录。
4. 四行都必须写出实际内容；不确定时给出最可能的常见搭配或最典型的一个用法错误，不要写“未知”“无”这类占位词（写了会被判为缺字段）。"""


def build_messages(word: str) -> list[dict]:
    """输入单词，输出符合 OpenAI Chat 格式的 messages 列表。"""
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"单词：{word}"},
    ]


# --------------------------------------------------------------------------
# 发送请求
# --------------------------------------------------------------------------
def chat(messages: list[dict], timeout: int | None = None) -> str:
    """把 messages 发给本地服务，返回模型正文。

    失败时抛出：
        ServiceUnavailable  连接被拒绝 / 域名解析失败
        LLMTimeout          超过 timeout 秒无响应
        HTTPError           HTTP 状态码非 200
        BadResponse         响应不是合法 JSON，或结构不符合 OpenAI 格式
    """
    if timeout is None:
        timeout = config.TIMEOUT_SECONDS

    payload = {
        "model": config.MODEL_NAME,
        "messages": messages,
        "temperature": config.TEMPERATURE,
        "stream": False,
    }

    try:
        response = requests.post(config.CHAT_URL, json=payload, timeout=timeout)
    except requests.exceptions.ConnectTimeout as exc:
        raise LLMTimeout(f"连接本地模型服务超时（{timeout:g} 秒）") from exc
    except requests.exceptions.ReadTimeout as exc:
        raise LLMTimeout(f"等待模型回复超时（{timeout:g} 秒）") from exc
    except requests.exceptions.ConnectionError as exc:
        raise ServiceUnavailable(
            f"连不上本地模型服务 {config.CHAT_URL}，请先确认 Ollama 已启动"
        ) from exc
    except requests.exceptions.RequestException as exc:
        raise LLMError(f"请求本地模型服务失败：{exc}") from exc

    if response.status_code != 200:
        snippet = response.text.strip().replace("\n", " ")[:200]
        raise HTTPError(
            f"模型服务返回 HTTP {response.status_code}：{snippet}",
            status_code=response.status_code,
        )

    try:
        data = response.json()
    except ValueError as exc:
        raise BadResponse("模型服务返回的不是合法 JSON") from exc

    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise BadResponse("响应结构不符合 OpenAI 格式（缺少 choices[0].message.content）") from exc

    if not isinstance(content, str) or not content.strip():
        raise BadResponse("模型返回内容为空")

    return content


# --------------------------------------------------------------------------
# 解析固定字段
# --------------------------------------------------------------------------
# 行首标签 + 中英文冒号；标签外允许 Markdown 加粗、反引号、列表符号
_LINE_PATTERN = re.compile(
    r"^(单词|音标|释义|例句|提醒)\s*[*_`]*\s*[:：]\s*(.*)$"
)

# 模型偶尔会加粗、加反引号或加列表符号，解析前后统一去掉
_WRAPPER_CHARS = " \t*_`#>•·-"


def _clean_value(text: str) -> str:
    """输入：冒号后面的原始文本。输出：可入库的值；占位语返回空串。

    作用有两件：
    1. 去掉 Markdown 包裹符和行尾中文标点（英文句末的 "." 保留）；
    2. 把模型写的“未知/无/N/A”这类占位语当成“没填”，
       让后面的缺字段判断统一报错，而不是把“未知”当释义存进词库。
    """
    value = text.strip(_WRAPPER_CHARS).strip()
    value = value.rstrip("。；;，, ")
    if value in config.PLACEHOLDER_VALUES:
        return ""
    return value


def parse_card(raw: str, word: str) -> dict:
    """把模型正文解析成卡片字典。

    输入：
        raw   模型返回的原始文本
        word  调用方传入的单词（不信任模型回显，避免大小写被改写）
    输出：
        {"word", "phonetic", "meaning", "example", "note"}
    失败：
        BadResponse，且 missing 属性列出缺失的字段名
    """
    found: dict[str, str] = {}

    for line in raw.splitlines():
        # 先剥掉行首的列表符号与加粗标记，再匹配“字段名：”
        candidate = line.strip().lstrip(_WRAPPER_CHARS).strip()
        match = _LINE_PATTERN.match(candidate)
        if not match:
            continue
        label, value = match.group(1), _clean_value(match.group(2))
        if not value:
            continue
        # 同一标签重复出现时以第一次为准
        if label not in found:
            found[label] = value

    missing = tuple(
        label for label in config.CARD_REQUIRED_LABELS if not found.get(label)
    )
    if missing:
        raise BadResponse(
            "模型返回缺少字段：" + "、".join(missing)
            + "（模型可能回答了“未知”，或把该字段写成了别的格式）",
            missing=missing,
        )

    return {
        "word": word,
        "phonetic": found["音标"],
        "meaning": found["释义"],
        "example": found["例句"],
        "note": found["提醒"],
    }


def generate_card(word: str) -> dict:
    """一个单词进、一张卡片出：build_messages -> chat -> parse_card。"""
    messages = build_messages(word)
    raw = chat(messages)
    return parse_card(raw, word)
