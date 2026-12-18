# AI 单词卡片生成与背诵助手

用本机 Ollama 里的小模型，把一个单词变成一张「音标 / 释义 / 例句 / 用法提醒」四件套卡片，
存进本地 JSON 词库，再随机抽卡背诵、标记已掌握。**纯命令行，数据全部留在自己电脑上。**

> 2026 年秋季《高级语言程序设计 B》大作业 · 题目五

---

## 一、项目名称与简介

- **项目名称**：AI 单词卡片生成与背诵助手（`python-wordcard`）
- **一句话简介**：输入单词或导入 txt 清单，调用**本地** Ollama 模型（`qwen2.5:1.5b`）生成结构化单词卡片，
  存入 JSON 词库，并支持随机抽卡背诵与掌握标记。
- **解决的痛点**：手抄单词卡片费时间；在线词典要联网、要登录、有广告；把背单词这件事做成
  「生成—入库—抽背—标记」的闭环，全程离线、可重复跑。

## 二、功能列表

题目五「必做功能」逐条对照（全部已完成）：

| # | 要求 | 状态 | 对应实现 |
|---|------|:----:|----------|
| 1 | 两种录入方式：控制台手动输入；读取 txt 清单（每行一个） | ✅ 已完成 | `main.manual_input()`、`main.read_word_file()`、`main.import_from_file()`；也可 `py main.py --file 清单.txt` 一次性导入 |
| 2 | 调用本地模型，按固定格式返回：单词、音标、释义、例句、用法提醒 | ✅ 已完成 | `llm_client.SYSTEM_PROMPT` 规定四行固定标签；`build_messages()` → `chat()` → `parse_card()` |
| 3 | 卡片存本地 JSON 词库，重复单词不重复添加（给出提示） | ✅ 已完成 | `storage.load_library()` / `save_library()`（原子写）/ `add_card()`；按 `strip().lower()` 判重 |
| 4 | 背诵模式：未掌握卡片中随机抽取，正面先显示单词、反面显示释义与例句 | ✅ 已完成 | `main.review_mode()`（`random.choice`）、`show_card_front()`、`show_card_back()` |
| 5 | 交互指令 `/know` `/next` `/reset` `/exit` | ✅ 已完成 | `review_mode()` 内指令分发；`clear_mastered()` 统一处理 `/reset`；`/know` 立即写盘 |
| 6 | 覆盖五类异常，另加「清单只有空行」「模型返回缺字段」 | ✅ 已完成 | 见第六节异常表（E1–E5、X1、X2，另含 4 类边界情况） |

题目「实现要点」的落点：

- `random.choice` 抽卡；空词库、全部已掌握都有提示，不会崩；
- 词库结构 `{"words": [...]}`，每条是字典，字段 `word / phonetic / meaning / example / tip / mastered`；
- 掌握标记用布尔字段 `mastered`，`/know` 后**立即**写回文件（`storage.set_mastered()` 内部调 `save_library()`）；
- 提示词固定字段名，解析按行首标签提取；缺字段抛 `BadResponse`，**不塞空字符串**；
- 模型偶发缺字段时自动重试 1 次（`config.LLM_RETRY_TIMES`），仍失败才报错，批量导入不中断。

额外做的（题目没要求，但让程序更好用）：

- `--file 清单.txt` 直接导入后退出；`--data 目录` 换数据目录（自测时用，不污染正式词库）；
- 词库文件损坏时自动备份成 `words.json.bak-时间戳` 再重建，程序不退出；
- 超时时间可用环境变量 `WORDCARD_TIMEOUT` 临时覆盖，方便做超时自测。

## 三、环境要求

| 项目 | 版本 | 说明 |
|------|------|------|
| 操作系统 | Windows 10/11 | 本机实测 Windows，PowerShell 下运行 |
| Python | 3.10 及以上 | 本机实测 **3.14.7**，用 `py` 启动器启动 |
| 第三方库 | `requests >= 2.31` | 本机实测 2.34.2，其余模块均为标准库 |
| Ollama | 0.40 及以上 | 本机实测 **0.40.21** |
| 模型 | `qwen2.5:1.5b` | 约 1 GB，Q4_K_M 量化 |

拉取模型：

```powershell
ollama pull qwen2.5:1.5b
ollama list                     # 确认列表里出现 qwen2.5:1.5b
```

> 模型名必须与 `ollama list` 显示的一致。若要换模型，只改 `config.py` 里的 `MODEL_NAME`。

## 四、安装与运行

```powershell
# 1. 安装依赖（只有 requests 一个第三方库）
py -m pip install -r requirements.txt

# 2. 启动本地模型服务（保持这个窗口开着，不要关）
ollama serve

# 3. 另开一个窗口，在项目目录运行
py main.py
```

其它入口：

```powershell
py main.py --file samples\words.txt     # 直接导入清单，导完退出
py main.py --data D:\temp\wc            # 换数据目录
```

### 4.1 真实示例输出

启动后的主菜单：

```
词库文件：D:\dsh\python-wordcard\data\words.json（0 条）
============================================
 AI 单词卡片助手（本地模型：qwen2.5:1.5b）
============================================
  1. 手动录入单词
  2. 从 txt 清单批量导入
  3. 背诵模式（抽卡背诵）
  /exit  或  0  退出
--------------------------------------------
请选择：
```

手动录入（真实输出，单词 `comment`）：

```
--- 手动录入（直接回车返回菜单）---
单词：comment
  正在请求本地模型生成卡片……
  [完成] 已添加「comment」
      音标：/ˈkɒm.ənt/
      释义：评论，评论文章
      例句：He wrote a comment on the article. 他写了一篇对这篇文章的评论
      提醒：通常用于对某事发表看法或意见
继续录入？(y/N)：
```

批量导入 `samples\words.txt`（15 词）：

```
--- 开始导入：samples\words.txt
    待处理 15 个单词，空行 0 行

  [1/15] abandon -> 已添加「abandon」
  ...
  [15/15] concentrate -> 已添加「concentrate」

--- 导入完成
    总行数：15
    成功：15    跳过空行：0    重复：0    失败：0
    词库现有 15 条
```

背诵模式（正面只给单词，回车才翻面）：

```
--- 背诵模式（词库共 15 条，已掌握 0 条）---
指令说明：
  回车      翻开当前卡片，看音标、释义与例句
  /know     标记当前单词为「已掌握」，并立即写回词库
  /next     换一张卡片（不标记）
  /reset    清空全部「已掌握」标记
  /exit     退出背诵模式，回到主菜单

----------------------------------------------
  单词：comment
  按回车翻面 · /know 已掌握 · /next 换一张 · /reset 清空标记 · /exit 退出
----------------------------------------------
指令（回车翻面）：  音标：/ˈkɒm.ənt/
  释义：评论，评论文章
  例句：He wrote a comment on the article. 他写了一篇对这篇文章的评论
  提醒：通常用于对某事发表看法或意见
指令（回车翻面）：  「comment」已标记为已掌握
  进度：已掌握 1/15
指令（回车翻面）：/exit

已退出背诵模式（当前进度：已掌握 1/15）。
```

> 说明：以上为 `qwen2.5:1.5b` 的真实输出。小模型的音标和「提醒」质量不稳定
> （例如 `advantage` 的音标会错），这是模型能力问题，程序本身不修改模型输出，详见第八节。

## 五、目录说明

```
python-wordcard/
├── main.py           # 入口：菜单、手动录入、清单导入、背诵模式、指令分发
├── config.py         # 模型名、服务地址、超时、路径、字段名与占位语
├── llm_client.py     # 提示词、HTTP 请求、四行解析、异常体系
├── storage.py        # 词库 JSON 读写（原子写）、去重、掌握标记、损坏备份
├── samples/
│   └── words.txt     # 样例单词清单（每行一个，15 词）
├── requirements.txt  # Python 依赖：requests
├── README.md         # 本文件
└── .gitignore        # 排除 data/、__pycache__、虚拟环境等
```

| 文件 | 作用 | 关键函数 |
|------|------|----------|
| `main.py` | 交互与流程调度 | `menu_loop()`、`manual_input()`、`import_from_file()`、`review_mode()`、`generate_and_store()` |
| `config.py` | 全部可调参数 | `CHAT_URL`、`MODEL_NAME`、`TIMEOUT_SECONDS`、`LIBRARY_PATH`、`CARD_REQUIRED_LABELS` |
| `llm_client.py` | 唯一访问网络的地方 | `build_messages()`、`chat()`、`parse_card()`、`generate_card()` |
| `storage.py` | 词库持久化 | `load_library()`、`save_library()`、`add_card()`、`set_mastered()`、`reset_mastered()`、`list_unmastered()` |

`data/` 由程序首次运行时自动创建，存放 `words.json`，已被 `.gitignore` 排除，不进仓库。

## 六、异常处理说明

| 编号 | 场景 | 触发方式 | 程序提示 | 代码位置 |
|------|------|----------|----------|----------|
| E1 | 模型服务未启动 | 关掉 Ollama 后录入 | 「本地模型服务没有响应。请先另开一个窗口运行 ollama serve，确认 ollama list 里能看到模型后再试。」 | `llm_client.chat()` 捕 `ConnectionError`；`main.format_llm_error()` |
| E2 | 请求超时 | `$env:WORDCARD_TIMEOUT="1"` | 「模型太久没有回复（超时）。可以稍等再试，或在 config.py 里调大 TIMEOUT_SECONDS。」 | `chat()` 捕 `ConnectTimeout` / `ReadTimeout` |
| E3 | 空输入 | 菜单/录入处直接回车 | 菜单给用法提示；录入模式提示「输入为空，已返回菜单。」 | `menu_loop()`、`manual_input()`、`review_mode()` |
| E4 | 词库 JSON 损坏 | 手改 `data/words.json` 破坏格式 | 「词库文件不是合法 JSON（第 1 行第 12 列：Expecting value），已备份为 words.json.bak-时间戳；下次启动将重建空词库。」 | `storage.load_library()` → `LibraryCorruptError`；`main.load_or_recover()` |
| E5 | 保存失败 | `attrib +R data\words.json` 后 `/know` | 「标记没有保存：保存词库失败：…（拒绝访问。）」，且内存被回滚、退出进度仍为 0/1 | `storage.save_library()` → `SaveError`；`set_mastered()` 写盘失败时回滚 |
| X1 | 清单只有空行 | 导入只含空行的 txt | 「清单里没有有效单词（空行 N 行）」+ 与正常导入一致的统计行 | `main.import_from_file()` |
| X2 | 模型返回缺字段 | 模型漏字段或答「未知」 | 自动重试 1 次；仍失败提示「模型返回缺少字段：提醒（已自动重试 1 次仍失败）」，该条记失败、批量继续 | `llm_client.parse_card()` → `BadResponse`；`main.generate_and_store()` |
| B1 | 清单文件不存在 | `--file 不存在.txt` | 「找不到清单文件：…」，退出码 2 | `import_from_file()` |
| B2 | 清单编码认不出 | 非 UTF-8/GBK 文本 | 「清单编码无法识别（既不是 UTF-8 也不是 GBK）：…」 | `read_word_file()` |
| B3 | 模型名写错 | 改坏 `MODEL_NAME` | 「模型服务返回异常状态码 404。常见原因是 config.py 里的 MODEL_NAME 与本机 ollama list 不一致。」 | `chat()` → `HTTPError` |
| B4 | 响应不是合法 JSON / 缺 choices / 空内容 | 服务返回异常 | 「模型服务返回的不是合法 JSON」等具体提示 | `chat()` → `BadResponse` |

所有异常在命令行给出**可读中文提示**，不打印 traceback，也不退出程序（词库损坏时自动备份重建）。

## 七、自测记录

10 项自测，照着跑即可（每项截一张图放进报告）：

| # | 场景 | 操作 | 预期结果 | 实际结果 | 通过 |
|---|------|------|----------|----------|------|
| 1 | 关 Ollama | 用未监听端口模拟服务未启动后录入 | 可读提示 + 回菜单，无 traceback | 提示「本地模型服务没有响应……」，可继续操作 | ✅ |
| 2 | 请求超时 | `$env:WORDCARD_TIMEOUT="0.01"; py main.py` 录入一词 | 提示超时，程序继续 | 提示「模型太久没有回复（超时）……」，程序不退出 | ✅ |
| 3 | 空输入 | 菜单直接回车；录入处直接回车 | 菜单给用法；录入提示空并返回 | 菜单给用法；提示「输入为空，已返回菜单。」 | ✅ |
| 4 | 错误路径 | `py main.py --file 不存在的文件.txt` | 提示找不到清单，退出码 2 | 提示找不到清单文件，退出码 2 | ✅ |
| 5 | JSON 损坏 | 把 `data\words.json` 改成 `{"words": [` | 备份 + 提示 + 重建空库 | 备份为 `words.json.bak-时间戳`，提示后重建空库 | ✅ |
| 6 | 空清单 | 导入只有空行的 txt | 提示无有效单词，统计空行数 | 提示空行 4 行，成功 0，失败 0 | ✅ |
| 7 | 模型缺字段 | mock 响应缺「提醒」字段 | 自动重试 1 次，仍失败则报缺字段 | 重试 1 次后报「模型返回缺少字段：提醒」；重试成功时正常添加 | ✅ |
| 8 | 重复词 | 录 `apple` 后再录 `Apple` | 「已存在，未重复写入」，词库仍 1 条 | 显示「已存在，未重复写入」 | ✅ |
| 9 | 全部掌握 | 全部 `/know` 后按 `/next` | 提示已全部掌握，不崩 | 提示没有可背诵的卡片，`/next` 换不出新卡 | ✅ |
| 10 | 重启保留 | `/know` 后 `/exit`，重新进入 | 标题显示「已掌握 N 条」 | 显示「已掌握 1 条」 | ✅ |

命令速查：

```powershell
# 1 关 Ollama：先从托盘退出 Ollama，再
py main.py                                  # 选 1，输入 abandon

# 2 超时（测完执行 $env:WORDCARD_TIMEOUT=""）
$env:WORDCARD_TIMEOUT="1"; py main.py

# 3 空输入
py main.py                                  # 菜单直接回车；选 1 后直接回车

# 4 错误路径
py main.py --file 不存在的文件.txt

# 5 JSON 损坏
Set-Content -Encoding UTF8 data\words.json '{"words": ['
py main.py

# 6 空清单
New-Item -ItemType Directory -Force D:\temp | Out-Null
"`n`n `n" | Set-Content -Encoding UTF8 D:\temp\blank.txt
py main.py --file D:\temp\blank.txt --data D:\temp\w1

# 7 模型缺字段 / 自动重试
py main.py --file samples\words.txt --data D:\temp\w2

# 8 重复词
py main.py --data D:\temp\w3                # 选 1，先录 apple，再录 Apple

# 9 全部掌握后 /next
py main.py --data D:\temp\w3                # 选 3，全部 /know 后按 /next

# 10 重启后标记保留
py main.py --data D:\temp\w3                # 选 3，看标题「已掌握 N 条」
```

## 八、AI 使用说明

开发过程使用 DeepSeek 编码助手做需求拆解、模块设计、代码草稿与逐轮代码审查，
本机 Ollama 中的 `qwen2.5:1.5b` 只是程序运行时调用的模型，不是开发助手。
逐条需求、AI 输出与我的采纳修改记录见报告第五节，主要过程如下：

1. 需求拆解阶段，AI 指出原设计 5 处会在验收时出问题（异常名额重复、落盘时机、空库 `/next`、判重口径、清单路径来源），
   我逐条确认后定下五类异常（E1–E5）、`--file`/`--data` 参数等决策。
2. 按 P0–P6 分阶段生成骨架、存储层、模型层、录入与导入、背诵模式、审查收口；
   每阶段都实际运行自测，发现问题就回改，不直接照抄 AI 输出。
3. 我参与修好的 AI 代码问题（细节见报告第五节）：
   - 模型输出 `**音标**：/…/` 时行首正则匹配失败：先剥掉 Markdown 包裹符再匹配行首标签；
   - 模型答「未知」被当作有效内容入库：统一按缺字段处理并自动重试 1 次；
   - `/reset` 在「全部掌握」界面没有二次确认、把下一行的 `y` 当成指令：两处共用 `clear_mastered()`，先 `(y/N)` 再写盘；
   - 保存失败时内存里的 `mastered` 已被改写、退出进度与磁盘不一致：在 `set_mastered`/`reset_mastered`/`add_card` 里失败回滚内存。
4. 取舍：不采用 AI 建议的云端 API 方案，因为题目要求本地模型且验收要测「关掉服务」；
   开发日志 `docs/DEVLOG.md` 仅本地保留，不进仓库。

## 九、作者与完成日期

- 作者：陈天佑（学号：26029100030，行政班级：260027）
- 完成日期：2026-12-21
- 仓库地址：
  - Gitee：https://gitee.com/chenwuren/python-wordcard
  - GitHub：https://github.com/sheiren123/sheiren123_python_final-project
  - 以上均为公开仓库，未登录可直接打开
- 运行环境：Windows 11 + Python 3.14.7 + Ollama 0.40.21 + qwen2.5:1.5b
