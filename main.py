"""程序入口：启动菜单、手动录入单词、从 txt 清单批量导入、抽卡背诵。

四条主流程都已实现；背诵模式的状态机在 review_mode()：
每次只保存“当前卡片”与“反面是否已翻开”两个变量，所以 /know 永远作用于
用户正在看的那个单词，不会因为重新抽卡而标错词。

命令行：
    py main.py                      # 交互式菜单
    py main.py --file 清单.txt      # 直接导入 txt 清单后退出
    py main.py --data 目录          # 换一个数据目录（自测时用，不污染 data/）
"""

from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

import config
import llm_client
import storage

MENU_TEXT = """============================================
 AI 单词卡片助手（本地模型：{model}）
============================================
  1. 手动录入单词
  2. 从 txt 清单批量导入
  3. 背诵模式（抽卡背诵）
  /exit  或  0  退出
--------------------------------------------"""

EXIT_COMMANDS = {"exit", "quit", "q", "/exit", "\\exit", "0"}
HELP_COMMANDS = {"help", "?", "/help", "\\help", "/?", "\\?"}


# --------------------------------------------------------------------------
# 输入输出小工具
# --------------------------------------------------------------------------
def prompt(text: str) -> str | None:
    """输入：提示语。输出：用户输入（已去首尾空白）；遇到 Ctrl+Z/Ctrl+D 返回 None。
    作用：统一处理 EOF，避免读输入时抛异常。
    """
    try:
        return input(text).strip()
    except EOFError:
        return None


def command_of(raw: str) -> str:
    """输入：用户原始输入。输出：小写后的指令名。
    作用：让 /exit、\\exit、EXIT 都指向同一个指令（题目 PDF 用反斜杠，这里两种都收）。
    """
    text = raw.strip().lower()
    if text.startswith(("/", "\\")):
        return "/" + text[1:]
    return text


def format_llm_error(exc: llm_client.LLMError) -> str:
    """输入：模型层异常。输出：给用户看的一句话。
    作用：把技术异常翻译成“人话”，而不是把 traceback 甩给用户。
    """
    if isinstance(exc, llm_client.ServiceUnavailable):
        return ("本地模型服务没有响应。请先另开一个窗口运行 ollama serve，"
                "确认 ollama list 里能看到模型后再试。")
    if isinstance(exc, llm_client.LLMTimeout):
        return ("模型太久没有回复（超时）。可以稍等再试，或在 config.py 里调大 TIMEOUT_SECONDS。")
    if isinstance(exc, llm_client.HTTPError):
        return (f"模型服务返回异常状态码 {exc.status_code}。"
                f"常见原因是 config.py 里的 MODEL_NAME 与本机 ollama list 不一致。")
    if isinstance(exc, llm_client.BadResponse):
        return (f"模型返回的内容不符合卡片格式：{exc}。"
                "可以把这个词再录一次；若同一个词反复失败，说明当前模型能力不足，"
                "可把 config.py 里的 MODEL_NAME 换成更大的模型（例如 qwen2.5:3b）。")
    return f"调用模型时出错：{exc}"


# --------------------------------------------------------------------------
# 词库载入
# --------------------------------------------------------------------------
def load_or_recover(library_path: Path) -> dict | None:
    """输入：词库路径。输出：词库字典；无法恢复时返回 None。
    作用：处理 E4（词库损坏）——损坏时提示备份位置，重建空词库后继续运行。
    """
    try:
        return storage.load_library(library_path)
    except storage.LibraryCorruptError as exc:
        print(f"[提示] {exc}")
        print("[提示] 已重建空词库，原文件保留在备份里，可手工检查。")
        try:
            return storage.load_library(library_path)
        except storage.StorageError as retry_exc:
            print(f"[错误] 重建词库失败：{retry_exc}")
            return None
    except storage.StorageError as exc:
        print(f"[错误] {exc}")
        return None


# --------------------------------------------------------------------------
# 单条录入
# --------------------------------------------------------------------------
def generate_and_store(library: dict, word: str, library_path: Path) -> tuple[str, str]:
    """输入：词库、单词、词库路径。输出：(结果类型, 提示语)。
    结果类型为 ok / duplicate / empty / model_error / storage_error，
    作用：一条链跑完“查重 → 调模型 → 存盘”，供手动录入与批量导入共用。
    模型返回格式不符时会自动重试 config.LLM_RETRY_TIMES 次：
    1.5b 偶发漏“提醒”行，重试一次通常就完整了；连接失败与超时不重试。
    """
    if not word.strip():
        return "empty", "没有输入单词。"

    if storage.find_entry(library, word) is not None:
        return "duplicate", f"「{word.strip()}」已存在，未重复写入。"

    attempt = 0
    while True:
        try:
            card = llm_client.generate_card(word.strip())
            break
        except llm_client.BadResponse as exc:
            if attempt < config.LLM_RETRY_TIMES:
                attempt += 1
                print(f"  [重试] 模型少给了字段（{exc.missing or exc}），再请求一次……")
                continue
            fields = "、".join(exc.missing) if exc.missing else "若干字段"
            return "model_error", (
                f"模型返回缺少字段：{fields}（已自动重试 {attempt} 次仍失败）。"
                "可以换个词再试，或把 config.py 里的 MODEL_NAME 换成更大的模型。"
            )
        except llm_client.LLMError as exc:
            return "model_error", format_llm_error(exc)

    try:
        added, message = storage.add_card(library, card, library_path)
    except storage.StorageError as exc:
        return "storage_error", f"保存失败：{exc}"

    return ("ok" if added else "duplicate"), message


def manual_input(library: dict, library_path: Path) -> None:
    """输入：词库、词库路径。输出：无。
    作用：手动录入模式——反复提示输入单词，直接回车返回菜单。
    """
    print("\n--- 手动录入（直接回车返回菜单）---")
    while True:
        word = prompt("单词：")
        if word is None:
            print("\n[提示] 输入已结束，返回菜单。")
            return
        if not word:
            print("[提示] 输入为空，已返回菜单。")
            return

        print("  正在请求本地模型生成卡片……")
        kind, message = generate_and_store(library, word, library_path)
        mark = {"ok": "[完成]", "duplicate": "[跳过]", "empty": "[提示]"}.get(kind, "[失败]")
        print(f"  {mark} {message}")
        if kind == "ok":
            entry = storage.find_entry(library, word)
            print(f"      音标：{entry['phonetic']}")
            print(f"      释义：{entry['meaning']}")
            print(f"      例句：{entry['example']}")
            print(f"      提醒：{entry['tip']}")

        again = prompt("继续录入？(y/N)：")
        if again is None or again.lower() not in {"y", "yes", "是"}:
            print()
            return


# --------------------------------------------------------------------------
# 批量导入
# --------------------------------------------------------------------------
def read_word_file(file_path: Path) -> tuple[list[str], int]:
    """输入：txt 路径。输出：(非空单词列表, 空行数)。
    作用：按行读清单，跳过空行并统计数量；Windows 记事本存的 GBK 文件也能读。
    失败：FileNotFoundError / UnicodeDecodeError / OSError，由调用方转成提示。
    """
    raw_bytes = file_path.read_bytes()
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("gbk")

    words: list[str] = []
    blank = 0
    for line in text.splitlines():
        word = line.strip()
        if not word:
            blank += 1
            continue
        words.append(word)
    return words, blank


def trim_reason(reason: str) -> str:
    """输入：format_llm_error 生成的长提示。输出：一句话摘要。

    作用：批量导入的失败明细只保留第一句，避免同一条建议把统计刷屏。
    """
    head = reason.split("。")[0].strip()
    return head + "。" if head else reason


def import_from_file(library: dict, file_path: Path, library_path: Path) -> dict:
    """输入：词库、txt 路径、词库路径。输出：统计字典。
    作用：逐行生成卡片入库；单行失败只记录不中断，最后汇总成功/跳过/重复/失败。
    统计键：total 总行数、blank 空行、ok 成功、duplicate 重复、failed 失败、details 失败明细。
    """
    stats = {"total": 0, "blank": 0, "ok": 0, "duplicate": 0, "failed": 0, "details": []}

    try:
        words, blank = read_word_file(file_path)
    except FileNotFoundError:
        print(f"[错误] 找不到清单文件：{file_path}")
        stats["failed"] = 1
        return stats
    except UnicodeDecodeError:
        print(f"[错误] 清单编码无法识别（既不是 UTF-8 也不是 GBK）：{file_path}")
        stats["failed"] = 1
        return stats
    except OSError as exc:
        print(f"[错误] 读取清单失败：{file_path}（{exc.strerror or exc}）")
        stats["failed"] = 1
        return stats

    stats["blank"] = blank
    stats["total"] = len(words) + blank

    if not words:
        # 对应“清单只有空行”这一类异常：仍然给出与正常导入一致的统计，便于截图取证
        print(f"[提示] 清单里没有有效单词（空行 {blank} 行）：{file_path}")
        print(f"    总行数：{stats['total']}    成功：0    "
              f"跳过空行：{stats['blank']}    失败：0")
        return stats

    print(f"\n--- 开始导入：{file_path}")
    print(f"    待处理 {len(words)} 个单词，空行 {blank} 行\n")

    for index, word in enumerate(words, start=1):
        kind, message = generate_and_store(library, word, library_path)
        print(f"  [{index}/{len(words)}] {word} -> {message}")

        if kind == "ok":
            stats["ok"] += 1
        elif kind == "duplicate":
            stats["duplicate"] += 1
        else:
            stats["failed"] += 1
            stats["details"].append((word, message))

    print("\n--- 导入完成")
    print(f"    总行数：{stats['total']}")
    print(f"    成功：{stats['ok']}    跳过空行：{stats['blank']}    "
          f"重复：{stats['duplicate']}    失败：{stats['failed']}")
    print(f"    词库现有 {len(library['words'])} 条")

    if stats["details"]:
        print("\n    失败明细：")
        for word, message in stats["details"][:5]:
            print(f"      - {word}：{trim_reason(message)}")
        if len(stats["details"]) > 5:
            print(f"      …… 另有 {len(stats['details']) - 5} 条未显示")

    return stats


# --------------------------------------------------------------------------
# 背诵模式
# --------------------------------------------------------------------------
REVIEW_HELP = """指令说明：
  回车      翻开当前卡片，看音标、释义与例句
  /know     标记当前单词为「已掌握」，并立即写回词库
  /next     换一张卡片（不标记）
  /reset    清空全部「已掌握」标记
  /exit     退出背诵模式，回到主菜单"""


def show_card_front(entry: dict) -> None:
    """输入：词条。输出：无。
    作用：只显示卡片正面（单词），答案留到用户按回车，避免“先看到释义再回忆”。
    """
    print("\n" + "-" * 46)
    print(f"  单词：{entry['word']}")
    print("  按回车翻面 · /know 已掌握 · /next 换一张 · /reset 清空标记 · /exit 退出")
    print("-" * 46)


def show_card_back(entry: dict) -> None:
    """输入：词条。输出：无。作用：显示卡片反面：音标、释义、例句、提醒。"""
    print(f"  音标：{entry.get('phonetic') or '（无）'}")
    print(f"  释义：{entry.get('meaning') or '（无）'}")
    print(f"  例句：{entry.get('example') or '（无）'}")
    print(f"  提醒：{entry.get('tip') or '（无）'}")


def mastered_count(library: dict) -> int:
    """输入：词库。输出：已掌握条数。作用：显示进度，也用来判断“全部掌握”。"""
    return len(library["words"]) - len(storage.list_unmastered(library))


def clear_mastered(library: dict, library_path: Path) -> bool:
    """输入：词库、词库路径。输出：是否真的清空了标记。
    作用：/reset 的统一实现——先确认再写盘。两个入口（有卡片时、全部掌握时）共用，
    避免同一个指令在两处行为不一致。
    """
    marked = mastered_count(library)
    if marked == 0:
        print("  目前没有任何「已掌握」标记，无需清空。")
        return False

    answer = prompt(f"  确定清空全部 {marked} 条「已掌握」标记吗？(y/N)：")
    if answer is None or answer.lower() not in {"y", "yes", "是"}:
        print("  已取消。")
        return False

    try:
        _cleared, message = storage.reset_mastered(library, library_path)
    except storage.StorageError as exc:
        print(f"  [失败] 清空标记没有保存：{exc}")
        return False
    print(f"  {message}")
    return True


def review_mode(library: dict, library_path: Path) -> None:
    """输入：词库、词库路径。输出：无。
    作用：抽卡背诵。状态只记两个变量——
        current：当前正在看的词条；为 None 表示“该抽下一张”。
        flipped：当前卡片的反面是否已经翻开过。
    因为 /know、/next、/reset 都先读 current["word"] 再改状态，所以不会标错词。
    """
    total = len(library["words"])
    if total == 0:
        print("\n[提示] 词库还是空的，先录入或导入一些单词吧。")
        return

    print(f"\n--- 背诵模式（词库共 {total} 条，已掌握 {mastered_count(library)} 条）---")
    print(REVIEW_HELP)

    current: dict | None = None
    flipped = False

    while True:
        # ① 没有当前卡片时，抽一张新的
        if current is None:
            candidates = storage.list_unmastered(library)
            if not candidates:
                print(f"\n[提示] 没有可背诵的卡片：{total} 条已全部标记为「已掌握」。")
                print("       /next 也换不出新卡；输入 /reset 清空全部标记，或 /exit 返回菜单。")
                raw = prompt("指令：")
                if raw is None:
                    print("\n[提示] 输入已结束，返回菜单。")
                    return
                name = command_of(raw)
                if name in EXIT_COMMANDS:
                    print("\n已退出背诵模式。")
                    return
                if name == "/reset":
                    clear_mastered(library, library_path)
                    continue
                print("  现在只能输入 /reset 或 /exit。")
                continue

            current = random.choice(candidates)
            flipped = False
            show_card_front(current)
            continue

        # ② 读指令
        raw = prompt("指令（回车翻面）：")
        if raw is None:
            print("\n[提示] 输入已结束，返回菜单。")
            return

        name = command_of(raw)

        if name in EXIT_COMMANDS:
            print(f"\n已退出背诵模式（当前进度：已掌握 {mastered_count(library)}/{total}）。")
            return

        if raw == "":
            if flipped:
                print("  （这张已经翻开过，可输入 /next 换一张，或 /know 标记已掌握）")
            else:
                show_card_back(current)
                flipped = True
            continue

        if name == "/know":
            try:
                ok, message = storage.set_mastered(library, current["word"], True, library_path)
            except storage.StorageError as exc:
                print(f"  [失败] 标记没有保存：{exc}")
                continue
            print(f"  {message}")
            if ok:
                print(f"  进度：已掌握 {mastered_count(library)}/{total}")
            current = None
            flipped = False
            continue

        if name == "/next":
            current = None
            flipped = False
            continue

        if name == "/reset":
            if clear_mastered(library, library_path):
                current = None
                flipped = False
            continue

        if name in HELP_COMMANDS:
            print(REVIEW_HELP)
            continue

        print(f"  [提示] 背诵模式里没有「{raw}」这个指令。")
        print("  可用：回车、/know、/next、/reset、/exit")


# --------------------------------------------------------------------------
# 菜单
# --------------------------------------------------------------------------
def print_menu() -> None:
    """输入：无。输出：无。作用：打印主菜单。"""
    print(MENU_TEXT.format(model=config.MODEL_NAME))


def menu_loop(library: dict, library_path: Path) -> int:
    """输入：词库、词库路径。输出：进程退出码。
    作用：主循环——显示菜单、分发选项，直到 /exit。
    """
    print(f"\n词库文件：{library_path}（{len(library['words'])} 条）")

    while True:
        print_menu()
        raw = prompt("请选择：")
        if raw is None:
            print("\n[提示] 输入已结束，退出。")
            return 0

        name = command_of(raw)

        if name in EXIT_COMMANDS:
            print("\n记录已保存，再见。")
            return 0

        if name in HELP_COMMANDS or raw == "":
            print("\n输入 1 手动录入、2 批量导入、3 背诵、/exit 退出。")
            continue

        if raw == "1":
            manual_input(library, library_path)
        elif raw == "2":
            target = prompt(f"清单路径（直接回车用 {config.WORDLIST_PATH}）：")
            if target is None:
                print("\n[提示] 输入已结束，退出。")
                return 0
            file_path = Path(target).expanduser() if target else config.WORDLIST_PATH
            import_from_file(library, file_path, library_path)
        elif raw == "3":
            review_mode(library, library_path)
        else:
            print(f"\n[提示] 没有这个选项：{raw}。")


# --------------------------------------------------------------------------
# 入口
# --------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    """输入：无。输出：argparse 解析器。作用：定义并说明命令行参数。"""
    parser = argparse.ArgumentParser(
        prog="main.py",
        description="AI 单词卡片生成与背诵助手（题目五）：用本地 Ollama 模型生成单词卡片。",
        epilog="示例：py main.py --file 我的单词.txt",
    )
    parser.add_argument(
        "--file",
        metavar="PATH",
        help="直接导入指定 txt 清单（每行一个单词），导入完成后退出，不进入菜单。",
    )
    parser.add_argument(
        "--data",
        metavar="DIR",
        help=f"指定数据目录，词库为其下的 words.json（默认 {config.DATA_DIR}）。",
    )
    return parser


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """输入：命令行参数列表（可省）。输出：解析结果。作用：把开关变成可用的属性。"""
    return build_parser().parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """输入：命令行参数（可省）。输出：进程退出码。
    作用：串起“解析参数 → 载入词库 → 导入或进菜单”。
    """
    args = parse_args(argv)

    library_path = Path(args.data) / "words.json" if args.data else config.LIBRARY_PATH

    library = load_or_recover(library_path)
    if library is None:
        print("[错误] 词库无法载入，程序退出。")
        return 1

    if args.file:
        stats = import_from_file(library, Path(args.file), library_path)
        return 0 if stats["failed"] == 0 else 2

    return menu_loop(library, library_path)


if __name__ == "__main__":
    sys.exit(main())
