# 账户手续费率实施计划（2026-12-11）

> 设计：[2026-12-11-account-fee-rate-design.md](../specs/2026-12-11-account-fee-rate-design.md) · 接口：[2026-12-11-account-fee-rate-api.md](../api/2026-12-11-account-fee-rate-api.md)
> 工作流：B（第 3 轮）· 分支：`features/261211-track-b-platform` · 状态：前后端均已实现并验收通过

## 1. 目标

- 账户增加「每边手续费率」：账户级、单一费率，只用于仓位计算与资金桶盈亏估算。
- 不真实扣现金、不写资金流水、不回填历史成交。
- 创建账户可带可选 `feeRate`；修改账户支持「不出现 = 不改、`null` / 空串 = 清除、传值 = 设置」。
- 仓位计算按「请求显式值 → 账户费率 → 默认 0.0005」取值，并在响应的 `input.feeRate` 回显实际使用的费率。
- 前端按百分数输入，全部用十进制字符串运算，避免浮点噪声。

## 2. 涉及模块

| 动作 | 路径 | 内容 |
| --- | --- | --- |
| 新增 | `tradepulse-bootstrap/src/main/resources/db/migration/V56__account_fee_rate.sql` | `accounts.fee_rate NUMERIC(12,8)` + `CHECK` 约束 |
| 修改 | `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/domain/Account.java` | `feeRate` 字段（可空） |
| 修改 | `tradepulse-bootstrap/src/main/java/com/tradepulse/account/dto/request/CreateManagedAccountRequest.java` | 新增可选 `feeRate` |
| 修改 | `tradepulse-bootstrap/src/main/java/com/tradepulse/account/dto/request/UpdateAccountMetaCommand.java` | 新增 `feeRate` + `changeFeeRate` |
| 修改 | `tradepulse-bootstrap/src/main/java/com/tradepulse/account/api/AccountManagementController.java` | PATCH 用 `Map` 接收以区分「字段未出现」与「显式 null」 |
| 修改 | `tradepulse-bootstrap/src/main/java/com/tradepulse/account/service/AccountManagementService.java` | 创建 / 修改写入费率；`parseOptionalFeeRate` 校验；`toView` 回显 |
| 修改 | `tradepulse-bootstrap/src/main/java/com/tradepulse/account/dto/response/AccountView.java` | 末尾新增 `feeRate` |
| 修改 | `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/dto/response/AccountSummaryResponse.java` | 末尾新增 `feeRate` |
| 修改 | `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/dto/response/AccountDetailResponse.java` | 末尾新增 `feeRate` |
| 修改 | `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/service/PaperService.java` | 旧列表 / 详情响应带出 `feeRate` |
| 修改 | `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java` | `toInput` 费率解析；计算响应与计划快照回显 |
| 修改 | `tradepulse-bootstrap/src/main/java/com/tradepulse/position/dto/response/PositionPlanCalculationResponse.java` | `InputEcho` 末尾新增 `feeRate` |
| 修改 | `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/StrategyAllocationService.java` | 资金桶盈亏按账户费率估算 |
| 修改 | `tradepulse-bootstrap/src/test/java/com/tradepulse/account/AccountManagementApiTest.java` | 创建 / PATCH 费率、跨用户 403、旧接口回显用例 |
| 修改 | `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/PositionPlanServiceTest.java` | 请求优先 / 账户费率 / 默认回退用例 |
| 修改 | `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTest.java` | 自动建单计划费率用例 |
| 新增 | `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/StrategyAllocationFeeRateTest.java` | 资金桶费用按账户费率 / 默认回退 |
| 新增 | `apps/web/src/features/accounts/feeRate.ts` | 百分数与小数费率互转、校验、格式化（纯函数） |
| 修改 | `apps/web/src/features/accounts/components/AccountCreateModal.tsx` | 创建弹窗费率输入与校验 |
| 修改 | `apps/web/src/features/accounts/types.ts` | `AccountView.feeRate`、`CreateAccountBody.feeRate`、`PatchAccountBody.feeRate` |
| 修改 | `apps/web/src/features/paper/pages/PaperPage.tsx` | 列表 / 详情展示、编辑表单、保存语义 |
| 修改 | `apps/web/src/features/paper/types.ts` | 旧账户类型 `feeRate` |
| 修改 | `apps/web/src/shared/i18n.tsx` | `account_fee_rate_*` 中英文案 |
| 新增 | `apps/web/tests/accountFeeRate.test.ts` | 换算、校验、格式化单测 |
| 新增 | `apps/web/tests/browser/account-fee-rate.e2e.mjs` | 六阶段浏览器端到端脚本 |
| 新增 | `docs/superpowers/specs/2026-12-11-account-fee-rate-design.md` | 设计 |
| 新增 | `docs/superpowers/api/2026-12-11-account-fee-rate-api.md` | 接口文档 |
| 新增 | `docs/superpowers/plans/2026-12-11-account-fee-rate.md` | 本计划 |

## 3. 实际实施步骤

### 步骤 1：数据库与实体

- `V56__account_fee_rate.sql`：`ALTER TABLE accounts ADD COLUMN fee_rate NUMERIC(12, 8)`，加注释与 `chk_accounts_fee_rate` 约束（`NULL` 或 `[0, 1)`）。
- `Account` 加 `@Column(name = "fee_rate", precision = 12, scale = 8) private BigDecimal feeRate;`，无默认值。

### 步骤 2：账户管理接口

- `CreateManagedAccountRequest` 末尾加 `String feeRate`；`create` 里 `parseOptionalFeeRate` 后 `account.setFeeRate(...)`。
- `UpdateAccountMetaCommand` 加 `String feeRate` 与 `boolean changeFeeRate`；Controller 用 `Map<String, Object>` 接收，按 `containsKey` 判断字段是否出现，数字类型转文本。
- `patch`：三项都未出现抛 `NOTHING_TO_UPDATE`；`changeFeeRate` 时 `setFeeRate(parseOptionalFeeRate(...))`。
- `parseOptionalFeeRate`：空 / 空白返回 `null`；`BigDecimal` 解析失败、`< 0`、`>= 1`、去尾零后超过 8 位小数分别抛对应错误码与中文文案。
- `AccountView`、`toView` 末尾补 `feeRate`；旧 `AccountSummaryResponse` / `AccountDetailResponse` 与 `PaperService` 同步补字段。
- 验证：`mvn -pl tradepulse-bootstrap -Dtest=AccountManagementApiTest test`。

### 步骤 3：仓位计算

- `PositionPlanService.toInput`：
  - 账户只查一次（`knownAccount` 或按 `accountPublicId` 查，查不到 / 非法返回 `null`），同时供 A 股整手判断与费率使用；
  - `requestFeeRate = dec(r.feeRate(), "feeRate")`；`feeRate = requestFeeRate != null ? requestFeeRate : account?.getFeeRate()`；
  - 写入 `SizingInput.feeRate`，由 `feeRateOr()` 回退 `0.0005`。
- `toResponse` 的 `InputEcho` 末尾写 `in.feeRateOr().stripTrailingZeros().toPlainString()`。
- `inputMap`（计划快照）追加 `feeRate` 键，值同口径。
- 验证：`mvn -pl tradepulse-bootstrap -Dtest=PositionPlanServiceTest,SignalPlanPollerTest test`。

### 步骤 4：资金桶盈亏

- `StrategyAllocationService`：`view` / `stats` 取桶所属账户，`feeRateOf(account)` 返回账户费率或默认 `0.0005`；`realizedFor` 每笔已成交订单估费 `数量 × 价格 × feeRate`。
- 验证：`mvn -pl tradepulse-bootstrap -Dtest=StrategyAllocationFeeRateTest test`。

### 步骤 5：前端纯函数

- `apps/web/src/features/accounts/feeRate.ts`：
  - `rateToPercentInput` / `percentInputToRate`：十进制字符串移位，不经过 `Number` 乘法；
  - `normalizeFeeRate`：规范化等价写法，用于「是否改动」比较；
  - `formatFeeRate`：`"0.0008"` → `"0.08%"`，空值回退默认文案；
  - `feeRateErrorKey`：校验原因 → i18n key。
- 校验口径：空 = 清除；非法格式 = `invalid`；`< 0` 或 `>= 100` = `range`；去尾零后超过 4 位百分数小数 = `precision`；范围检查先于精度。
- 验证：`cd apps/web && node --experimental-strip-types --test tests/accountFeeRate.test.ts`。

### 步骤 6：前端界面

- 创建弹窗：费率输入（`id="acct-create-fee-rate"`）、即时校验、非法时禁用提交；只在费率非空时带 `feeRate`。
- 账户页：
  - 列表行 `data-testid="account-fee-rate-row"`、详情头部 `data-testid="account-fee-rate-detail"` 显示 `formatFeeRate`；
  - 编辑表单费率输入 `data-testid="account-fee-rate-input"`，错误 `data-testid="account-fee-rate-error"`；
  - 保存时只有改动才带 `feeRate` 键：清除传 `null`，未改动不传；
  - 历史高精度值未被改动时不拦精度；
  - 后端 `400` 展示 `messageZh`，表单保持打开。
- 验证：`cd apps/web && npm run build && npm run lint`。

### 步骤 7：单元测试与浏览器端到端

- `tests/accountFeeRate.test.ts` 覆盖换算、尾零、空值清除、非法格式、范围与精度边界、规范化、格式化、往返一致性、错误 key 映射。
- `tests/browser/account-fee-rate.e2e.mjs` 只用 Node 标准库与 Chrome DevTools 协议；通过界面登录后打开 `/paper?ac=CRYPTO`，拦截账户列表注入 `feeRate: "0.0008"` 夹具，拦截所有 PATCH 并伪造成功响应（不写库）。六阶段：
  1. 列表行与详情显示 `0.08%`，编辑输入回填 `0.08`，占位与提示文案正确；
  2. 改成 `0.1` 保存：PATCH 体 `feeRate === "0.001"`，带未改动的名称；
  3. 清空保存：PATCH 体含 `feeRate: null`，详情显示「默认费率」；
  4. 输入 `abc`：中文错误、`aria-invalid="true"`、保存禁用、不发 PATCH；
  5. 只改名称：PATCH 体不含 `feeRate` 键；
  6. 后端返回 400：页面展示 `messageZh`，表单保持打开。
- 断言写入 `--out` 的 `evidence.json`，每阶段留截图；全部通过才以 0 退出。
- 验证：`CHROME_BIN=/opt/chrome-testing/chrome-linux64/chrome node apps/web/tests/browser/account-fee-rate.e2e.mjs --out <证据目录>`。

### 步骤 8：文档与入口

- 写 design、api、本 plan 三份同 slug 文档；`README.md` 第 7 节三个清单各加一条。
- 验证：`ls -l` 三份文档；`git diff --stat -- README.md` 只有预期新增行。

## 4. 验证方式与结果

| 验证 | 命令 | 结果 |
| --- | --- | --- |
| 账户接口 | `mvn -pl tradepulse-bootstrap -Dtest=AccountManagementApiTest test` | 27 个用例全部通过（验收运行记录） |
| 仓位计算与自动建单 | `mvn -pl tradepulse-bootstrap -Dtest=PositionPlanServiceTest,SignalPlanPollerTest test` | 22 + 28 个用例全部通过（验收运行记录） |
| 资金桶费用 | `mvn -pl tradepulse-bootstrap -Dtest=StrategyAllocationFeeRateTest test` | 2 个用例全部通过 |
| 全量后端 | `mvn -pl tradepulse-bootstrap test` | 914 个用例全部通过（0 失败 0 错误，构建成功） |
| 前端单测 | `cd apps/web && node --experimental-strip-types --test tests/accountFeeRate.test.ts` | 13 个用例全部通过（0 失败） |
| 前端构建与 lint | `cd apps/web && npm run build && npm run lint` | 构建成功；lint 0 error、13 warning（验收运行记录） |
| 浏览器端到端 | `node apps/web/tests/browser/account-fee-rate.e2e.mjs --out <证据目录>` | 40/40 断言通过，退出 0 |

> 上述命令由实施与验收阶段实际运行；本次文档补齐只重跑了前端单测，未重跑 Maven、build、lint 与端到端脚本。

## 5. 验收标准对照

| AC | 内容 | 证据 |
| --- | --- | --- |
| AC-1 | 账户级每边单一费率，可空，数据库约束 `[0,1)` | `V56` 迁移；`AccountManagementApiTest` 创建 / 修改 / 8 位小数用例 |
| AC-2 | PATCH 三态语义：不出现不改、`null` / 空串清除、传值设置 | `AccountManagementApiTest.patch_feeRate_setClearAndOmitSemantics` |
| AC-3 | 校验规则与中文文案 | 同上（`abc` / `1` / 9 位小数）；`parseOptionalFeeRate` |
| AC-4 | 仓位计算取值顺序与 `input.feeRate` 回显 | `PositionPlanServiceTest` 三条费率用例；`SignalPlanPollerTest.signalPlanFeesUseAccountFeeRate` |
| AC-5 | 资金桶盈亏按账户费率、未设置回退默认 | `StrategyAllocationFeeRateTest` 两个用例 |
| AC-6 | 前端百分数输入、十进制字符串运算、保存三态 | `accountFeeRate.test.ts`；浏览器脚本第 2、3、5 阶段 |
| AC-7 | 仅估算：不改现金、不写流水、不回填成交 | `V56` 只加列；实现只在 sizing / 估算链路读取费率 |

## 6. 遗留与后续

- 前端百分数最多 4 位小数，后端允许 8 位；更高精度只能通过 API 设置，界面回填后不改动不会丢精度。
- 修改费率会让资金桶历史费用的估算值变化，因为未落费率快照；如需精确对账，应在成交时快照费率。
- 费率不区分交易所、标的、maker/taker 或方向，账户级单一费率是当前确认口径。
