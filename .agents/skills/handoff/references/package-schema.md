# 任务交接包结构规范 1.0

交接包是 ZIP 文件或目录，路径使用 UTF-8 编码和 POSIX 分隔符。必须包含 `manifest.json` 和 `checksums.sha256`。其余每个文件均列入 `manifest.files` 和校验值文件；这两个元数据文件不列入文件清单，以避免校验值循环依赖。

```text
task-handoff-package/
├── START_HERE.md
├── handoff.md
├── manifest.json
├── checksums.sha256
├── changes/
│   ├── staged.patch
│   ├── unstaged.patch
│   └── files/<project-relative-final-file>
├── source/<project-relative-file>       # 可选的源码快照
└── artifacts/<file>                     # 可选的显式产物
```

顶层清单包含以下字段：

| 字段 | 类型 | 含义 |
|---|---|---|
| `schema_version` | 字符串 | 协议版本，当前为 `1.0`。 |
| `task_id` | 字符串 | 此次导出任务的稳定标识符。 |
| `checkpoint_id` | 字符串 | 此次导出检查点的标识符。 |
| `created_at` | ISO 时间戳 | 以 UTC 表示的导出时间。 |
| `source_agent` | 字符串 | 导出时提供的人员或 agent 标签。 |
| `title` | 字符串 | 简短的任务标题。 |
| `context_coverage` | `full`, `partial`, `unknown` | 导出方能够访问的会话覆盖程度。 |
| `mode` | `light`, `workspace`, `offline` | 可恢复的内容。 |
| `repository` | 对象 | 包含 `kind`、`head`、`branch` 和 `head_available_from_remote_refs`；省略远端 URL 和凭证。 |
| `snapshot_included` | 布尔值 | 是否包含 `source/`，以及是否可以在没有基准仓库的情况下恢复。 |
| `scope` | 对象 | 请求的 `include` 路径和经过安全筛选的 `baseline_files`（`path`、Git blob `oid` 和文件 `mode`）。 |
| `files` | 数组 | 载荷文件清单。每条记录包含 `path`、`sha256` 和 `size`。 |
| `changes` | 数组 | 相对于记录的 HEAD 的最终工作区改动。写入记录包含 `path`、`operation: write` 和 `payload`；删除记录包含 `path` 和 `operation: delete`。 |
| `excluded` | 数组 | 被省略的路径及不含敏感信息的原因，例如凭证文件名、链接、生成目录或范围排除。 |
| `limitations` | 数组 | 接收方在继续之前必须了解的限制条件。 |

`changes/files/<path>` 是所有本地编辑完成后的最终文件内容。暂存和未暂存补丁是导出时 Git 状态的证据；不会自动应用这些补丁，因为应用它们可能执行仓库行为，或与无关工作发生冲突。

`workspace` 包包含经过安全筛选的 HEAD 基准引用。如果本地已知的远端跟踪引用不包含该 HEAD，导出方会自动附带快照，以免未发布提交在传输中丢失。`offline` 包始终包含快照。恢复不含快照的包时，必须提供 `--base-root`，且其 `HEAD` 与 `repository.head` 完全一致；基准工作区通过 Git 读取，绝不修改。

包内所有路径均为相对路径，不得包含 `..`、空路径段、反斜杠、盘符、绝对路径前缀、Windows 保留名称、仅大小写不同的重复路径或链接。单个文件大小上限为 20 MiB，包解压后的总大小上限为 512 MiB。导出方排除凭证或配置名称、私钥扩展名、agent 存储、依赖/构建/缓存目录、日志和本地数据库。它还会扫描所含内容中的少量高可信度密钥模式，且不打印匹配值。这是一项纵深防御检查，不能识别所有秘密。

接收方必须先校验清单和校验值，再读取载荷；恢复到新目录或空目录，核对所需工具和项目指令，并执行当前验证。任何包操作都不会恢复 `.git`、Git 索引、提交、登录态、进程、agent 会话历史或模型内部状态。
