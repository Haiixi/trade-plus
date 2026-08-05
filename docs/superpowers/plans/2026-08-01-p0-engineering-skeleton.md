# P0 工程骨架实现计划

> **给执行代理：** 必须使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans`，按任务逐步实现。步骤用复选框 `- [ ]` 跟踪。

**目标：** 拉起可运行的 Java Spring Boot 4 与 Python FastAPI Worker；两侧暴露 health；共用本地 PostgreSQL + Flyway。本阶段不做业务功能。

**架构：** 单模块 `tradepulse-bootstrap` + 同级目录 `runtime/python` + Compose 仅跑 Postgres。P0 不加 Spring Security、不建业务表。仅约定 Java↔Python 的 base-url 与 `contractVersion`。

**技术栈：** JDK 25、Spring Boot 4.1.x、Maven、Spring Data JPA、Flyway、PostgreSQL 17、Python ≥3.11（优先 3.12）、FastAPI、uvicorn、venv+pip、docker compose。

**已确认设计：** [P0 工程骨架设计](../specs/2026-08-01-p0-engineering-skeleton-design.md)

**本阶段完成后：** 编写并执行 P0.5 用户与鉴权计划（依据 [用户鉴权设计](../specs/2026-08-01-user-auth-design.md)）

**相关文档：** [P0 API](../api/2026-08-01-p0-engineering-skeleton-api.md)（与 spec 前缀一致：`*-api.md`）

---

## 文件结构

| 路径 | 职责 |
| --- | --- |
| `.gitignore` | 忽略 Java/Python/环境产物 |
| `docker-compose.yml` | 仅 PostgreSQL 17 |
| `pom.xml` | 父 POM，Java 25，Boot 4 |
| `tradepulse-bootstrap/pom.xml` | 应用依赖 |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/TradePulseApplication.java` | 启动类 |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/config/TradePulseProperties.java` | 配置绑定 |
| `tradepulse-bootstrap/src/main/resources/application.yml` | 数据源、Flyway、虚拟线程、Python 地址 |
| `tradepulse-bootstrap/src/main/resources/db/migration/V1__baseline.sql` | 占位迁移 |
| `runtime/python/pyproject.toml` | Python 包与依赖 |
| `runtime/python/tradepulse_runtime/main.py` | FastAPI `/health` |
| `runtime/python/tests/test_health.py` | health 契约测试 |
| `README.md` | P0 本地启动说明 |

---

### 任务 1：扩展 `.gitignore`

**涉及文件：**
- 修改：`.gitignore`

- [ ] **步骤 1：写入至少以下忽略规则**

```gitignore
# Java
*.class
*.log
hs_err_pid*
replay_pid*
target/
.idea/
*.iml
.classpath
.project
.settings/
*.jar
*.war
*.nar
*.ear
*.zip
*.tar.gz
*.rar
.mtj.tmp/
*.ctxt

# Python
.venv/
venv/
__pycache__/
*.py[cod]
.pytest_cache/
.mypy_cache/
*.egg-info/
dist/
build/

# Env / OS
.env
.env.local
.DS_Store
```

- [ ] **步骤 2：提交**

```bash
git add .gitignore
git commit -m "chore: expand gitignore for Java and Python"
```

---

### 任务 2：Docker Compose 启动 PostgreSQL

**涉及文件：**
- 新建：`docker-compose.yml`

- [ ] **步骤 1：编写 compose**

```yaml
services:
  postgres:
    image: postgres:17
    container_name: tradepulse-postgres
    environment:
      POSTGRES_DB: tradepulse
      POSTGRES_USER: tradepulse
      POSTGRES_PASSWORD: tradepulse
    ports:
      - "5432:5432"
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U tradepulse -d tradepulse"]
      interval: 5s
      timeout: 5s
      retries: 10
```

- [ ] **步骤 2：启动并检查**

```bash
docker compose up -d
docker compose ps
```

期望：`postgres` 为 running/healthy，端口 `5432` 已映射。

- [ ] **步骤 3：提交**

```bash
git add docker-compose.yml
git commit -m "chore: add local PostgreSQL docker compose"
```

---

### 任务 3：Maven 父工程 + Boot 模块

**涉及文件：**
- 新建：`pom.xml`
- 新建：`tradepulse-bootstrap/pom.xml`
- 新建：`TradePulseApplication.java`

- [ ] **步骤 1：父 `pom.xml`**

```xml
<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 https://maven.apache.org/xsd/maven-4.0.0.xsd">
    <modelVersion>4.0.0</modelVersion>

    <parent>
        <groupId>org.springframework.boot</groupId>
        <artifactId>spring-boot-starter-parent</artifactId>
        <version>4.1.0</version>
        <relativePath/>
    </parent>

    <groupId>com.tradepulse</groupId>
    <artifactId>trade-pulse</artifactId>
    <version>0.1.0-SNAPSHOT</version>
    <packaging>pom</packaging>

    <modules>
        <module>tradepulse-bootstrap</module>
    </modules>

    <properties>
        <java.version>25</java.version>
    </properties>
</project>
```

- [ ] **步骤 2：模块 `tradepulse-bootstrap/pom.xml`**

依赖：`spring-boot-starter-web`、`data-jpa`、`actuator`、`flyway`、`flyway-database-postgresql`、`postgresql`、`spring-boot-starter-test`。  
若 Boot 4 下 `spring-boot-starter-flyway` 坐标有变，按官方文档改名，**禁止降级 Boot**。

- [ ] **步骤 3：启动类**

```java
package com.tradepulse;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.properties.ConfigurationPropertiesScan;

@SpringBootApplication
@ConfigurationPropertiesScan
public class TradePulseApplication {

    public static void main(String[] args) {
        SpringApplication.run(TradePulseApplication.class, args);
    }
}
```

- [ ] **步骤 4：解析依赖**

```bash
mvn -q -pl tradepulse-bootstrap -am dependency:resolve
```

期望：BUILD SUCCESS。

- [ ] **步骤 5：提交**

```bash
git add pom.xml tradepulse-bootstrap/pom.xml \
  tradepulse-bootstrap/src/main/java/com/tradepulse/TradePulseApplication.java
git commit -m "chore: add Spring Boot 4 Maven skeleton"
```

---

### 任务 4：配置 + Flyway 基线

**涉及文件：**
- 新建：`TradePulseProperties.java`
- 新建：`application.yml`
- 新建：`V1__baseline.sql`

- [ ] **步骤 1：配置类**

```java
package com.tradepulse.config;

import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "tradepulse")
public record TradePulseProperties(
        String contractVersion,
        PythonRuntime pythonRuntime
) {
    public record PythonRuntime(String baseUrl) {}
}
```

- [ ] **步骤 2：`application.yml`**

```yaml
server:
  port: 8080

spring:
  application:
    name: tradepulse
  threads:
    virtual:
      enabled: true
  datasource:
    url: jdbc:postgresql://localhost:5432/tradepulse
    username: tradepulse
    password: tradepulse
  jpa:
    hibernate:
      ddl-auto: validate
    open-in-view: false
  flyway:
    enabled: true
    locations: classpath:db/migration

management:
  endpoints:
    web:
      exposure:
        include: health,info

tradepulse:
  contract-version: "1"
  python-runtime:
    base-url: http://localhost:8091
```

- [ ] **步骤 3：`V1__baseline.sql`**

```sql
-- P0 基线：无业务表。P0.5 加 users；P1 加行情表。
SELECT 1;
```

- [ ] **步骤 4：连库启动**

```bash
docker compose up -d
mvn -pl tradepulse-bootstrap spring-boot:run
```

期望：Flyway 迁移到版本 1；8080 监听。

```bash
curl -s http://localhost:8080/actuator/health
```

期望：`"status":"UP"`。验证后停止应用。

- [ ] **步骤 5：提交**

```bash
git commit -m "feat: wire JPA, Flyway baseline, and runtime config"
```

---

### 任务 5：Python FastAPI health（TDD）

**涉及文件：**
- 新建：`runtime/python/pyproject.toml`
- 新建：`tradepulse_runtime/__init__.py`、`main.py`
- 新建：`tests/test_health.py`

- [ ] **步骤 1：先写失败测试**

```python
from fastapi.testclient import TestClient
from tradepulse_runtime.main import app

client = TestClient(app)

def test_health_returns_contract_version():
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "UP"
    assert body["contractVersion"] == "1"
```

- [ ] **步骤 2：跑测试，确认失败**

```bash
cd runtime/python
python3 -m venv .venv && source .venv/bin/activate
pip install fastapi uvicorn httpx pytest
PYTHONPATH=. pytest tests/test_health.py -v
```

期望：FAIL。

- [ ] **步骤 3：补齐 `pyproject.toml` 与 `main.py`**

`main.py`：

```python
from fastapi import FastAPI

app = FastAPI(title="TradePulse Python Runtime", version="0.1.0")

@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "UP", "contractVersion": "1"}
```

- [ ] **步骤 4：再跑测试，确认通过**

```bash
pip install -e ".[dev]"
PYTHONPATH=. pytest tests/test_health.py -v
```

期望：PASS。

- [ ] **步骤 5：手工冒烟**

```bash
uvicorn tradepulse_runtime.main:app --host 0.0.0.0 --port 8091
curl -s http://localhost:8091/health
```

期望：`{"status":"UP","contractVersion":"1"}`

- [ ] **步骤 6：提交**

```bash
git commit -m "feat: add FastAPI runtime health endpoint"
```

---

### 任务 6：文档与总验收

- [ ] **步骤 1：两侧 health 同时验收**

```bash
curl -s http://localhost:8080/actuator/health
curl -s http://localhost:8091/health
```

- [ ] **步骤 2：在 README §6 写明 P0 本地启动三命令与两个 health URL**

- [ ] **步骤 3：提交文档**

```bash
git commit -m "docs: document P0 local startup"
```

---

## P0 验收清单

- [ ] Compose Postgres 健康
- [ ] Java `/actuator/health` → UP；Flyway 版本 1
- [ ] Python `/health` → UP 且 `contractVersion=1`
- [ ] `pytest runtime/python/tests/test_health.py` 通过
- [ ] 无业务表、无 Spring Security

---

## 执行方式（请选择）

1. **Subagent-Driven（推荐）** — 每任务新开子代理  
2. **Inline Execution** — 本会话按任务连续实现  
