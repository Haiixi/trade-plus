"""Collect the Java HTTP contract into JSON/Markdown.

Usage (from repo root):
    python pir/2026-11-24-001-java-to-python/evidence/collect_api_contract.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / "tradepulse-bootstrap/src/main/java/com/tradepulse"
OUT = Path(__file__).resolve().parent

CLASS_MAPPING = re.compile(r'@RequestMapping\(\s*(?:value\s*=\s*)?["\']([^"\']+)["\']')
METHOD_MAPPING = re.compile(
    r"@(Get|Post|Put|Patch|Delete)Mapping\s*(?:\(\s*(?:value\s*=\s*)?(?:\"([^\"]*)\")?)?"
)
EXTRA = re.compile(
    r'@(Get|Post|Put|Patch|Delete)Mapping\(\s*value\s*=\s*"([^"]+)"'
)


def _join(base: str, path: str) -> str:
    base = base.rstrip("/")
    if not path:
        return base or "/"
    if not path.startswith("/"):
        path = "/" + path
    return (base + path) or "/"


def parse_controller(path: Path) -> list[dict[str, object]]:
    text = path.read_text(encoding="utf-8")
    class_match = CLASS_MAPPING.search(text)
    if not class_match:
        return []
    base = class_match.group(1)
    endpoints: list[dict[str, object]] = []
    for match in METHOD_MAPPING.finditer(text, class_match.end()):
        verb = match.group(1).upper()
        sub = match.group(2) or ""
        # Disambiguate the generic regex with the explicit value= form.
        explicit = EXTRA.match(text, match.start())
        if explicit:
            verb = explicit.group(1).upper()
            sub = explicit.group(2)
        line = text.count("\n", 0, match.start()) + 1
        endpoints.append(
            {
                "method": verb,
                "path": _join(base, sub),
                "controller": path.stem,
                "source": path.relative_to(REPO).as_posix(),
                "line": line,
            }
        )
    return endpoints


def main() -> int:
    endpoints: list[dict[str, object]] = []
    for path in sorted(SRC.rglob("*Controller.java")):
        endpoints.extend(parse_controller(path))

    endpoints.sort(key=lambda e: (str(e["path"]), str(e["method"]), str(e["controller"])))

    internal = [e for e in endpoints if str(e["path"]).startswith("/internal/v1/")]
    public = [e for e in endpoints if str(e["path"]).startswith("/api/v1/")]
    other = [e for e in endpoints if e not in internal and e not in public]

    summary = {
        "total": len(endpoints),
        "api_v1": len(public),
        "internal_v1": len(internal),
        "other": len(other),
        "controllers": sorted({str(e["controller"]) for e in endpoints}),
        "endpoints": endpoints,
    }

    (OUT / "api-contract-inventory.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    lines = [
        "# Java HTTP 契约清单",
        "",
        "由 `collect_api_contract.py` 从控制器源码静态解析生成；行为样本仍需运行 Java 采集。",
        "",
        f"- 总计：**{len(endpoints)}** 个方法映射",
        f"- `/api/v1`：{len(public)}",
        f"- `/internal/v1`：{len(internal)}",
        f"- 其他：{len(other)}",
        "",
        "| # | 方法 | 路径 | 控制器 | 源位置 |",
        "| ---: | --- | --- | --- | --- |",
    ]
    for index, endpoint in enumerate(endpoints, start=1):
        lines.append(
            f"| {index} | {endpoint['method']} | `{endpoint['path']}` | "
            f"{endpoint['controller']} | {endpoint['source']}:{endpoint['line']} |"
        )
    lines.append("")
    (OUT / "api-contract-inventory.md").write_text("\n".join(lines), encoding="utf-8")

    print(
        f"total={len(endpoints)} api_v1={len(public)} internal_v1={len(internal)} other={len(other)}"
    )
    return 0 if len(endpoints) == 100 else 1


if __name__ == "__main__":
    raise SystemExit(main())