# 研究思想库 · Research Ideas

[中文](#chinese) · [English](#english)

<a name="chinese"></a>
## 中文

### 跨平台科研记录与增量核对

- 用 `capture_chat` 记录逐字原话，用 `capture_research_progress` 另存 AI 推导或阶段结果。后者必填 platform、title、content，可附 user_quote、evidence 和 next_steps。支持 ChatGPT Chat、ChatGPT Work、DeepSeek Harness 和 Codex。客户端需主动调用。只读模式禁用这两个写入工具。
- 在本地运行 `python3 -B export_delta.py old.zip new.zip`，按会话、发言角色、消息 ID 和文本指纹比较官方导出的当前分支。输出只含待核读的会话 ID 与计数，不写库。请将输出保密。删除的消息、其他分支和附件不在比较范围。核读后再选取有价值的摘录入库。
- 飞书笔记迁入 Zotero 后，可用 `python3 -B zotero_migration_aliases.py imports.jsonl --dry-run` 验证导入记录。每行提供 key、token 和导入时的 note_sha256。核对后用 --sync 替代 --dry-run 注册并同步。仅当原件已索引且副本未改动时跳过重复索引。


在本机整理研究假设、推导、未解决问题和阅读笔记。每条思想可以保留来源段落、归属、验证状态和修订历史。Web 界面包含中文全文检索、LaTeX 公式检索、思想列表、关系图和时间线。语义检索可选用本机 Ollama 和 BGE-M3。

## 专题综述与 MCP

先索引自己的资料，再运行 `python3 -B maintenance.py review`，随后打开网页的「专题综述」。生成正文需安装 Ollama，并拉取 `answers.py` 中配置的模型。可通过 `RESEARCH_IDEAS_TOPIC_RULES` 指向一个 JSON 文件，自定义主题名称和对应的正则表达式。网页公式在本机渲染。

运行 `python3 -B cloud_mcp.py --read-only` 可接入支持 stdio 的 MCP 客户端，提供检索、来源定位和专题综述读取。省略 `--read-only` 可同时收录用户原话。远端客户端需要自行配置带鉴权的传输。下载后从空库开始，导入你自己的资料。

## 启动

需要 Python 3.9+ 和支持 FTS5 trigram 分词的 SQLite。本机后台同步和 PDF/OCR 增强适用于 macOS。

```sh
export RESEARCH_IDEAS_ROOT="$HOME/Research Ideas Sources"
export RESEARCH_IDEAS_STATE="$HOME/.local/share/research-ideas"
mkdir -p "$RESEARCH_IDEAS_ROOT"
python3 -B web.py
```

访问 [http://127.0.0.1:8767](http://127.0.0.1:8767)。将你选择的资料放入来源目录后运行 `python3 -B maintenance.py sync files`。也可以通过 `RESEARCH_IDEAS_RESEARCH_PATHS` 和 `RESEARCH_IDEAS_COURSE_PATHS` 指定目录，多个路径以平台路径分隔符隔开。

- **全文和语义检索**：全文开箱可用。语义检索先运行 `ollama pull bge-m3`，然后运行 `python3 -B maintenance.py vectors 100`。
- **Zotero**：开启本地 API 后，运行 `python3 -B maintenance.py sync zotero`。可选的 PDF/OCR 帮助程序分别用 `swiftc pdf.swift -o pdftext` 和 `swiftc vision.swift -o vision-ocr` 构建。
- **飞书**：手动导出放入状态目录的 `imports/feishu/`。实时同步可使用自己授权的飞书 CLI，通过 `RESEARCH_IDEAS_FEISHU_CLI`、`RESEARCH_IDEAS_FEISHU_PROFILE`、`RESEARCH_IDEAS_FEISHU_HOST` 指定参数。
- **学术聊天**：将选中的导出文件放入状态目录的 `imports/chatgpt/`，或调用 `capture_chat.py` 从标准输入提交 JSON，至少含 `title` 和 `quote`。只导入你想收录的记录。
- **备份**：`python3 -B maintenance.py backup` 生成并校验 SQLite 副本。使用 `RESEARCH_IDEAS_PORTABLE` 指向你自己的同步目录可管理可移植快照和历史备份。数据库和备份可能含原始材料，应当与源码分别存放。

本仓库包含应用源码。初次启动使用空数据库。检索、来源定位和备份应在你自己的设备和授权范围内使用。

### 研究工作台

首页提供快速记录和研究雷达。原话与后续分析分栏保存。专题抽取会过滤模板与管理日志，原索引不变。可用 `RESEARCH_IDEAS_TOPIC_RULES` 指向私有的主题正则表。资料规划使用 `python3 research_corpus.py --help`。使用独立数据目录，首次启动服务后运行下列命令生成雷达文件。

空白配置使用虚构的样本量过滤器。要自定义主题，请在本地 JSON 文件中提供 `projects` 数组。每项包含 `id`、`title`、`scope`、`anchors` 和 `mechanisms`，后两项为可信的正则表达式数组。

```sh
printf '{}\n' > "$RESEARCH_IDEAS_STATE/demo-seed.json"
python3 research_radar.py --db "$RESEARCH_IDEAS_STATE/research.sqlite3" \
  --seed "$RESEARCH_IDEAS_STATE/demo-seed.json" \
  --output "$RESEARCH_IDEAS_STATE/research-radar.json"
python3 -m unittest test_workbench
```

`bridge_delta.py` 为 Dot 适配器提供离线分块传输。测试展示基线创建、增量发布与恢复。仅传入已关闭的专用快照目录，目录内的所有文件均可能被收录。分块经过压缩但未加密，可能包含完整记录。请保护两端的存储。本仓库不提供账号、托管传输或定时导出。

---

<a name="english"></a>
## English

Use capture_chat for exact user quotes and capture_research_progress for separately attributed milestones. Both require a write-enabled client. Run `python3 -B export_delta.py old.zip new.zip` locally to identify new or edited messages on active branches. The private output contains session IDs and counts. Review candidates before saving excerpts. Registered Zotero migration aliases suppress duplicate indexing only while an indexed original exists and the imported note is unchanged.


For `capture_research_progress`, supply `platform`, `title` and `content`. Optional fields are `user_quote`, `evidence` and `next_steps`. Export comparisons exclude attachments, other branches and deleted messages. Check migration mappings with `python3 -B zotero_migration_aliases.py imports.jsonl --dry-run`. Each line contains `key`, `token` and `note_sha256`. Replace `--dry-run` with `--sync` after review.

A local workspace for research hypotheses, derivations, open questions, and reading notes. Ideas retain source excerpts, attribution, verification status, and revision history. The web interface offers Chinese full-text search, LaTeX formula search, a list, a relationship graph, and a timeline. Semantic search can use local Ollama with BGE-M3.

### Topic reviews and MCP

Index your own material, run `python3 -B maintenance.py review`, then open the Topic Reviews page. Generating review text requires Ollama and the model configured in `answers.py`. Set `RESEARCH_IDEAS_TOPIC_RULES` to an optional JSON file mapping topic names to regular expressions. Formulas are rendered locally.

Use `python3 -B cloud_mcp.py --read-only` in an MCP client that supports stdio to search, read sources, and browse topic reviews. Omit `--read-only` to enable capture of user excerpts. A remote client needs a separately configured authenticated transport. The application starts with an empty database.

### Run locally

Requires Python 3.9+ and SQLite with the FTS5 trigram tokenizer. Background sync and the optional PDF/OCR helpers are designed for macOS.

```sh
export RESEARCH_IDEAS_ROOT="$HOME/Research Ideas Sources"
export RESEARCH_IDEAS_STATE="$HOME/.local/share/research-ideas"
mkdir -p "$RESEARCH_IDEAS_ROOT"
python3 -B web.py
```

Open [http://127.0.0.1:8767](http://127.0.0.1:8767). Put selected material in the source directory and run `python3 -B maintenance.py sync files`. Additional directories can be configured through `RESEARCH_IDEAS_RESEARCH_PATHS` and `RESEARCH_IDEAS_COURSE_PATHS`, using your platform's path separator.

- **Search:** Full-text search is ready by default. To enable semantic search, run `ollama pull bge-m3`, then `python3 -B maintenance.py vectors 100`.
- **Zotero:** Enable Zotero's local API and run `python3 -B maintenance.py sync zotero`. Build optional helpers with `swiftc pdf.swift -o pdftext` and `swiftc vision.swift -o vision-ocr`.
- **Feishu:** Put manual exports in the state directory's `imports/feishu/`, or use your own authorized CLI via `RESEARCH_IDEAS_FEISHU_CLI`, `RESEARCH_IDEAS_FEISHU_PROFILE`, and `RESEARCH_IDEAS_FEISHU_HOST`.
- **Academic chats:** Place selected exports in `imports/chatgpt/` under the state directory, or provide JSON on stdin to `capture_chat.py` with at least `title` and `quote`. Import only what you intend to keep.
- **Backups:** `python3 -B maintenance.py backup` creates and validates a SQLite copy. Pass your own sync location via `RESEARCH_IDEAS_PORTABLE` for portable snapshots and backup history.

### Research workbench

Quick capture keeps original wording separate from follow-up analysis. Topic extraction filters templates and administrative logs while preserving the original index. Run `python3 research_corpus.py --help` for corpus planning. After the first launch, generate the radar in a separate state directory.

Set `RESEARCH_IDEAS_STATE` via the start instructions above. An empty seed uses a synthetic sample-size filter. To customize, replace it locally with a JSON object containing a `projects` array. Each project takes an id, title, scope, anchors and mechanisms. The last two are arrays of trusted regular expressions.

```sh
printf '{}\n' > "$RESEARCH_IDEAS_STATE/demo-seed.json"
python3 research_radar.py --db "$RESEARCH_IDEAS_STATE/research.sqlite3" \
  --seed "$RESEARCH_IDEAS_STATE/demo-seed.json" \
  --output "$RESEARCH_IDEAS_STATE/research-radar.json"
python3 -m unittest test_workbench
```

`bridge_delta.py` supplies the offline block transfer layer for a Dot adapter. See the synthetic round-trip test for baseline creation, incremental publication and reconstruction. Only pass dedicated, closed snapshot folders. Every file in the snapshot can be included. Keep both ends private and trusted. Blocks are compressed, unencrypted and may contain full records. No account, hosted transport or scheduled export is provisioned.
