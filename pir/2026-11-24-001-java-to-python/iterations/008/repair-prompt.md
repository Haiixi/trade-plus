Prompt status: READY

# 第 8 轮实施提示词 · 从一条行情请求到一条策略信号

任务 `2026-11-24-001-java-to-python`，规划来源 PIR，无 ACP。任务根是当前 TradePulse 仓库，批次为 `pir/2026-11-24-001-java-to-python/`。全批次目标是由 Python 接管公共 8080，使现有客户端、数据库、令牌及独立 worker 可继续工作，最终在隔离环境演练接管与回切。本轮解决第 7 轮首项 P1。交付条件是从新公共服务的真实 HTTP 入口提交固定 5m 行情，独立策略进程据此生成可查的一条信号。对应原方案第 3 步及 AC-3、AC-4、AC-5 的部分验收。

## 工作区与范围

先读项目适用规则、批次的 `plan.md`、首次提示词、`iterations/007/review-report.md` 和 `state.yaml`。初次领取时状态是第 8 轮 `ITERATING / CHANGES_REQUESTED`。原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，本轮预期 HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`，分支 `codex/java-to-python-migration`。用 `git status --short` 与 `workspace.current_dirty_files` 对照第 4–7 轮积累的 40 个业务、测试、部署及文档路径。原有未跟踪目录 `.zcode/`、`runtime/python/tradepulse_runtime/quant/` 有独立归属。已有实施和评审留档。若从本轮检查点接续，以检查点和状态中记录的修改一起核对。

本轮预期写 `runtime/python/tradepulse_runtime/public_api/`、`runtime/python/tests/` 和批次 `iterations/008/`、`state.yaml`。原批次还允许因本迁移确有需要而更新 `runtime/python/pyproject.toml`、`runtime/python/Dockerfile`、`docker-compose.yml`、`deploy/`、`README.md`、`docs/operations/` 及 `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql`。Java 源码、历史 SQL、POM、既有 Python worker/8091 实现、Web/UI、规格草案、其他批次和敏感配置都在范围外。保留已有修改，生产单元、部署库和在用端口保持原运行状态，不提交或推送。

## 本轮必达

1. **同一输入得到相同业务结果。** 以 Java 的 `marketdata/ingest/CryptoIngestController.java`、`CryptoIngestService.java`、通知发布器和现有采集器为参照，实现 `POST /internal/v1/marketdata/crypto/candles`。在两份等价、当次创建的临时数据库中，用合法临时签名向 Java 和 Python 分别提交同一份已收盘的固定 5m 样本。选择该接口支持的品种，准备足够的历史 bar 和 ACTIVE 策略使样本确定产生信号。通过 HTTP 与独立 SQL 连接核对状态码、业务响应、检查点和受影响的 K 线数值。保留该接口已有的验证、幂等与适用的聚合副作用；按真实覆盖更新契约清单。
2. **独立进程实际收到提交后的行情。** 用项目入口启动隔离的 Python 公共服务和 `tradepulse-strategy-runner`。runner 使用指向该临时库的受限角色。在发请求前确认 runner 与观察连接都已经 LISTEN，在测试窗口排除定时扫描的影响。观察者记录该 bar 的 `candle_updated` 原始载荷与提交后可见的行；核对 runner 收到对应事件、写入当前策略/标的/周期开盘时刻的唯一信号。独立验证命令应能由 reviewer 从新临时库复跑。以新 nonce 重发相同批次，按 Java 语义核对响应及行情、通知、信号的数量。
3. **失败不会留下半笔结果。** 对该入口的错误签名、已用 nonce 等返回与 Java 对照。安排一次可确定发生回滚的写入失败，验证该事务没有新增行情、提交事件或信号。每个反例使用可识别的基准行和已建立的观察连接，记录输入、预期、实得与退出状态。

本机已确认是 Ubuntu 服务器，提供 PG16 工具、JDK 25、原 Java JAR 和 Python 虚拟环境。可从一次性 PG16 集群、V1–V28 原始迁移和随机回环端口起步。所有写入、包括测试清理，只针对本次创建的实例。线上 8091 和常驻 worker 的存在不足以充当本轮采样。该交付可用本地 PG16 和新起进程完成。PG17 容器与 Maven/Testcontainers 属后续环境矩阵。

## 其余验收与已知问题

保留原方案 AC-1 全部 HTTP 与 React、AC-2 完整存量身份及密文、AC-3 全部迁移与四种事务通知、AC-4 两套行情协议/聚合/重算、AC-5 完整计算与交易、AC-6 WS/SSE/MCP、AC-7 接管与回切。第 7 轮独验已有 29/100 映射、临时 PG16 迁移、受限角色写信号和双向 JWT/AES；第 5 轮历史升级样本归档有效。阶段验收后仍须依次完成行情读、推送及其余原定工作。

第 7 轮 P1 迁移前 schema 校验及测试目标隔离仍需专门修复与独验，分别在依赖该迁移入口或对既有数据库运行写测试前解决。P2 的 UUID 绑定及确定性双注销交错待复核。上述问题都保留在第 7 轮报告，本轮仅将行情链及其所需验证列为必达。后续发版验收继续追踪全部原始标准。

## 自验与交接

命令须能在新建的隔离实例复跑，记录启动入口、合成输入、HTTP、通知、SQL、独立 runner 输出和退出码。运行受影响的测试及 `runtime/python` 下的 `.venv/bin/python -m pytest -qs tests/compat`。在 `iterations/008/implementation-report.md` 逐项写上面三个必达条件的预期、实得、命令与相对证据路径，将脱敏证据存入 `iterations/008/evidence/`。记录分支/HEAD、文件归属、改动、偏离、历史证据和仍待完成的批次验收。

可修复的失败或缺失在第 8 轮继续修复、复验。需要中断时保存 PARTIAL 和具体下一步，状态 `IMPLEMENTING / IMPLEMENTING`。外部依赖经本机核实确实阻止剩余必达项时，记录解除条件，使用 `IMPLEMENTING / BLOCKED` 并在恢复后续做。三个必达条件均有通过证据才写 COMPLETED，更新实施报告路径至 `READY_FOR_REVIEW / IMPLEMENTING`，交独立评审。reviewer 可对本轮给出 ROUND_ACCEPTED，批次发版批准仍需 AC-1 至 AC-7 全部通过。
