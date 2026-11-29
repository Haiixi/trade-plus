# errors.py 修复前证据（第 20 轮 R4 · F1b）

修复对象：`runtime/python/tradepulse_runtime/public_api/errors.py`
`default_error_body()` 第 48 行的 `timestamp` 渲染。

- 修复前 SHA-256：`314fbd042f31a3702c6948aeda5c9e8ed84d7209288a747ed72f552b068f53e9`
  （见 `errors.py.sha256-before.txt`）
- 修复前 `git diff HEAD -- <file>`：**空**（`errors.py.git-diff-before.txt`，
  0 字节）——该文件在第 20 轮之前相对 HEAD 无未提交修改；本轮修改是该文件
  唯一的差异，先前/本轮改动归属清晰，无混合。
- `errors.py.before.py`：修复前完整文件副本。

Java 实测依据（两次正式运行的全部 Java 默认错误体 timestamp 原值，均为
恒定 3 位毫秒 + `Z`）：

- run-20261127T092343Z-4ebe00：`2026-11-27T09:24:14.067Z`、
  `2026-11-27T09:24:14.164Z`
- run-20261127T094602Z-964ca8：`2026-11-27T09:46:32.864Z`、
  `2026-11-27T09:46:32.958Z`

制品依据：`javap -c` 反编译**基线 fat jar 内捆绑的**
`BOOT-INF/lib/spring-boot-webmvc-4.1.0.jar` 的
`org.springframework.boot.webmvc.error.DefaultErrorAttributes`：私有
`getErrorAttributes` 以 `new java.util.Date()` 放入 `timestamp`（不是
`Instant`）。Jackson（WRITE_DATES_AS_TIMESTAMPS 关闭）对 `java.util.Date`
经 StdDateFormat 恒输出 3 位毫秒 + `Z`（UTC）；对 `Instant` 才按需输出
0/3/6/9 位。实测与该规则一致。

Python 修复前（偏离）：`datetime.now(timezone.utc)
.isoformat(timespec="milliseconds")` → `2026-11-27T09:46:40.528+00:00`
（`+00:00` 后缀，被双端对照的 `<ts>` 归一化掩盖）。
修复后：同一 `isoformat` 结果把 `+00:00` 换成 `Z`，形状与 Java 一致。

影响的共享面：`default_error_body` 是公共 API 全部「非 ApiException 类
400/500 默认错误体」的渲染函数（StarletteHTTPException 处理器、中间件 500、
兜底 Exception 处理器），凡断言这些错误体 `timestamp` 形状的消费方都受
影响；业务 `ErrorResponse`（`{code,message}`）与响应顺序/金额/字段不受影响。
