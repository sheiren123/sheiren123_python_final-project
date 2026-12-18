"""词库持久化：读写 data/words.json、去重添加、掌握标记。

词库结构（磁盘上就是这个形状）：
    {"words": [ {"word": ..., "phonetic": ..., "meaning": ...,
                 "example": ..., "tip": ..., "mastered": false}, ... ]}

设计约定：
1. 写盘一律 UTF-8 + ensure_ascii=False，中文在文件里直接可读，方便人工检查。
2. 写盘用“先写 .tmp 再 os.replace”，避免写到一半断电留下半个文件。
3. 去重键是 normalize_word(word)，即去首尾空白 + 转小写；
   但卡片里保存的仍是用户输入的原样写法（Apple 不会变成 apple）。
4. 损坏的文件不直接覆盖：先改名备份成 words.json.bak-时间戳，再抛可读异常，
   调用方提示用户后再次 load 即可得到空词库。
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

import config


# --------------------------------------------------------------------------
# 异常
# --------------------------------------------------------------------------
class StorageError(Exception):
    """词库读写相关的可读错误基类，由 main 转换成用户提示。"""


class LibraryCorruptError(StorageError):
    """词库文件存在但不是合法 JSON，或结构不符合约定。"""

    def __init__(self, message: str, path: Path, backup_path: Path | None = None) -> None:
        super().__init__(message)
        self.path = path
        self.backup_path = backup_path


class SaveError(StorageError):
    """写盘失败（磁盘满、无权限、文件被占用）。"""

    def __init__(self, message: str, path: Path) -> None:
        super().__init__(message)
        self.path = path


# --------------------------------------------------------------------------
# 内部工具
# --------------------------------------------------------------------------
_STRING_FIELDS = ("word", "phonetic", "meaning", "example", "tip")


def _library_path(library_path: str | Path | None) -> Path:
    """作用：把 None 或字符串统一成 Path；不传就用 config.LIBRARY_PATH。"""
    return Path(library_path) if library_path is not None else config.LIBRARY_PATH


def _normalize_entry(item: dict) -> dict:
    """作用：把读到的词条补齐成固定六个字段，避免下游 KeyError。"""
    entry = {field: item.get(field) or "" for field in _STRING_FIELDS}
    entry["word"] = str(entry["word"]).strip()
    entry["mastered"] = bool(item.get("mastered", False))
    return entry


def _backup_corrupt(path: Path) -> Path:
    """作用：把损坏的词库改名备份；输入损坏文件路径，输出备份文件路径。"""
    stamp = datetime.now().strftime(config.BACKUP_STAMP_FORMAT)
    backup = path.with_name(f"{path.name}.bak-{stamp}")
    # 同一秒内连续损坏两次时，不能让后一次覆盖前一次的备份
    counter = 2
    while backup.exists():
        backup = path.with_name(f"{path.name}.bak-{stamp}-{counter}")
        counter += 1
    try:
        os.replace(path, backup)
    except OSError:
        # 备份失败也不掩盖原始故障
        return path
    return backup


# --------------------------------------------------------------------------
# 基础读写
# --------------------------------------------------------------------------
def normalize_word(word: str) -> str:
    """去重键。

    输入：用户输入的单词字符串。
    输出：去掉首尾空白并转小写的字符串。
    作用：让 "Apple"、"apple "、"APPLE" 被判定为同一个词。
    """
    if not isinstance(word, str):
        raise StorageError(f"单词必须是字符串，收到的是 {type(word).__name__}")
    return word.strip().lower()


def empty_library() -> dict:
    """输入：无。输出：{"words": []}。作用：构造一个空词库。"""
    return {"words": []}


def ensure_data_dir(library_path: str | Path | None = None) -> Path:
    """输入：词库路径（可省）。输出：词库所在目录。作用：保证 data/ 存在，首次运行不报错。"""
    directory = _library_path(library_path).parent
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise SaveError(f"无法创建数据目录：{directory}（{exc.strerror or exc}）", directory) from exc
    return directory


def load_library(library_path: str | Path | None = None) -> dict:
    """读取词库。

    输入：词库路径（可省，默认 config.LIBRARY_PATH）。
    输出：{"words": [...]} 形式的字典；文件不存在时先创建空词库文件再返回。
    失败：LibraryCorruptError（文件损坏，已备份）、StorageError（读不出来）。
    作用：程序启动时把磁盘词库载入内存。
    """
    path = _library_path(library_path)

    if not path.exists():
        ensure_data_dir(path)
        library = empty_library()
        save_library(library, path)
        return library

    try:
        raw = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        backup = _backup_corrupt(path)
        raise LibraryCorruptError(
            f"词库不是 UTF-8 编码（{exc.reason}），已备份为 {backup.name}；下次启动将重建空词库。",
            path,
            backup,
        ) from exc
    except OSError as exc:
        raise StorageError(f"读取词库失败：{path}（{exc.strerror or exc}）") from exc

    if not raw.strip():
        # 空文件按空词库处理，不算损坏，也无需备份
        library = empty_library()
        save_library(library, path)
        return library

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        backup = _backup_corrupt(path)
        raise LibraryCorruptError(
            f"词库文件不是合法 JSON（第 {exc.lineno} 行第 {exc.colno} 列：{exc.msg}），"
            f"已备份为 {backup.name}；下次启动将重建空词库。",
            path,
            backup,
        ) from exc

    if not isinstance(data, dict) or not isinstance(data.get("words"), list):
        backup = _backup_corrupt(path)
        raise LibraryCorruptError(
            f'词库结构不符：顶层应为 {{"words": [...]}}，已备份为 {backup.name}。',
            path,
            backup,
        )

    entries = []
    for index, item in enumerate(data["words"], start=1):
        if not isinstance(item, dict) or not isinstance(item.get("word"), str):
            backup = _backup_corrupt(path)
            raise LibraryCorruptError(
                f"第 {index} 个词条不是对象或缺少 word 字段，已备份为 {backup.name}。",
                path,
                backup,
            )
        entries.append(_normalize_entry(item))

    return {"words": entries}


def save_library(library: dict, library_path: str | Path | None = None) -> Path:
    """保存词库。

    输入：词库字典、词库路径（可省）。
    输出：实际写入的文件路径。
    失败：SaveError（目录建不出来、写盘失败）。
    作用：把内存里的词库原子地落盘（先写 .tmp 再替换，防止写坏原文件）。
    """
    if not isinstance(library, dict) or not isinstance(library.get("words"), list):
        raise StorageError('词库结构不符：顶层应为 {"words": [...]}')

    path = _library_path(library_path)
    ensure_data_dir(path)

    payload = json.dumps(library, ensure_ascii=False, indent=2) + "\n"
    tmp_path = path.with_name(path.name + ".tmp")
    try:
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(tmp_path, path)
    except OSError as exc:
        raise SaveError(f"保存词库失败：{path}（{exc.strerror or exc}）", path) from exc
    return path


# --------------------------------------------------------------------------
# 查询与修改
# --------------------------------------------------------------------------
def find_entry(library: dict, word: str) -> dict | None:
    """输入：词库、单词。输出：命中的词条，找不到返回 None。作用：按去重键查找。"""
    key = normalize_word(word)
    for entry in library["words"]:
        if normalize_word(entry["word"]) == key:
            return entry
    return None


def add_card(
    library: dict,
    card: dict,
    library_path: str | Path | None = None,
) -> tuple[bool, str]:
    """添加一张卡片。

    输入：
        library      已载入的词库
        card         至少含 word / phonetic / meaning / example，
                     "tip"（或 llm_client 返回的 "note"）作为提醒字段
        library_path 词库路径（可省）
    输出：(是否新增, 可读提示)。重复时不写盘，返回 (False, "「x」已存在…")。
    作用：去重后追加词条并立即落盘。
    """
    raw_word = card.get("word")
    if not isinstance(raw_word, str) or not raw_word.strip():
        return False, "卡片缺少有效的 word 字段，未写入"

    display_word = raw_word.strip()
    if find_entry(library, display_word) is not None:
        return False, f"「{display_word}」已存在，未重复写入"

    entry = {
        "word": display_word,
        "phonetic": str(card.get("phonetic") or "").strip(),
        "meaning": str(card.get("meaning") or "").strip(),
        "example": str(card.get("example") or "").strip(),
        "tip": str(card.get("tip") or card.get("note") or "").strip(),
        "mastered": False,
    }
    library["words"].append(entry)
    try:
        save_library(library, library_path)
    except Exception:
        # 写盘失败时回滚内存，保持内存与磁盘一致
        library["words"].pop()
        raise
    return True, f"已添加「{display_word}」"


def set_mastered(
    library: dict,
    word: str,
    mastered: bool = True,
    library_path: str | Path | None = None,
) -> tuple[bool, str]:
    """标记掌握状态并立即写回。

    输入：词库、单词、目标状态（默认 True）、词库路径（可省）。
    输出：(是否找到并修改, 可读提示)。
    作用：/know 与 /reset 单条切换用；改完马上落盘，退出程序也不会丢标记。
    """
    entry = find_entry(library, word)
    if entry is None:
        return False, f"词库里没有「{word}」，无法标记"

    old_value = entry.get("mastered", False)
    entry["mastered"] = bool(mastered)
    try:
        save_library(library, library_path)
    except Exception:
        # 写盘失败时回滚内存，避免退出进度与磁盘不一致
        entry["mastered"] = old_value
        raise
    state = "已掌握" if entry["mastered"] else "未掌握"
    return True, f"「{entry['word']}」已标记为{state}"


def reset_mastered(
    library: dict,
    library_path: str | Path | None = None,
) -> tuple[int, str]:
    """清空全部掌握标记。

    输入：词库、词库路径（可省）。
    输出：(被改回未掌握的词条数, 可读提示)。
    作用：/reset 用；只写一次盘，不是逐条写。
    """
    changed_entries = []
    for entry in library["words"]:
        if entry.get("mastered"):
            changed_entries.append(entry)

    for entry in changed_entries:
        entry["mastered"] = False

    if changed_entries:
        try:
            save_library(library, library_path)
        except Exception:
            for entry in changed_entries:
                entry["mastered"] = True
            raise
    return len(changed_entries), f"已清除 {len(changed_entries)} 个掌握标记"


def list_unmastered(library: dict) -> list[dict]:
    """输入：词库。输出：mastered 为 False 的词条列表（保持原有顺序）。
    作用：背诵模式从这里取候选，再交给 random.choice 抽卡；空列表即“全部已掌握”。
    """
    return [entry for entry in library["words"] if not entry.get("mastered")]
