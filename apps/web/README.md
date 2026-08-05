# TradePulse Web · Quant Studio

Vite + React + TypeScript。产品壳对齐仓库根目录 `ui/` 原型。

## 目录

```text
src/
  app/                      # 路由
  styles/quant-platform.css # 自 ui/ 同步的视觉基线
  shared/http/              # apiFetch
  features/auth/            # 登录 / 账户 / 会话
  features/shell/           # AppShell（顶栏+侧栏）
  features/markets/         # P0.5 行情壳占位
```

## 本地开发

```bash
# 仓库根先启动后端
docker compose up -d
mvn -pl tradepulse-bootstrap spring-boot:run

# 前端
npm install
npm run dev
```

默认 API：`VITE_API_BASE_URL=http://localhost:8080`。

种子账号：`guojiawei@tradepulse.local` / `123456`。

登录后进入 `/markets/cn-stock`。账户与会话：`/account`。

## Capacitor

见 `capacitor.config.ts`。首期浏览器验收；原生壳后续：`npm run build && npx cap add ios|android`。
