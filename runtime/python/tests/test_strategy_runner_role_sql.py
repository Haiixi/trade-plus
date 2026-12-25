"""runtime_sandbox 角色授权回归（不依赖真实数据库）。

线上缺陷：``db.insert_signals`` 使用 ``INSERT ... ON CONFLICT DO NOTHING``，
PostgreSQL 做冲突判定时还要求冲突键列的 ``SELECT`` 权限；只授 ``INSERT`` 会让
runner 每轮 sweep 报 ``permission denied for table signals``。

但冲突判定只需冲突键列的读权，整表 ``SELECT`` 会让 runner 读到 ``payload``
（信号正文，跨用户数据）等其余列，超出最小权限。这里直接校验 bootstrap 脚本
的授权语句：signals 保留 ``INSERT`` + 冲突键列级 ``SELECT``，且不存在表级
``SELECT``，避免过宽授权回退。
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
ROLE_SQL = (
    REPO_ROOT
    / "tradepulse-bootstrap"
    / "scripts"
    / "create_runtime_sandbox_role.sql"
)
RUNNER_DB_PY = (
    REPO_ROOT
    / "runtime"
    / "python"
    / "tradepulse_runtime"
    / "strategy_runner"
    / "db.py"
)

_GRANT_RE = re.compile(
    r"^GRANT\s+(?P<privileges>.+?)\s+"
    r"ON\s+(?P<kind>TABLE|SEQUENCE|DATABASE|SCHEMA)\s+"
    r"(?P<objects>.+?)\s+TO\s+(?P<role>\w+)\s*;",
    re.IGNORECASE,
)
_PRIVILEGE_RE = re.compile(r"^(?P<privilege>[A-Za-z]+)(?:\s*\((?P<columns>[^)]*)\))?$")
_SQL_LITERAL_RE = re.compile(r'"""(?P<body>.*?)"""', re.DOTALL)
_INSERT_ON_CONFLICT_RE = re.compile(
    r"INSERT\s+INTO\s+(?P<table>\w+).*?"
    r"ON\s+CONFLICT\s*\((?P<columns>[^)]*)\)",
    re.IGNORECASE | re.DOTALL,
)


def _split_top_level(text: str) -> list[str]:
    """按顶层逗号切分，忽略括号内的逗号（列清单）。"""
    parts: list[str] = []
    buffer: list[str] = []
    depth = 0
    for char in text:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            parts.append("".join(buffer).strip())
            buffer = []
            continue
        buffer.append(char)
    parts.append("".join(buffer).strip())
    return [part for part in parts if part]


def _parse_grants() -> tuple[
    dict[tuple[str, str], set[str]], dict[str, dict[str, set[str]]]
]:
    """解析脚本中授给 runtime_sandbox 的权限。

    返回 ``(表级权限, 列级权限)``：表级为 ``{(对象类型, 对象名): 权限集合}``，
    列级为 ``{表名: {列名: 权限集合}}``。
    """
    table_privileges: dict[tuple[str, str], set[str]] = {}
    column_privileges: dict[str, dict[str, set[str]]] = {}
    for raw in ROLE_SQL.read_text(encoding="utf-8").splitlines():
        # 注释中的样例语句不参与匹配
        line = raw.split("--", 1)[0].strip()
        if not line.upper().startswith("GRANT "):
            continue
        match = _GRANT_RE.match(line)
        assert match, f"unparsed GRANT line: {line}"
        if match.group("role").lower() != "runtime_sandbox":
            continue
        kind = match.group("kind").upper()
        objects = [name.strip().lower() for name in match.group("objects").split(",")]
        for privilege_text in _split_top_level(match.group("privileges")):
            privilege_match = _PRIVILEGE_RE.match(privilege_text)
            assert privilege_match, f"unparsed privilege: {privilege_text!r}"
            privilege = privilege_match.group("privilege").upper()
            columns_text = privilege_match.group("columns")
            for name in objects:
                if columns_text is None:
                    table_privileges.setdefault((kind, name), set()).add(privilege)
                    continue
                table_columns = column_privileges.setdefault(name, {})
                for column in columns_text.split(","):
                    column = column.strip().lower()
                    if column:
                        table_columns.setdefault(column, set()).add(privilege)
    return table_privileges, column_privileges


def _granted_privileges() -> dict[tuple[str, str], set[str]]:
    """脚本中授给 runtime_sandbox 的表级权限：{(对象类型, 对象名): 权限集合}。"""
    return _parse_grants()[0]


def _column_privileges() -> dict[str, dict[str, set[str]]]:
    """脚本中授给 runtime_sandbox 的列级权限：{表名: {列名: 权限集合}}。"""
    return _parse_grants()[1]


def _select_columns(table: str) -> set[str]:
    """脚本中通过列级 SELECT 授权的列集合。"""
    return {
        column
        for column, privileges in _column_privileges().get(table, {}).items()
        if "SELECT" in privileges
    }


def _on_conflict_writes() -> dict[str, set[str]]:
    """从 db.py 解析 ``INSERT INTO <表> ... ON CONFLICT (<列>)``：{表名: 冲突键列}。"""
    source = RUNNER_DB_PY.read_text(encoding="utf-8")
    writes: dict[str, set[str]] = {}
    # 只解析 SQL 字面量（"""…"""），避免把 docstring 里提到的 ON CONFLICT
    # 当成真的写入语句。
    for literal in _SQL_LITERAL_RE.finditer(source):
        body = literal.group("body")
        for match in _INSERT_ON_CONFLICT_RE.finditer(body):
            table = match.group("table").lower()
            columns = {
                column.strip().strip('"').lower()
                for column in match.group("columns").split(",")
                if column.strip()
            }
            writes.setdefault(table, set()).update(columns)
    return writes


def _has_column_select(privileges_text: str) -> bool:
    """权限清单里是否含带列清单的 SELECT（如 ``SELECT (a, b)``）。"""
    for part in _split_top_level(privileges_text):
        match = _PRIVILEGE_RE.match(part)
        if match and match.group("privilege").upper() == "SELECT":
            if match.group("columns") is not None:
                return True
    return False


def test_signals_grant_is_column_level_select_only():
    """signals：保留 INSERT，不得有表级 SELECT；列级 SELECT 恰好覆盖冲突键列。"""
    table_privileges = _granted_privileges()
    column_privileges = _column_privileges()
    conflict_columns = _on_conflict_writes().get("signals", set())

    assert conflict_columns, "db.py has no ON CONFLICT upsert for signals"
    assert ("TABLE", "signals") in table_privileges
    assert "INSERT" in table_privileges[("TABLE", "signals")]
    # 整表 SELECT 会暴露 payload（信号正文），必须收回
    assert "SELECT" not in table_privileges[("TABLE", "signals")]
    # 列级 SELECT 恰好覆盖 ON CONFLICT 冲突键列
    assert _select_columns("signals") == conflict_columns
    assert all(
        "SELECT" in privileges
        for privileges in column_privileges["signals"].values()
    )


def test_signals_select_revoked_before_column_grant():
    """脚本先 REVOKE signals 的整表 SELECT，再授列级 SELECT（幂等且防回退）。"""
    lines = [
        raw.split("--", 1)[0].strip()
        for raw in ROLE_SQL.read_text(encoding="utf-8").splitlines()
    ]
    revoke_re = re.compile(
        r"^REVOKE\s+SELECT\s+ON\s+TABLE\s+signals\s+FROM\s+runtime_sandbox\s*;",
        re.IGNORECASE,
    )
    revoke_indexes = [i for i, line in enumerate(lines) if revoke_re.match(line)]
    grant_indexes: list[int] = []
    for i, line in enumerate(lines):
        if not line.upper().startswith("GRANT "):
            continue
        match = _GRANT_RE.match(line)
        if not match or match.group("role").lower() != "runtime_sandbox":
            continue
        objects = {name.strip().lower() for name in match.group("objects").split(",")}
        if "signals" in objects and _has_column_select(match.group("privileges")):
            grant_indexes.append(i)

    assert len(revoke_indexes) == 1, "signals must be REVOKEd exactly once"
    assert grant_indexes, "signals column-level SELECT grant is missing"
    assert revoke_indexes[0] < grant_indexes[0], (
        "REVOKE SELECT ON TABLE signals must precede the column-level grant"
    )


def test_indicator_and_zone_grants_present():
    """指标源读取与区域写入路径的授权（含序列）不能缺失。"""
    privileges = _granted_privileges()

    assert ("TABLE", "custom_indicators") in privileges
    assert "SELECT" in privileges[("TABLE", "custom_indicators")]
    assert ("TABLE", "zones") in privileges
    assert privileges[("TABLE", "zones")] >= {"SELECT", "INSERT", "UPDATE"}
    assert ("SEQUENCE", "zones_id_seq") in privileges
    assert privileges[("SEQUENCE", "zones_id_seq")] >= {"USAGE", "SELECT"}
    # signals 的 INSERT 依赖序列，授权保持
    assert ("SEQUENCE", "signals_id_seq") in privileges
    assert privileges[("SEQUENCE", "signals_id_seq")] >= {"USAGE", "SELECT"}


def test_on_conflict_tables_can_select_conflict_keys():
    """db.py 中每个 ON CONFLICT 写入表，脚本必须授予冲突键列的 SELECT。

    表级 SELECT 或列级 SELECT 均可，但冲突键列必须全部可读。
    """
    writes = _on_conflict_writes()
    assert writes, "db.py has no ON CONFLICT writes"
    table_privileges = _granted_privileges()

    missing: list[tuple[str, list[str]]] = []
    for table, columns in sorted(writes.items()):
        if "SELECT" in table_privileges.get(("TABLE", table), set()):
            continue
        unreadable = columns - _select_columns(table)
        if unreadable:
            missing.append((table, sorted(unreadable)))
    assert missing == [], f"ON CONFLICT tables missing SELECT on conflict keys: {missing}"


def test_execution_task_cursors_grant_present():
    """runner 进度游标表：授权 SELECT/INSERT/UPDATE，且可被 _GRANT_RE 解析。"""
    text = ROLE_SQL.read_text(encoding="utf-8")
    grant_lines = []
    for raw in text.splitlines():
        line = raw.split("--", 1)[0].strip()
        if not line.upper().startswith("GRANT "):
            continue
        if "execution_task_cursors" not in line:
            continue
        grant_lines.append(line)
        match = _GRANT_RE.match(line)
        assert match, f"unparsed GRANT line: {line}"
        assert match.group("role").lower() == "runtime_sandbox"

    assert grant_lines, "execution_task_cursors grant is missing"
    privileges = _granted_privileges()
    assert ("TABLE", "execution_task_cursors") in privileges
    assert privileges[("TABLE", "execution_task_cursors")] >= {
        "SELECT",
        "INSERT",
        "UPDATE",
    }


def test_strategy_evaluations_grant_present():
    """按策略评估事实表：ON CONFLICT 写入需要表级 SELECT/INSERT/UPDATE。"""
    privileges = _granted_privileges()

    assert ("TABLE", "strategy_evaluations") in privileges
    assert privileges[("TABLE", "strategy_evaluations")] >= {
        "SELECT",
        "INSERT",
        "UPDATE",
    }


def test_db_name_defaults_to_tradepulse():
    """隔离库可用 -v db_name 覆盖；未设置时默认 tradepulse。"""
    text = ROLE_SQL.read_text(encoding="utf-8")

    assert re.search(r"^\\if :\{\?db_name\}$", text, re.MULTILINE)
    assert re.search(r"^\\set db_name 'tradepulse'$", text, re.MULTILINE)
    assert re.search(
        r'^GRANT CONNECT ON DATABASE :"db_name" TO runtime_sandbox;$',
        text,
        re.MULTILINE,
    )
