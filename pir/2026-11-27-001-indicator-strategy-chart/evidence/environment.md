# 隔离测试环境记录

本批次在本机临时搭建了仓库外的隔离工具链。本文件记录版本、来源、校验和与启动步骤，供独立评审者复现。全部组件可按文末方式移除，仓库内没有因此改动任何配置文件。

## 为什么需要

- 项目 `pom.xml` 要求 `<java.version>25</java.version>`，本机原有 JDK 只有 8 / 11 / 17 / 21。
- 本机没有 Docker 引擎，`tradepulse-bootstrap/src/test/resources/application.properties` 默认的 Testcontainers PostgreSQL 无法启动。
- PATH 上的 `python` / `python3` 是 Windows 商店占位符（退出码 9009），而现有 Java 代码用字面量 `python3` 拉起子进程。

## 机器与版本

| 项 | 值 |
|---|---|
| 操作系统 / CPU / 内存 | Windows 11 家庭中文版 / 13th Gen Intel Core i7-1360P / 64 GB |
| Node / npm | v22.20.0 / 10.9.3 |
| JDK | Temurin `jdk-25.0.5.1+2`（`openjdk version "25.0.5.1"`） |
| Maven | 3.9.5 |
| Python | 3.12.0（解释器为仓库根 `.venv\Scripts\python.exe`） |
| PostgreSQL | 16.10（EDB 二进制） |
| Chrome | 158.0.8127.37（`C:\Program Files\Google\Chrome\Application\chrome.exe`） |
| 项目依赖 | Spring Boot 4.1.0、lightweight-charts 5.2.0（`npm ci` 按 lockfile 安装） |

## 组件来源与校验

| 组件 | 来源 | SHA-256 | 位置 |
|---|---|---|---|
| JDK 25 | `https://github.com/adoptium/temurin25-binaries/releases/download/jdk-25.0.5.1%2B2/OpenJDK25U-jdk_x64_windows_hotspot_25.0.5.1_2.zip`（由 `https://api.adoptium.net/v3/assets/latest/25/hotspot?architecture=x64&image_type=jdk&os=windows&vendor=eclipse` 给出） | `849d380ab0a64d9098e7d3a2de28beb73841c3b255c8284f019ccd8748c5eb5b`，与 Adoptium API 及发布方 `.sha256.txt` 一致；B 复算一致 | `C:\Users\13673\.jdks\temurin-25\jdk-25.0.5.1+2` |
| PostgreSQL 16.10 | `https://get.enterprisedb.com/postgresql/postgresql-16.10-1-windows-x64-binaries.zip` | `ebb3b6af4fa69dea9951b66855bc4d42dc04e56ccb9aa7024ce3c58bd89d6b0c`。发布方不提供该 zip 的校验和，此为本地计算值；B 复算一致 | `%LOCALAPPDATA%\tp-test-env\pgsql\pgsql\bin` |
| python3 垫片 | 用仓库 `.venv` 的解释器执行 `python -m venv --without-pip <目录>` 生成的独立 venv，再把 `python.exe` 复制为同目录的 `python3.exe` | — | `%LOCALAPPDATA%\tp-test-env\py3\Scripts` |

JDK 下载因 GitHub 单连接限速，改用同一 URL 的多路 Range 分块下载后拼接，总字节数与 Content-Length 一致后再校验 SHA-256。

## 环境脚本

`C:\Users\13673\AppData\Local\tp-test-env\env.sh`（Git Bash，`source` 使用；口令只存在于该文件，未写入任何证据）。导出的变量名：

`JAVA_HOME`、`TP_PG_BIN`、`TP_PGDATA`、`TP_PGLOG`、`PGHOST`、`PGPORT`、`PGUSER`、`PGDATABASE`、`PGPASSWORD`、`SPRING_DATASOURCE_URL`、`SPRING_DATASOURCE_DRIVERCLASSNAME`、`SPRING_DATASOURCE_USERNAME`、`SPRING_DATASOURCE_PASSWORD`；并把 JDK `bin`、python3 垫片目录、PostgreSQL `bin` 幂等地前置到 `PATH`。辅助函数：`tp_pg_start`、`tp_pg_stop`。

## 数据库

- 集群目录 `%LOCALAPPDATA%\tp-test-env\pgdata`，`initdb -U tradepulse --auth=scram-sha-256 -E UTF8 --locale=C`，随机一次性口令。
- 仅监听 `127.0.0.1:25432`。原计划的 55432 落在 Windows 保留端口区间（55361–55460）内，绑定被拒，故改用 25432。
- `max_connections` 由默认 100 调到 300：全模块 Java 测试会启动多个 Spring 上下文，100 个连接时出现 `FATAL: sorry, too many clients already`。已用排除法确认与本次改动无关（排除新增测试类后同样出现）。
- 两个数据库：`tradepulse`（Java 测试与 Flyway 迁移）、`tradepulse_e2e`（浏览器端到端验证专用，全新空库）。
- **对 Testcontainers 的替代方式**：只通过 `SPRING_DATASOURCE_*` 环境变量覆盖数据源。`src/test/resources/application.properties` 未改动；`RefuseSharedDatasourceEnvironmentPostProcessor`（拒绝共享/生产库的守卫）未改动，其禁用的远程主机没有被访问。

## 启动步骤

```bash
source /c/Users/13673/AppData/Local/tp-test-env/env.sh
pg_isready -h 127.0.0.1 -p "$PGPORT"        # 未运行则 tp_pg_start
```

| 用途 | 命令（仓库根） |
|---|---|
| Java 全模块测试 | `mvn -pl tradepulse-bootstrap test` |
| 提示词点名的 Java 回归 | `mvn -pl tradepulse-bootstrap "-Dtest=CustomIndicatorApiTest,StrategyApiTest" test` |
| Python 测试（在 `runtime/python`） | `../../.venv/Scripts/python.exe -m pytest -q <files>` |
| Web 单元测试 | `node --experimental-strip-types --test apps/web/tests/trendMacd.test.ts apps/web/tests/crosshairSync.test.ts apps/web/tests/chartStudyState.test.ts apps/web/tests/chartStudyRender.test.ts apps/web/tests/wsSubscriptionTracker.test.ts` |
| Web lint / 构建（在 `apps/web`） | `npm ci && npm run lint && npm run build` |
| 后端（浏览器验证用） | `SPRING_DATASOURCE_URL="jdbc:postgresql://127.0.0.1:25432/tradepulse_e2e" mvn -q -pl tradepulse-bootstrap spring-boot:run`，等待 `curl -s http://127.0.0.1:8080/actuator/health` 返回 UP |
| 浏览器端到端 | `node apps/web/tests/browser/chart-studies.e2e.mjs --out <仓库外目录>`（驱动自行启动并关闭 5173 端口上的 Vite 与无界面 Chrome） |

## 未覆盖与限制

- Python 计算进程的地址空间上限（`RLIMIT_AS`）只在 POSIX 生效；Windows 上没有等价限制，依赖容器或作业对象上限。本机未验证 POSIX 路径。
- 浏览器验证使用无界面 Chrome、像素比 1；有界面窗口与其他像素比未测。
- PostgreSQL 二进制包没有发布方校验和可对照，只能记录本地摘要。

## 移除方式

```bash
source /c/Users/13673/AppData/Local/tp-test-env/env.sh && tp_pg_stop
rm -rf /c/Users/13673/.jdks/temurin-25 /c/Users/13673/AppData/Local/tp-test-env
```

仓库内的 `node_modules`、`dist`、`target` 均为已忽略的构建产物。
