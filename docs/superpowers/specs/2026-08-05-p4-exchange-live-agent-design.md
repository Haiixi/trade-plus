# TradePulse P4：实盘交易 + 策略融合 + Agent 设计（修订版）

**Status:** Draft（待评审）  
**Date:** 2026-08-05  
**Related:** [p2-strategy-signals-design](2026-08-05-p2-strategy-signals-design.md)、[p3-backtest-paper-design](2026-08-05-p3-backtest-paper-design.md)、[user-auth-design](2026-08-01-user-auth-design.md)  
**Supersedes:** [2026-08-01-p4-exchange-live-agent（旧计划）](../plans/2026-08-01-p4-exchange-live-agent.md) 的架构部分；[2026-08-01-p4-exchange-live-agent-api](../api/2026-08-01-p4-exchange-live-agent-api.md)（Draft，需按本文档重写）

---

## 0. 修订说明（与旧方案的核心差异）

| 旧方案（2026-08-01） | 本修订版 | 原因 |
| --- | --- | --- |
| 用户 Key 仅 Java 进程解密、Java 签名下单（README §2 既定决策） | **交易执行全部 Python 化**：execution engine 持 Key、ccxt 签名下单；Java 仅在密钥**录入时**加密一次 | 交易生态在 Python（ccxt 覆盖 Binance/OKX 现货+合约）；信号→下单同语言同进程，链路最短 |
| Java `BinanceSignedClient`/`OkxSignedClient` 手写签名 | ccxt（统一现货/合约、内置重试与精度处理） | 自维护两家交易所签名实现是长期负担 |
| LIVE 订单即时同步返回结果 | **异步订单状态机**：意向单落 PG → 执行器认领 → 交易所 → WS 私有频道/轮询收口 | 真实交易所是异步的；状态机显式化才可对账、可恢复 |
| Fusion 由 Java 收集信号后 HTTP 调 Python | fusion 为受信 Python 组件，直读 PG 信号、直写融合信号 | 与 P2/P3 同底座，去除 Java 中转 |

**本修订正式推翻 README §2「用户 Key 仅 Java 签名」「Java 负责下单/风控」两条决策**；安全等价性论证见 §3.2。

---

## 1. Goals

- 用户绑定 Binance/OKX API Key（AES-GCM 加密存 PG），支持 MAINNET/TESTNET；校验并拒绝带提现权限的 Key。
- LIVE 下单：信号驱动（策略/融合 Book）与手动单统一经 execution engine；订单全生命周期可追踪、可对账。
- 策略融合 StrategyBook：同资产线多策略按策略（WEIGHT/PRIORITY/VOTE/…）合并为融合信号，归因 `book_id`。
- Agent 只读面：MCP 工具 + OpenAI/Anthropic 兼容端点，保留在 Java；绝不泄露密钥材料。
- 安全边界：明文 Key 只在 execution engine 进程内存中出现；策略沙箱物理隔离，永远碰不到 Key。

## 2. Non-goals（P4）

- 合约杠杆/保证金/强平的完整管理（P4 仅现货 MARKET 单；合约字段预留）
- 提币、资金划转
- 多账户组合保证金、统一账户模式
- LLM 真实代理（P4 交付协议形态 + 确定性工具路由；接真模型后续）
- 完整风控中心 UI（规则配置先落库，UI 后续）

---

## 3. Architecture

### 3.1 总体链路

```text
信号产生（P2 沙箱 / P4 融合引擎）
   │ INSERT signals + pg_notify('signal_created')
   ▼
┌────────────────────────────────────────────────────────┐
│ execution engine（受信 Python 服务，独立物理机/容器）       │
│                                                        │
│  LISTEN signal_created / order_created                  │
│     │                                                  │
│     ▼                                                  │
│  ┌──────────┐   拒绝→orders REJECTED + reason           │
│  │ 风控层    │   余额/仓位上限/频率/重复信号/单笔限额       │
│  └────┬─────┘                                          │
│       ▼ 通过                                            │
│  ┌──────────┐    ┌──────────────┐                       │
│  │ 路由      │──► │ PAPER（P3 已有）│ 本地撮合              │
│  │ mode     │    └──────────────┘                       │
│  │          │    ┌──────────────┐                       │
│  │          │──► │ LIVE          │ ccxt 签名 → 交易所 REST │
│  └──────────┘    └──────┬───────┘                       │
│                         ▼                              │
│              订单状态机：NEW→SUBMITTED→PARTIALLY_FILLED    │
│                         →FILLED/CANCELLED/REJECTED       │
│              收口：WS 私有频道推送 + 60s 轮询对账          │
│                         │                              │
│                         ▼                              │
│              UPDATE orders / INSERT fills / 更新 positions│
│  环境：交易所 Key（解密后仅存于本进程内存）                  │
│  本机没有任何用户策略代码                                   │
└─────────────────────────┬──────────────────────────────┘
                          │ orders/fills/positions 落 PG
                          ▼
                    Java 只读展示 / Agent 只读查询
```

### 3.2 密钥体系（推翻「仅 Java 签名」后的安全等价性论证）

```text
录入（一次性）：                    使用（每次启动/按需）：
apps/web ──HTTPS──► Java API        execution engine
  接收明文 apiKey/apiSecret           SELECT exchange_secrets
  AES-GCM 加密 ──► exchange_secrets ─► AES-GCM 解密到内存
  （落库后 Java 不再持有明文）          ccxt 签名下单
        ▲                                      ▲
        └──── 同一 master key ──────────────────┘
        tradepulse.secrets.aes-key（Java env）
        TRADEPULSE_SECRETS_AES_KEY（engine env）
        —— 两个进程各自从环境变量读，PG 中只存密文
```

| 攻击面 | 旧方案 | 本修订 | 结论 |
| --- | --- | --- | --- |
| 用户策略代码偷 Key | 不可能（Key 在 Java） | 不可能：沙箱与执行器**物理分离**，沙箱 DB 账号对 `exchange_secrets` 零权限（P2 §4.2 隔离三原则） | **等价** |
| PG 库泄露 | 密文（AES-GCM） | 密文（AES-GCM） | 等价 |
| Java 被入侵 | Key 全丢 | 仅加密能力暴露，无运行时明文 | **更优** |
| 执行器被入侵 | （不存在该组件） | Key 泄露 | 新增面 → 对策：独立主机、最小网络暴露（仅 PG + 交易所出站）、无入站端口、密钥只进内存不写盘 |
| Agent/查询面泄露 | 安全测试覆盖 | 同左（§6 安全测试沿用） | 等价 |

核心逻辑：安全不来自「Key 放在 Java」，而来自「**Key 所在进程与不可信代码所在进程物理隔离**」。旧方案用 Java 进程天然满足这点；本方案用「执行器独立部署 + 沙箱三原则」满足同样的隔离，同时把交易生态换回 Python。

### 3.3 execution engine 内部

```text
execution_engine（Python，asyncio 长驻）
 ├─ Listener：LISTEN signal_created / order_created；30s 兜底扫描 NEW 订单
 ├─ RiskGuard：余额 / 单标的仓位上限 / 账户总仓位上限 / 下单频率 / 信号去重
 │            （规则读 risk_rules 表，按账户可配；缺省保守值）
 ├─ Router：mode=PAPER → PaperBroker（P3）；mode=LIVE → LiveBroker
 ├─ LiveBroker：ccxt.async_support（binance / okx）
 │            · MARKET 现货单；TESTNET/MAINNET 按 connection 配置切 base URL
 │            · clientOrderId 幂等映射（交易所侧去重）
 ├─ StateMachine：orders 状态推进 + fills 落库 + positions 更新（单事务）
 ├─ Tracker：WS 私有频道（listenKey / OKX private）接收 executionReport；
 │          断线重连 + 每 60s REST 全量对账（open orders + balances）
 └─ Secrets：启动时解密全部 ACTIVE connection 的 Key 到内存 dict；不落盘、不出日志
```

**订单状态机**：

```text
NEW ──engine 认领──► SUBMITTED ──交易所回报──► PARTIALLY_FILLED ─► FILLED
  │                    │
  │风控拒绝             │交易所拒绝/异常
  ▼                    ▼
REJECTED           REJECTED（reject_reason 记录交易所原始错误）
任意非终态 ──用户撤单──► CANCELLED
```

**对账**：Tracker 每 60s 拉取交易所 open orders 与本地非终态订单比对；交易所已成/已撤而本地未更新的 → 推进状态并补 fills；本地 SUBMITTED 但交易所查无此单 → 标记 `REJECTED(lost)` 并告警日志。PAPER 单不经过对账。

### 3.4 信号→LIVE 的订阅关系

- 策略/Book 增加 `execution` 配置：`mode=OFF|PAPER|LIVE`、`account_id`、`qty_rule`（固定数量或按 strength 比例，P4 先支持固定数量）。
- 信号落库后，engine 只对**配置了 execution 且 mode≠OFF** 的策略/Book 生成意向单；其余信号仅记录，不产生订单。
- 幂等：意向单 `client_order_id = hash(strategy_or_book_id, bar_time, side)`——同一信号重复消费不会重复下单。

### 3.5 策略融合（StrategyBook）

```text
strategy_books（Java CRUD）
   │ 成员策略各自在 P2 沙箱跑 → signals（book_id=NULL）
   ▼
fusion engine（受信 Python，可与 execution engine 同进程不同协程起步）
   · LISTEN signal_created：收集该 Book 成员在**同一 bar_time** 的最新信号
   · 按 fusion_policy 合并 → 融合信号 INSERT signals(book_id=..., strategy_id=NULL)
   · 策略：WEIGHT / PRIORITY / VOTE / SAME_DIRECTION_SUM / CONFLICT_DROP
   ▼
融合信号同样走 §3.4 的 execution 订阅 → PAPER/LIVE 下单
```

融合是受信代码（系统策略，非用户上传），故与执行器同侧部署，不进沙箱。

### 3.6 Java 侧职责

- ExchangeConnection CRUD + verify（**verify 的实际调用由 engine 提供内网端点**，Java 编排：写库 → 调 engine `/internal/verify-connection` → 更新 `status`/`last_verified_at`/`last_error`；engine 端点仅监听内网）。
- 订单/账户/持仓查询 API（只读）。
- Agent/MCP/双协议端点（§6）。
- **Java 不再实现任何签名/下单代码**；`exchange` 包仅保留 `SecretCrypto`（AES-GCM seal）与连接元数据管理。

---

## 4. Data model & Flyway SQL

迁移版本：**`V8__exchange_books.sql`**（修正旧计划 V5 编号冲突）。P3 已建 `orders/fills/accounts/positions`，本阶段仅扩展。

```sql
CREATE TABLE exchange_connections (
    id              BIGSERIAL PRIMARY KEY,
    public_id       UUID         NOT NULL UNIQUE,
    user_id         BIGINT       NOT NULL REFERENCES users(id),
    venue           VARCHAR(32)  NOT NULL,
    network         VARCHAR(16)  NOT NULL,
    label           VARCHAR(128),
    permissions     VARCHAR(128) NOT NULL,
    status          VARCHAR(32)  NOT NULL,
    last_verified_at TIMESTAMPTZ,
    last_error      TEXT,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE exchange_connections IS '用户交易所连接元数据（密钥在 exchange_secrets）';
COMMENT ON COLUMN exchange_connections.network IS 'MAINNET | TESTNET（base URL 切换）';
COMMENT ON COLUMN exchange_connections.permissions IS '声明权限，如 SPOT_READ,SPOT_TRADE；检测出提现权限一律拒绝 ACTIVE';
COMMENT ON COLUMN exchange_connections.status IS 'PENDING | ACTIVE | INVALID | REVOKED';

CREATE TABLE exchange_secrets (
    id              BIGSERIAL PRIMARY KEY,
    connection_id   BIGINT       NOT NULL UNIQUE REFERENCES exchange_connections(id) ON DELETE CASCADE,
    api_key_enc     TEXT         NOT NULL,
    api_secret_enc  TEXT         NOT NULL,
    passphrase_enc  TEXT
);

COMMENT ON TABLE exchange_secrets IS 'AES-GCM 密文（base64(iv||ciphertext||tag)）；仅 runtime_executor 与 Java 录入时可访问';
COMMENT ON COLUMN exchange_secrets.passphrase_enc IS 'OKX passphrase；Binance 为 NULL';

CREATE TABLE strategy_books (
    id              BIGSERIAL PRIMARY KEY,
    public_id       UUID         NOT NULL UNIQUE,
    user_id         BIGINT       NOT NULL REFERENCES users(id),
    name            VARCHAR(128) NOT NULL,
    asset_class     VARCHAR(32)  NOT NULL,
    fusion_policy   VARCHAR(32)  NOT NULL,
    config_json     JSONB        NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE strategy_books IS '策略融合 Book；同资产线多策略合并为融合信号';
COMMENT ON COLUMN strategy_books.fusion_policy IS 'WEIGHT | PRIORITY | VOTE | SAME_DIRECTION_SUM | CONFLICT_DROP';

CREATE TABLE strategy_book_members (
    id              BIGSERIAL PRIMARY KEY,
    book_id         BIGINT       NOT NULL REFERENCES strategy_books(id) ON DELETE CASCADE,
    strategy_id     BIGINT       NOT NULL REFERENCES strategies(id),
    weight          NUMERIC(18,8) NOT NULL DEFAULT 1,
    priority        INT          NOT NULL DEFAULT 0,
    UNIQUE (book_id, strategy_id)
);

COMMENT ON TABLE strategy_book_members IS 'Book 成员；weight/priority 供融合策略使用';

CREATE TABLE risk_rules (
    id              BIGSERIAL PRIMARY KEY,
    account_id      BIGINT       NOT NULL UNIQUE REFERENCES accounts(id),
    max_order_value NUMERIC(36,18),
    max_position_value_per_instrument NUMERIC(36,18),
    max_total_position_value NUMERIC(36,18),
    max_orders_per_minute INT  NOT NULL DEFAULT 10,
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE risk_rules IS '执行器风控规则（每账户一行；NULL 字段表示不限制）';

-- P3 orders 表扩展 LIVE 所需字段
ALTER TABLE orders ADD COLUMN venue_order_id VARCHAR(64);
ALTER TABLE orders ADD COLUMN time_in_force VARCHAR(16) NOT NULL DEFAULT 'GTC';
COMMENT ON COLUMN orders.venue_order_id IS '交易所侧订单号（LIVE）';
COMMENT ON COLUMN orders.status IS 'NEW | SUBMITTED | PARTIALLY_FILLED | FILLED | REJECTED | CANCELLED（覆盖 V7 注释；PAPER 仅 NEW|FILLED|REJECTED）';

-- strategy_books 执行订阅配置（strategies.execution_json 已在 V7 引入，本阶段放开 LIVE 语义）
ALTER TABLE strategy_books ADD COLUMN execution_json JSONB NOT NULL DEFAULT '{"mode":"OFF"}';
COMMENT ON COLUMN strategy_books.execution_json IS '{"mode":"OFF|PAPER|LIVE","accountId":..,"qty":"0.001"}；engine 据此为融合信号生成意向单';

-- runtime_executor 账号扩展授权（基础权限见 P3 V7）
GRANT SELECT ON exchange_connections, exchange_secrets, strategy_books, strategy_book_members TO runtime_executor;
GRANT SELECT ON risk_rules TO runtime_executor;
GRANT INSERT ON signals TO runtime_executor;  -- 融合信号写入（受 CHECK 约束：strategy_id NULL + book_id 非空）
```

沙箱账号 `runtime_sandbox` 对 `exchange_*` / `risk_rules` / `orders` / `fills` / `accounts` / `positions` **保持零权限**（默认不授权即隔离，文档与运维 checklist 双重确认）。

---

## 5. API

均需 Access Token；用户身份从 JWT 解析；密钥字段**永不回显**。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/v1/exchange/connections` | Body：`venue`, `network`, `label?`, `apiKey`, `apiSecret`, `passphrase?`, `permissions`；加密落库，`status=PENDING` |
| GET | `/api/v1/exchange/connections` | 当前用户连接列表（**脱敏**：无 secret，仅 venue/network/status/lastVerifiedAt） |
| POST | `/api/v1/exchange/connections/{publicId}/verify` | 触发 engine 调交易所账户端点；成功 → ACTIVE；检测到提现权限 → INVALID 并拒绝激活 |
| DELETE | `/api/v1/exchange/connections/{publicId}` | 逻辑 REVOKED + 删除 secrets 行；engine 内存同步移除 |
| GET/POST/DELETE | `/api/v1/strategy-books`… | Book CRUD 与成员管理；含 `fusionPolicy` / `execution` 配置 |
| POST | `/api/v1/strategies/{publicId}/execution` | 配置策略执行订阅：`mode`, `accountId`, `qty` |
| POST | `/api/v1/orders` | 手动单：`accountPublicId`, `instrumentId`, `side`, `quantity`, `price?`, `mode=PAPER\|LIVE`；LIVE 需账户绑定 ACTIVE connection |
| GET | `/api/v1/orders` | 当前用户订单（状态/模式过滤），含 `venueOrderId`、`rejectReason` |
| POST | `/api/v1/orders/{publicId}/cancel` | 非终态撤单（LIVE 经 engine 调交易所） |
| GET | `/api/v1/accounts/{publicId}` | 账户 + 持仓 + 非终态订单（PAPER/LIVE 同构） |

LIVE 校验顺序：账户存在 → mode=LIVE → 存在 ACTIVE connection（user+venue+network 匹配）→ 写 `orders(NEW)` → engine 风控 → 交易所。任一环节不满足 → 400/REJECTED 并带原因。

---

## 6. Agent / MCP / 双协议（沿用旧方案，Java 只读）

- `AgentQueryService` 只读方法：list strategies / get backtest result / list candles summary / list exchange connections（**redacted**）/ list signals / list orders。
- `GET /mcp/v1/tools`、`POST /mcp/v1/tools/call`；工具名：`list_strategies`、`get_backtest_result`、`list_candles`、`list_exchange_connections`、`list_signals`、`list_orders`。
- `POST /openai/v1/chat/completions` 与 `POST /anthropic/v1/messages`：P4 为确定性关键词→工具路由（协议形态 + 工具执行），不接真 LLM，文档明示。
- **安全测试（保留旧方案用例）**：构造含密钥的连接，遍历所有 Agent 端点响应，断言 JSON 中不含原始 apiSecret/apiKey/passphrase 子串。

---

## 7. Testing & acceptance

### 7.1 测试

- AES-GCM roundtrip（随机 IV；篡改密文解密失败）。
- engine 风控单测：余额不足/超频/超仓位/重复信号 → REJECTED，不产生交易所调用。
- 幂等：同一 `client_order_id` 重复消费只下一单；交易所 5xx 重试不产生重复单。
- 状态机：mock ccxt 回报推进 SUBMITTED→PARTIALLY_FILLED→FILLED；对账补齐本地滞后状态。
- verify：mock 账户端点返回带 withdraw 权限 → INVALID。
- 融合：五种 policy 单测（沿用旧计划用例）；同 bar 多成员信号合并正确，融合信号归因 `book_id`。
- 权限：`runtime_sandbox` 访问 `exchange_secrets` → PG 拒绝。
- Agent：密钥材料零泄露（§6）。

### 7.2 验收清单

- [ ] 创建/verify/撤销连接全流程；secrets 落库为密文；任何 API 响应无密钥材料
- [ ] TESTNET LIVE MARKET 单：信号触发 → FILLED → fills/positions 正确；对账一致
- [ ] 无效/已撤销连接的 LIVE 单被拒（400/REJECTED）
- [ ] 风控规则生效（超限额 REJECTED 且原因可查）
- [ ] Book 融合信号驱动下单，订单归因 `bookId`
- [ ] 沙箱主机无法解析/连接交易所域名（出网策略验证）；执行器主机无入站端口
- [ ] MCP 工具 list/call 可用；OpenAI/Anthropic 端点返回工具负载
- [ ] Java 代码库无交易所签名逻辑（grep 验证）

---

## 8. Out of scope reminders

合约、提币、T+1/涨跌停、完整风控 UI、真 LLM 代理、密钥 KMS/硬件托管 —— 后续。P4 LIVE 范围为 **Binance/OKX 现货 MARKET 单 + TESTNET/MAINNET**。

---

## 9. Open decisions（已锁定，备查）

| 项 | 决定 |
| --- | --- |
| 交易执行语言 | 全部 Python（execution engine + ccxt）；推翻「仅 Java 签名/下单」 |
| 密钥安全模型 | 录入时 Java AES-GCM 加密；运行时仅 engine 内存解密；沙箱物理隔离 + DB 零权限（与旧方案安全等价论证见 §3.2） |
| 交易所接入库 | ccxt（现货先行；合约字段预留） |
| 订单模型 | 异步状态机 + WS 私有频道 + 60s 对账；PAPER 即时 FILLED 不走对账 |
| 幂等 | `client_order_id` 全链路唯一（信号单=hash(book/strategy, bar_time, side)） |
| 提现权限 | verify 检测出即 INVALID，禁止 ACTIVE |
| 融合位置 | 受信 Python 组件（engine 同侧），不进沙箱；融合信号写 `signals(book_id)` |
| Agent | Java 只读保留；P4 确定性路由不接 LLM |
| 迁移版本 | V8；用户关联 BIGINT FK users |
| 风控 | `risk_rules` 表驱动，engine 执行；缺省保守 |
