"""Transpile a Pine Script v5 indicator subset into custom-indicator Python source.

Design: docs/superpowers/specs/2026-10-14-indicator-transpile-design.md

Pipeline: line-oriented tokenizer (with continuation) → statement/expression parser →
lowering (inputs / ta.* / math.* / elementwise semantics) → codegen (helpers emitted
on demand, no imports — must run inside the restricted indicator sandbox).

The generated source is verified with :func:`validate_source` (includes the synthetic
dry-run) before being reported as OK.
"""

from __future__ import annotations

import re
from typing import Any

from tradepulse_runtime.indicator_compute import (
    MAX_SOURCE_BYTES,
    _RESERVED_PARAM_KEYS,
    validate_source,
)

MAX_PARAMS = 8
MAX_PLOTS = 6


class TranspileError(Exception):
    """转译诊断：尽量带源行与列（列号 1 起，按字符计）。

    列号只在能确定出错 token 时给出；无法定位时退回 "line L: ..."，不要编造列号。
    """

    def __init__(self, message: str, line: int | None = None, column: int | None = None):
        if line and column:
            text = f"line {line}, column {column}: {message}"
        elif line:
            text = f"line {line}: {message}"
        else:
            text = message
        super().__init__(text)
        self.message = message
        self.line = line
        self.column = column


# ---------------------------------------------------------------------------
# Tokenizer

_TOKEN_RE = re.compile(
    r"""
      (?P<hex>\#[0-9a-fA-F]{3,8})
    | (?P<num>\d+\.\d+(?:[eE][+-]?\d+)?|\.\d+|\d+(?:[eE][+-]?\d+)?)
    | (?P<id>[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)
    | (?P<str>"[^"\n]*"|'[^'\n]*')
    | (?P<op>==|!=|<=|>=|:=|=>|[-+*/%<>=?:(),\[\]])
    | (?P<ws>[ \t]+)
    """,
    re.X,
)

_CONTINUATION_OPS = frozenset({"+", "-", "*", "/", "%", "?", ",", ":"})


def _strip_comment_scan(line: str) -> str:
    in_str = False
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == '"':
            in_str = not in_str
        elif not in_str and ch == "/" and line.startswith("//", i):
            return line[:i]
        i += 1
    return line


def _tokenize_line(line: str, lineno: int) -> tuple[list[tuple[str, str]], list[tuple[int, int]]]:
    """切词；同时返回每个 token 的 (物理行, 列) —— 诊断要能指到源位置。"""
    tokens: list[tuple[str, str]] = []
    positions: list[tuple[int, int]] = []
    pos = 0
    while pos < len(line):
        m = _TOKEN_RE.match(line, pos)
        if not m:
            raise TranspileError(f"unexpected character {line[pos]!r}", lineno, pos + 1)
        start = m.start()
        pos = m.end()
        kind = m.lastgroup
        if kind == "ws":
            continue
        tokens.append((kind, m.group()))
        positions.append((lineno, start + 1))
    return tokens, positions


def _statements(source: str) -> list[tuple[int, list[tuple[str, str]], list[tuple[int, int]]]]:
    """按逻辑行聚合（括号未闭合或尾随运算符则续行）。

    每个语句返回 (起始行, tokens, 逐 token 的 (物理行, 列))，列信息用于诊断。
    """
    raw = source.splitlines()
    if len(raw) > 20_000:
        raise TranspileError("too many lines (max 20000)")
    stmts: list[tuple[int, list[tuple[str, str]], list[tuple[int, int]]]] = []
    buf: list[tuple[str, str]] = []
    buf_pos: list[tuple[int, int]] = []
    buf_line = 1
    depth = 0
    total_tokens = 0
    last_first_token = ""
    for idx, raw_line in enumerate(raw, start=1):
        line = _strip_comment_scan(raw_line).rstrip()
        if not line.strip():
            continue
        tokens, positions = _tokenize_line(line, idx)
        indented = line[:1] in (" ", "\t")
        if not buf:
            buf_line = idx
            if indented:
                first = tokens[0][1] if tokens else ""
                if last_first_token == "type":
                    raise TranspileError(
                        "type (UDT) 自定义类型不在 v1 子集（此类脚本建议等 Phase B LLM 通道）",
                        idx,
                        positions[0][1] if positions else None,
                    )
                if first in {"if", "for", "while", "switch", "else"}:
                    raise TranspileError(
                        f"statement blocks ({first}) are outside the v1 subset",
                        idx,
                        positions[0][1] if positions else None,
                    )
                raise TranspileError(
                    "unexpected indented line (blocks are outside the v1 subset)",
                    idx,
                    positions[0][1] if positions else None,
                )
        # buf 非空时的缩进行是合法续行（Pine 约定），直接并入（深度增量维护，避免 O(n²)）
        total_tokens += len(tokens)
        if total_tokens > 100_000:
            raise TranspileError("source too large to transpile (token limit)", idx)
        buf.extend(tokens)
        buf_pos.extend(positions)
        for kind_i, val_i in tokens:
            if kind_i != "op":
                continue
            if val_i in "([":
                depth += 1
            elif val_i in ")]":
                depth -= 1
        if depth > 0:
            continue
        if buf and buf[-1][0] == "op" and buf[-1][1] in _CONTINUATION_OPS:
            continue
        stmts.append((buf_line, buf, buf_pos))
        last_first_token = buf[0][1] if buf and buf[0][0] == "id" else ""
        buf = []
        buf_pos = []
    if buf:
        if depth > 0 or (buf[-1][0] == "op" and buf[-1][1] in _CONTINUATION_OPS):
            raise TranspileError("unterminated statement", buf_line, buf_pos[0][1] if buf_pos else None)
        stmts.append((buf_line, buf, buf_pos))
    return stmts


def _net_depth(tokens: list[tuple[str, str]]) -> int:
    depth = 0
    for kind, val in tokens:
        if kind != "op":
            continue
        if val in "([":
            depth += 1
        elif val in ")]":
            depth -= 1
    return depth


# ---------------------------------------------------------------------------
# Parser → 轻量 AST（tuple 形式）

# ('num', value) ('str', value) ('id', name) ('call', name, args, named)
# ('bin', op, l, r) ('un', op, e) ('ternary', c, a, b) ('index', base, n)
# ('list', items)
# args: list[ast]

class _Parser:
    def __init__(
        self,
        tokens: list[tuple[str, str]],
        line: int,
        positions: list[tuple[int, int]] | None = None,
    ):
        self.tokens = tokens
        self.pos = 0
        self.line = line
        self.positions = positions or []

    def err(self, message: str, index: int | None = None) -> TranspileError:
        """把当前（或指定）token 的源行列带进诊断。"""
        idx = self.pos if index is None else index
        if 0 <= idx < len(self.positions):
            tok_line, tok_col = self.positions[idx]
            return TranspileError(message, tok_line or self.line, tok_col)
        return TranspileError(message, self.line)

    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def next(self) -> tuple[str, str]:
        tok = self.peek()
        if tok is None:
            raise self.err("unexpected end of statement", len(self.tokens) - 1)
        self.pos += 1
        return tok

    def expect_op(self, op: str) -> None:
        kind, val = self.next()
        if kind != "op" or val != op:
            raise self.err(f"expected {op!r}, got {val!r}", self.pos - 1)

    def at_end(self) -> bool:
        return self.pos >= len(self.tokens)

    # expression grammar --------------------------------------------------
    def expr(self):
        return self.ternary()

    def ternary(self):
        cond = self.or_()
        if self._match_op("?"):
            a = self.ternary()
            self.expect_op(":")
            b = self.ternary()
            return ("ternary", cond, a, b)
        return cond

    def _match_op(self, op: str) -> bool:
        tok = self.peek()
        if tok and tok[0] == "op" and tok[1] == op:
            self.pos += 1
            return True
        return False

    def or_(self):
        node = self.and_()
        while self._match_id("or"):
            node = ("bin", "or", node, self.and_())
        return node

    def and_(self):
        node = self.not_()
        while self._match_id("and"):
            node = ("bin", "and", node, self.not_())
        return node

    def _match_id(self, name: str) -> bool:
        tok = self.peek()
        if tok and tok[0] == "id" and tok[1] == name:
            self.pos += 1
            return True
        return False

    def not_(self):
        if self._match_id("not"):
            return ("un", "not", self.not_())
        return self.cmp()

    def cmp(self):
        node = self.add()
        while True:
            tok = self.peek()
            if tok and tok[0] == "op" and tok[1] in ("==", "!=", "<", "<=", ">", ">="):
                self.pos += 1
                node = ("bin", tok[1], node, self.add())
            else:
                return node

    def add(self):
        node = self.mul()
        while True:
            tok = self.peek()
            if tok and tok[0] == "op" and tok[1] in ("+", "-"):
                self.pos += 1
                node = ("bin", tok[1], node, self.mul())
            else:
                return node

    def mul(self):
        node = self.unary()
        while True:
            tok = self.peek()
            if tok and tok[0] == "op" and tok[1] in ("*", "/", "%"):
                self.pos += 1
                node = ("bin", tok[1], node, self.unary())
            else:
                return node

    def unary(self):
        if self._match_op("-"):
            return ("un", "neg", self.unary())
        return self.postfix()

    def postfix(self):
        node = self.primary()
        while self._match_op("["):
            index = self.add()
            self.expect_op("]")
            node = ("index", node, index)
        return node

    def primary(self):
        kind, val = self.next()
        if kind == "num":
            return ("num", float(val) if ("." in val or "e" in val or "E" in val) else int(val))
        if kind == "str":
            return ("str", val[1:-1])  # 单/双引号均在词法层归一
        if kind == "hex":
            return ("str", val)  # #RRGGBB 颜色字面量
        if kind == "id":
            if self._match_op("("):
                args, named = self.call_args()
                return ("call", val, args, named)
            return ("id", val)
        if kind == "op" and val == "(":
            node = self.ternary()
            self.expect_op(")")
            return node
        if kind == "op" and val == "[":
            # 仅表达式开头的 [ 是列表字面量；postfix 里的 [ 是历史索引
            if self._match_op("]"):
                raise self.err("empty list literal is outside the v1 subset", self.pos - 1)
            items = [self.ternary()]
            while self._match_op(","):
                items.append(self.ternary())
            self.expect_op("]")
            return ("list", items)
        raise self.err(f"unexpected token {val!r} in expression", self.pos - 1)

    def call_args(self):
        args: list[Any] = []
        named: dict[str, Any] = {}
        if self._match_op(")"):
            return args, named
        while True:
            tok = self.peek()
            nxt = self.tokens[self.pos + 1] if self.pos + 1 < len(self.tokens) else None
            if (
                tok
                and tok[0] == "id"
                and "." not in tok[1]
                and nxt
                and nxt[0] == "op"
                and nxt[1] == "="
            ):
                self.pos += 2
                named[tok[1]] = self.ternary()
            else:
                args.append(self.ternary())
            if self._match_op(","):
                continue
            self.expect_op(")")
            return args, named


# ---------------------------------------------------------------------------
# Lowering + codegen

_BASE_SERIES = ("open", "high", "low", "close", "volume", "hl2", "hlc3", "ohlc4")

_COLORS = {
    "color.red": "#f23645", "color.green": "#089981", "color.blue": "#2962ff",
    "color.orange": "#ff9800", "color.yellow": "#f7c744", "color.purple": "#9c27b0",
    "color.white": "#e0e0e0", "color.black": "#262626", "color.gray": "#787b86",
    "color.aqua": "#00bcd4", "color.lime": "#00e676", "color.maroon": "#8b3a3a",
    "color.fuchsia": "#e040fb", "color.olive": "#808000", "color.teal": "#00897b",
    "color.silver": "#bfbfbf", "color.navy": "#311b92",
}

_TA_MAP = {
    "ta.sma": "_sma", "ta.ema": "_ema", "ta.rma": "_rma", "ta.wma": "_wma",
    "ta.highest": "_highest", "ta.lowest": "_lowest", "ta.stdev": "_stdev",
    "ta.dev": "_dev", "ta.change": "_change", "ta.cum": "_cum",
    "ta.crossover": "_crossover", "ta.crossunder": "_crossunder",
    "ta.cross": "_cross", "ta.barssince": "_barssince",
    "ta.rsi": "_rsi", "ta.stoch": "_stoch",
}

# math.* → (helper 名, 参数个数, Python 表达式；x 为单参、vals 为多参列表)
_MATH_MAP = {
    "math.abs": ("_m_abs", 1, "abs(x)"),
    "math.sqrt": ("_m_sqrt", 1, "math.sqrt(x)"),
    "math.log": ("_m_log", 1, "math.log(x)"),
    "math.exp": ("_m_exp", 1, "math.exp(x)"),
    "math.round": ("_m_round", None, None),  # 特殊：半远离零 + 可选 precision
    "math.floor": ("_m_floor", 1, "math.floor(x)"),
    "math.ceil": ("_m_ceil", 1, "math.ceil(x)"),
    "math.sign": ("_m_sign", 1, "(x > 0) - (x < 0)"),
    "math.pow": ("_m_pow", 2, "x ** y"),
    "math.max": ("_m_max", None, "max(vals)"),
    "math.min": ("_m_min", None, "min(vals)"),
    "math.avg": ("_m_avg", None, "sum(vals) / len(vals)"),
}

_BIN_HELPERS = {
    "+": ("_add", "x + y"), "-": ("_sub", "x - y"), "*": ("_mul", "x * y"),
    "/": ("_div", "x / y if y != 0 else None"), "%": ("_mod", "x % y if y != 0 else None"),
    "==": ("_eq", "x == y"), "!=": ("_ne", "x != y"),
    "<": ("_lt", "x < y"), "<=": ("_le", "x <= y"),
    ">": ("_gt", "x > y"), ">=": ("_ge", "x >= y"),
    "and": ("_and", "bool(x) and bool(y)"), "or": ("_or", "bool(x) or bool(y)"),
}

_SKIP_STATEMENTS = frozenset({
    "bgcolor", "plotshape", "plotchar", "fill", "alertcondition", "alert",
    "barcolor", "hline", "plot", "indicator", "strategy",
    "plotcandle", "plotbar",
})

_HELPER_SOURCES: dict[str, str] = {}


def _helper(name: str, source: str) -> str:
    _HELPER_SOURCES[name] = source.strip()
    return name


_ew2 = '''
def _ew2(a, b, f):
    al = isinstance(a, list)
    bl = isinstance(b, list)
    if al and bl:
        return [None if (x is None or y is None) else f(x, y) for x, y in zip(a, b)]
    if al:
        return [None if x is None else f(x, b) for x in a]
    if bl:
        return [None if y is None else f(a, y) for y in b]
    return None if (a is None or b is None) else f(a, b)
'''

for _op, (_hname, _body) in _BIN_HELPERS.items():
    _helper(_hname, _ew2 + f"\ndef {_hname}(a, b):\n    return _ew2(a, b, lambda x, y: {_body})\n")
_helper("_ew2", _ew2)

_helper("_neg", '''
def _neg(a):
    if isinstance(a, list):
        return [None if x is None else -x for x in a]
    return None if a is None else -a
''')
_helper("_not", '''
def _not(a):
    if isinstance(a, list):
        return [None if x is None else (not x) for x in a]
    return None if a is None else (not a)
''')
_helper("_where", '''
def _where(c, a, b):
    if not isinstance(c, list):
        if c is None:
            return None
        return a if c else b
    al = isinstance(a, list)
    bl = isinstance(b, list)
    out = []
    for i in range(len(c)):
        ci = c[i]
        if ci is None:
            out.append(None)
            continue
        av = a[i] if al else a
        bv = b[i] if bl else b
        out.append(av if ci else bv)
    return out
''')
_helper("_ref", '''
def _ref(a, n):
    if not isinstance(a, list):
        return a
    n = int(n)
    if n <= 0:
        return list(a)
    return [None] * min(n, len(a)) + a[: max(0, len(a) - n)]
''')
_helper("_as_list", '''
def _as_list(x, n):
    return x if isinstance(x, list) else [x] * n
''')
_helper("_nz", '''
def _nz(x, y=0):
    if isinstance(x, list):
        return [y if v is None else v for v in x]
    return y if x is None else x
''')
_helper("_sma", '''
def _sma(a, n):
    n = int(n)
    out = [None] * len(a)
    total = 0.0
    for i in range(len(a)):
        v = a[i]
        if v is None:
            continue
        total += v
        if i >= n:
            total -= a[i - n] if a[i - n] is not None else 0.0
        if i + 1 >= n:
            out[i] = total / n
    return out
''')
_helper("_ema", '''
def _ema(a, n):
    n = int(n)
    out = [None] * len(a)
    if len(a) < n:
        return out
    total = 0.0
    for i in range(n):
        if a[i] is None:
            return out
        total += a[i]
    prev = total / n
    out[n - 1] = prev
    alpha = 2.0 / (n + 1)
    for i in range(n, len(a)):
        if a[i] is None:
            out[i] = None
            continue
        prev = prev + (a[i] - prev) * alpha
        out[i] = prev
    return out
''')
_helper("_rma", '''
def _rma(a, n):
    n = int(n)
    out = [None] * len(a)
    vals = [v for v in a if v is not None]
    if len(a) < n or len(vals) < n:
        return out
    prev = sum(vals[:n]) / n
    first_idx = 0
    seen = 0
    for i in range(len(a)):
        if a[i] is not None:
            seen += 1
            if seen == n:
                first_idx = i
                break
    out[first_idx] = prev
    alpha = 1.0 / n
    for i in range(first_idx + 1, len(a)):
        if a[i] is None:
            out[i] = None
            continue
        prev = prev * (1 - alpha) + a[i] * alpha
        out[i] = prev
    return out
''')
_helper("_wma", '''
def _wma(a, n):
    n = int(n)
    out = [None] * len(a)
    denom = n * (n + 1) / 2.0
    for i in range(n - 1, len(a)):
        window = a[i + 1 - n : i + 1]
        if any(v is None for v in window):
            continue
        total = 0.0
        for j, v in enumerate(window):
            total += v * (j + 1)
        out[i] = total / denom
    return out
''')
_helper("_highest", '''
def _highest(a, n):
    n = int(n)
    out = [None] * len(a)
    for i in range(n - 1, len(a)):
        window = a[i + 1 - n : i + 1]
        if any(v is None for v in window):
            continue
        out[i] = max(window)
    return out
''')
_helper("_lowest", '''
def _lowest(a, n):
    n = int(n)
    out = [None] * len(a)
    for i in range(n - 1, len(a)):
        window = a[i + 1 - n : i + 1]
        if any(v is None for v in window):
            continue
        out[i] = min(window)
    return out
''')
_helper("_stdev", '''
def _stdev(a, n):
    n = int(n)
    out = [None] * len(a)
    for i in range(n - 1, len(a)):
        window = a[i + 1 - n : i + 1]
        if any(v is None for v in window):
            continue
        m = sum(window) / n
        out[i] = (sum((x - m) ** 2 for x in window) / n) ** 0.5
    return out
''')
_helper("_dev", '''
def _dev(a, n):
    n = int(n)
    out = [None] * len(a)
    for i in range(n - 1, len(a)):
        window = a[i + 1 - n : i + 1]
        if any(v is None for v in window):
            continue
        m = sum(window) / n
        out[i] = sum(abs(x - m) for x in window) / n
    return out
''')
_helper("_change", '''
def _change(a):
    return _sub(a, _ref(a, 1))
''')
_helper("_cum", '''
def _cum(a):
    out = []
    total = 0.0
    for v in a:
        if v is not None:
            total += v
        out.append(total)
    return out
''')
_helper("_tr", '''
def _tr(bars):
    out = []
    for i, b in enumerate(bars):
        h = float(b["high"])
        l = float(b["low"])
        if i == 0:
            out.append(h - l)
            continue
        pc = float(bars[i - 1]["close"])
        out.append(max(h - l, abs(h - pc), abs(l - pc)))
    return out
''')
_helper("_atr", '''
def _atr(bars, n):
    return _rma(_tr(bars), n)
''')
_helper("_rsi", '''
def _rsi(a, n):
    n = int(n)
    gains = []
    losses = []
    for i in range(1, len(a)):
        if a[i] is None or a[i - 1] is None:
            gains.append(None)
            losses.append(None)
            continue
        ch = a[i] - a[i - 1]
        gains.append(ch if ch > 0 else 0.0)
        losses.append(-ch if ch < 0 else 0.0)
    ag = _rma(gains, n)
    al = _rma(losses, n)
    out = [None] * len(a)
    def _val(g, l):
        if g is None or l is None:
            return None
        if l == 0:
            return 100.0
        rs = g / l
        return 100.0 - 100.0 / (1.0 + rs)
    for i in range(len(ag)):
        out[i + 1] = _val(ag[i], al[i])
    return out
''')
_helper("_macd", '''
def _macd(a, fast, slow, signal):
    fast = int(fast)
    slow = int(slow)
    signal = int(signal)
    ema_fast = _ema(a, fast)
    ema_slow = _ema(a, slow)
    dif = [None] * len(a)
    for i in range(len(a)):
        if ema_slow[i] is not None and ema_fast[i] is not None:
            dif[i] = ema_fast[i] - ema_slow[i]
    start = slow - 1
    dif_series = dif[start:]
    dea_series = _ema(dif_series, signal)
    dea = [None] * len(a)
    hist = [None] * len(a)
    for i in range(len(dea_series)):
        if dea_series[i] is None:
            continue
        idx = start + i
        dea[idx] = dea_series[i]
        hist[idx] = dif[idx] - dea_series[i]
    return dif, dea, hist
''')
_helper("_supertrend", '''
def _supertrend(h, l, c, factor, period):
    period = int(period)
    factor = float(factor)
    tr = [None] * len(c)
    for i in range(len(c)):
        if i == 0:
            tr[i] = h[i] - l[i]
        else:
            tr[i] = max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
    atr = _rma(tr, period)
    upper = [None] * len(c)
    lower = [None] * len(c)
    st = [None] * len(c)
    direction = [None] * len(c)
    prev_upper = None
    prev_lower = None
    prev_dir = 1
    for i in range(len(c)):
        if atr[i] is None:
            continue
        hl2 = (h[i] + l[i]) / 2.0
        basic_upper = hl2 + factor * atr[i]
        basic_lower = hl2 - factor * atr[i]
        if prev_upper is None:
            final_upper = basic_upper
            final_lower = basic_lower
            d = -1 if c[i] > final_upper else 1
        else:
            final_upper = basic_upper if (basic_upper < prev_upper or c[i - 1] > prev_upper) else prev_upper
            final_lower = basic_lower if (basic_lower > prev_lower or c[i - 1] < prev_lower) else prev_lower
            if prev_dir == 1:
                d = -1 if c[i] > final_upper else 1
            else:
                d = 1 if c[i] < final_lower else -1
        upper[i] = final_upper
        lower[i] = final_lower
        st[i] = final_lower if d == -1 else final_upper
        direction[i] = d
        prev_upper = final_upper
        prev_lower = final_lower
        prev_dir = d
    return st, direction
''')
_helper("_heikin_ashi_open", '''
def _heikin_ashi_open(o, h, l, c):
    out = [None] * len(c)
    prev_open = None
    prev_close = None
    for i in range(len(c)):
        if o[i] is None or h[i] is None or l[i] is None or c[i] is None:
            out[i] = None
            continue
        ha_close = (o[i] + h[i] + l[i] + c[i]) / 4.0
        ha_open = ha_close if prev_open is None else (prev_open + prev_close) / 2.0
        out[i] = ha_open
        prev_open = ha_open
        prev_close = ha_close
    return out
''')
_helper("_swing_flags", '''
def _swing_flags(h, l, left, right):
    left = int(left)
    right = int(right)
    ph = [False] * len(h)
    pl = [False] * len(l)
    if left < 0 or right < 0:
        return ph, pl
    for i in range(len(h)):
        lo = i - left
        hi = i + right
        if lo < 0 or hi >= len(h):
            continue
        wh = h[lo:hi + 1]
        wl = l[lo:hi + 1]
        if any(v is None for v in wh + wl):
            continue
        ph[i] = h[i] >= max(wh)
        pl[i] = l[i] <= min(wl)
    return ph, pl
''')
_helper("_security_close", '''
def _security_close(bars, src, tf):
    tf = str(tf).upper().replace(" ", "")
    daily = tf in ("D", "1D")
    minutes = 0
    if not daily:
        if tf.endswith("H") and tf[:-1].isdigit():
            minutes = int(tf[:-1]) * 60
        elif tf.isdigit():
            minutes = int(tf)
        if minutes <= 0:
            raise ValueError("request.security supports D or minute/hour timeframes in the v1 subset")
    out = [None] * len(src)
    current_key = None
    running = None
    previous_close = None
    for i, bar in enumerate(bars):
        open_time = str(bar.get("openTime") or bar.get("open_time") or "")
        if len(open_time) < 16:
            raise ValueError("request.security requires ISO openTime bars")
        if daily:
            key = open_time[:10]
        else:
            hour = int(open_time[11:13])
            minute = int(open_time[14:16])
            key = (open_time[:10], (hour * 60 + minute) // minutes)
        if key != current_key:
            if current_key is not None:
                previous_close = running
            current_key = key
            running = src[i]
        elif src[i] is not None:
            running = src[i]
        out[i] = previous_close
    return out
''')
_helper("_stoch", '''
def _stoch(c, h, l, n):
    n = int(n)
    out = [None] * len(c)
    for i in range(n - 1, len(c)):
        window_h = h[i + 1 - n : i + 1]
        window_l = l[i + 1 - n : i + 1]
        if any(v is None for v in window_h + window_l) or c[i] is None:
            continue
        hh = max(window_h)
        ll = min(window_l)
        out[i] = None if hh == ll else (c[i] - ll) / (hh - ll) * 100.0
    return out
''')
_helper("_vwap", '''
def _vwap(src, vol):
    out = []
    total_pv = 0.0
    total_v = 0.0
    for i in range(len(src)):
        s = src[i]
        v = vol[i]
        if s is None or v is None:
            out.append(None)
            continue
        total_pv += s * v
        total_v += v
        out.append(None if total_v == 0 else total_pv / total_v)
    return out
''')
_helper("_wsum", '''
def _wsum(a, n):
    n = int(n)
    out = [None] * len(a)
    for i in range(n - 1, len(a)):
        window = a[i + 1 - n : i + 1]
        if any(v is None for v in window):
            continue
        out[i] = sum(window)
    return out
''')
_helper("_crossover", '''
def _crossover(a, b):
    prev = _sub(_ref(a, 1), _ref(b, 1))
    cur = _sub(a, b)
    return _ew2(_ew2(prev, cur, lambda x, y: x is not None and y is not None and x <= 0 and y > 0),
                cur, lambda x, y: bool(x) if x is not None else None)
''')
_helper("_crossunder", '''
def _crossunder(a, b):
    prev = _sub(_ref(a, 1), _ref(b, 1))
    cur = _sub(a, b)
    return _ew2(_ew2(prev, cur, lambda x, y: x is not None and y is not None and x >= 0 and y < 0),
                cur, lambda x, y: bool(x) if x is not None else None)
''')
_helper("_cross", '''
def _cross(a, b):
    up = _crossover(a, b)
    down = _crossunder(a, b)
    return _ew2(up, down, lambda x, y: (x is not None and x) or (y is not None and y) if (x is not None or y is not None) else None)
''')
_helper("_barssince", '''
def _barssince(cond):
    out = []
    last = None
    for i, v in enumerate(cond):
        if v is not None and v:
            last = i
        out.append(None if last is None else float(i - last))
    return out
''')
_helper("_offset", '''
def _offset(a, n):
    if isinstance(n, list):
        raise ValueError("plot(offset=) 必须是整数，不能是逐 bar 序列")
    n = int(n)
    if n == 0:
        return list(a)
    # Pine 语义：负 offset 向过去（左）位移，正 offset 向未来（右）位移；超出 bars 范围的部分丢弃
    if n > 0:
        return [None] * min(n, len(a)) + list(a[: max(0, len(a) - n)])
    return list(a[-n:]) + [None] * min(-n, len(a))
''')
# math.round 特殊实现（Pine 半远离零；可选 precision）
_HELPER_SOURCES["_m_round"] = """
def _m_round(a, b=0):
    def _one(x, p=0):
        if x is None:
            return None
        scale = 10 ** int(p)
        v = x * scale
        r = math.floor(v + 0.5) if v >= 0 else math.ceil(v - 0.5)
        return r / scale
    if isinstance(a, list):
        return [_one(x, b if not isinstance(b, list) else b[i]) for i, x in enumerate(a)]
    if isinstance(b, list):
        return [_one(a, p) for p in b]
    return _one(a, b)
""".strip()

for _mname, (_fh, _argc, _pyexpr) in _MATH_MAP.items():
    if _fh == "_m_round":
        continue
    if _argc == 1:
        _helper(
            _fh,
            f"""
def {_fh}(a):
    if isinstance(a, list):
        return [None if x is None else ({_pyexpr}) for x in a]
    return None if a is None else ({_pyexpr})
""",
        )
    elif _argc == 2:
        _helper(
            _fh,
            f"""
def {_fh}(a, b):
    return _ew2(a, b, lambda x, y: {_pyexpr})
""",
        )
    else:
        _helper(
            _fh,
            f"""
def {_fh}(*args):
    def _one(vals):
        if any(v is None for v in vals):
            return None
        return {_pyexpr}
    if all(isinstance(v, list) for v in args):
        return [_one(vs) for vs in zip(*args)]
    if any(isinstance(v, list) for v in args):
        n = max(len(v) for v in args if isinstance(v, list))
        return [_one([v[i] if isinstance(v, list) else v for v in args]) for i in range(n)]
    return _one(list(args))
""",
        )


def _sanitize_key(raw: str, fallback: str) -> str:
    key = re.sub(r"[^A-Za-z0-9_]", "_", raw.strip().lower()).strip("_")[:64].strip("_")
    if not key:
        key = fallback
    if key[0].isdigit():
        key = "p_" + key
    return key


class _CodeGen:
    def __init__(self):
        self.period_values: list[float] = []
        self.used_helpers: set[str] = set()
        self.warnings: list[str] = []
        self.params: list[dict[str, Any]] = []
        self.param_keys: set[str] = set()
        self.series_outputs: list[dict[str, Any]] = []
        self.body: list[str] = []
        self.base_series: set[str] = set()
        self.warmup = 250
        self.overlay = False
        self.title: str | None = None
        self.known_vars: set[str] = set()
        self.plot_count = 0
        # 当前语句的源位置：诊断（未知标识符/未知函数等）要能指到行列。
        self.line: int | None = None
        self.tokens: list[tuple[str, str]] = []
        self.positions: list[tuple[int, int]] = []

    # ------------------------------------------------------------------
    def fail(self, message: str, needle: str | None = None) -> TranspileError:
        """构造带源行列的诊断：能在本语句里找到该 token 时用它的列。"""
        if self.line is None:
            return TranspileError(message)
        if needle:
            for idx, (_kind, val) in enumerate(self.tokens):
                if val == needle and idx < len(self.positions):
                    tok_line, tok_col = self.positions[idx]
                    return TranspileError(message, tok_line or self.line, tok_col)
        if self.positions:
            tok_line, tok_col = self.positions[0]
            return TranspileError(message, tok_line or self.line, tok_col)
        return TranspileError(message, self.line)

    # ------------------------------------------------------------------
    def warn(self, message: str, line: int | None = None) -> None:
        self.warnings.append(f"line {line}: {message}" if line else message)

    def helper(self, name: str) -> str:
        if name not in _HELPER_SOURCES:
            raise TranspileError(f"internal: unknown helper {name}")
        self.used_helpers.add(name)
        return name

    def base_series_expr(self, name: str, line: int) -> str:
        if name not in _BASE_SERIES:
            raise TranspileError(f"unknown series {name!r}", line)
        self.base_series.add(name)
        return name

    # ------------------------------------------------------------------
    def emit_expr(self, node, line: int) -> str:
        kind = node[0]
        if kind == "num":
            return repr(node[1])
        if kind == "str":
            return repr(node[1])
        if kind == "list":
            return "[" + ", ".join(self.emit_expr(item, line) for item in node[1]) + "]"
        if kind == "id":
            return self.emit_id(node[1], line)
        if kind == "un":
            return f"{self.helper('_neg' if node[1] == 'neg' else '_not')}({self.emit_expr(node[2], line)})"
        if kind == "bin":
            op = node[1]
            hname, _ = _BIN_HELPERS[op]
            self.helper(hname)
            return f"{hname}({self.emit_expr(node[2], line)}, {self.emit_expr(node[3], line)})"
        if kind == "ternary":
            self.helper("_where")
            return (
                f"_where({self.emit_expr(node[1], line)}, "
                f"{self.emit_expr(node[2], line)}, {self.emit_expr(node[3], line)})"
            )
        if kind == "index":
            self.helper("_ref")
            return f"_ref({self.emit_expr(node[1], line)}, {self.emit_expr(node[2], line)})"
        if kind == "call":
            return self.emit_call(node, line)
        raise self.fail(f"unsupported expression node {kind}")

    def emit_id(self, name: str, line: int) -> str:
        if name in ("true", "false"):
            return "True" if name == "true" else "False"
        if name == "na":
            return "None"
        if name in _BASE_SERIES:
            return self.base_series_expr(name, line)
        if name in _COLORS:
            return repr(_COLORS[name])
        if name in self.known_vars:
            return f"u_{name}"
        if name.startswith(("request.", "strategy.", "label.", "table.", "box.", "array.", "matrix.")):
            raise self.fail(f"{name} is outside the v1 subset", name)
        raise self.fail(f"unknown identifier {name!r}", name)

    def emit_call(self, node, line: int) -> str:
        _, name, args, named = node
        if name.startswith("input"):
            return self.emit_input(node, line)
        if name == "color.new":
            if not args:
                raise TranspileError("color.new requires arguments", line)
            if len(args) >= 2 and not (args[1][0] == "num" and args[1][1] == 0):
                self.warn("color.new 的透明度被忽略", line)
            return self.emit_expr(args[0], line)
        if name in ("nz", "fixnan"):
            self.helper("_nz")
            if args:
                return f"_nz({self.emit_expr(args[0], line)}{', ' + self.emit_expr(args[1], line) if len(args) > 1 else ''})"
            raise TranspileError("nz requires an argument", line)
        if name in _TA_MAP:
            hname = self.helper(_TA_MAP[name])
            if not args:
                raise TranspileError(f"{name} requires arguments", line)
            for length_arg in args[1:]:
                self._note_period(length_arg)
            return f"{hname}({', '.join(self.emit_expr(a, line) for a in args)})"
        if name == "ta.tr":
            self.helper("_tr")
            if args:
                self.warn("ta.tr 参数被忽略（按 tr 处理）", line)
            return "_tr(bars)"
        if name == "ta.atr":
            self.helper("_atr")
            if len(args) != 1:
                raise TranspileError("ta.atr(length) requires one argument", line)
            self._note_period(args[0])
            return f"_atr(bars, {self.emit_expr(args[0], line)})"
        if name == "ta.macd":
            self.helper("_macd")
            if len(args) != 4:
                raise TranspileError("ta.macd(source, fast, slow, signal) requires 4 arguments", line)
            for length_arg in args[1:]:
                self._note_period(length_arg)
            return f"_macd({', '.join(self.emit_expr(a, line) for a in args)})"
        if name == "ta.supertrend":
            if len(args) != 2:
                raise TranspileError("ta.supertrend(factor, atrPeriod) requires 2 arguments", line)
            if args[0][0] == "call" and args[0][1] == "ta.atr":
                raise TranspileError(
                    "ta.supertrend(factor, atrPeriod) does not accept an ATR series as factor; "
                    "ta.supertrend(ta.atr(...), ...) is outside the v1 subset",
                    line,
                )
            self.helper("_supertrend")
            self.base_series.update(("high", "low", "close"))
            self._note_period(args[1])
            return (
                f"_supertrend(high, low, close, "
                f"{self.emit_expr(args[0], line)}, {self.emit_expr(args[1], line)})"
            )
        if name == "_heikin_ashi_open":
            self.helper("_heikin_ashi_open")
            self.base_series.update(("open", "high", "low", "close"))
            return (
                "_heikin_ashi_open("
                + ", ".join(self.emit_expr(arg, line) for arg in args)
                + ")"
            )
        if name == "_swing_flags":
            self.helper("_swing_flags")
            self.base_series.update(("high", "low"))
            return (
                "_swing_flags("
                + ", ".join(self.emit_expr(arg, line) for arg in args)
                + ")"
            )
        if name == "ta.vwap":
            if len(args) != 1:
                raise TranspileError("ta.vwap(source) requires one argument", line)
            self.helper("_vwap")
            self.helper("_as_list")
            self.base_series.add("volume")
            self.warn(
                "ta.vwap 从加载窗口首根 K 线开始累计（不按交易日重置），与 TradingView 的 session 锚点结果不同",
                line,
            )
            return f"_vwap(_as_list({self.emit_expr(args[0], line)}, len(bars)), volume)"
        if name in _MATH_MAP:
            hname, argc, _pyexpr = _MATH_MAP[name]
            self.helper(hname)
            if argc is not None and len(args) != argc:
                raise TranspileError(f"{name} requires {argc} arguments", line)
            if not args:
                raise TranspileError(f"{name} requires arguments", line)
            return f"{hname}({', '.join(self.emit_expr(a, line) for a in args)})"
        if name in ("math.sum", "ta.sum"):
            if len(args) != 2:
                raise TranspileError(f"{name}(source, length) requires 2 arguments", line)
            self.helper("_wsum")
            self._note_period(args[1])
            return f"_wsum({self.emit_expr(args[0], line)}, {self.emit_expr(args[1], line)})"
        if name == "request.security":
            column = None
            for index, (_, token_value) in enumerate(self.tokens or []):
                if token_value in ("request", name):
                    if index < len(self.positions or []):
                        column = self.positions[index][1]
                    break
            if len(args) != 3:
                raise TranspileError(
                    "request.security(symbol, timeframe, source) requires 3 arguments",
                    line,
                    column,
                )
            if args[1][0] == "str" and not _security_tf_ok(args[1][1]):
                raise TranspileError(
                    "request.security supports daily or minute/hour timeframes in the v1 subset",
                    line,
                    column,
                )
            self.helper("_security_close")
            self.base_series.add("close")
            return (
                f"_security_close(bars, {self.emit_expr(args[2], line)}, "
                f"{self.emit_expr(args[1], line)})"
            )
        if name.startswith(("request.", "strategy.", "label.", "table.", "box.", "array.", "matrix.")):
            raise self.fail(f"{name} is outside the v1 subset", name)
        raise self.fail(f"unsupported function {name}", name)

    def _note_period(self, node) -> None:
        if node[0] == "num" and isinstance(node[1], (int, float)) and node[1] >= 2:
            self.period_values.append(float(node[1]))
        elif node[0] == "id":
            for spec in self.params:
                if spec["key"] == _sanitize_key(node[1], "p"):
                    self.period_values.append(float(spec["default"]))

    def emit_input(self, node, line: int) -> str:
        _, name, args, named = node
        if not args:
            raise TranspileError(f"{name} requires a default value", line)
        default = args[0]
        if name == "input.source":
            self.warn("input.source 固定为默认序列（close 等），不可在面板切换", line)
            return self.emit_expr(default, line)
        if name in ("input.bool", "input.string", "input.timeframe", "input.symbol", "input.color", "input.time"):
            self.warn(f"{name} 按常量处理（默认值固定）", line)
            return self.emit_expr(default, line)
        if name in ("input.int", "input.float") or name == "input":
            if default[0] != "num":
                self.warn(f"{name} 默认值非数值，按常量处理", line)
                return self.emit_expr(default, line)
            var_key = self._pending_input_var
            if var_key is None:
                raise TranspileError("input() 只能出现在赋值右侧", line)
            ptype = "int" if name == "input.int" or (
                name == "input" and default[0] == "num" and isinstance(default[1], int)
            ) else "float"
            spec: dict[str, Any] = {
                "key": var_key,
                "type": ptype,
                "default": default[1],
            }
            if "minval" in named and named["minval"][0] == "num":
                spec["min"] = named["minval"][1]
            if "maxval" in named and named["maxval"][0] == "num":
                spec["max"] = named["maxval"][1]
            if "step" in named and named["step"][0] == "num":
                spec["step"] = named["step"][1]
            if var_key.lower() in _RESERVED_PARAM_KEYS:
                raise TranspileError(
                    f"变量名 {var_key!r} 是保留字（instrumentId/interval/limit），请改名", line
                )
            if len(self.params) >= MAX_PARAMS:
                raise TranspileError(f"too many inputs (max {MAX_PARAMS})", line)
            if var_key in self.param_keys:
                raise TranspileError(f"duplicate input variable {var_key!r}", line)
            self.params.append(spec)
            self.param_keys.add(var_key)
            self.period_values.append(float(spec["default"]))
            cast = "int" if ptype == "int" else "float"
            return f'{cast}(ctx["params"]["{var_key}"])'
        raise TranspileError(f"unsupported input {name}", line)

    _pending_input_var: str | None = None


# ---------------------------------------------------------------------------
# Statement processing


def _fmt_value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return repr(v)
    if isinstance(v, float):
        return repr(v)
    return str(v)


# helper 之间的依赖（发射时传递补齐）
_HELPER_DEPS: dict[str, tuple[str, ...]] = {
    "_add": ("_ew2",), "_sub": ("_ew2",), "_mul": ("_ew2",), "_div": ("_ew2",),
    "_mod": ("_ew2",), "_eq": ("_ew2",), "_ne": ("_ew2",), "_lt": ("_ew2",),
    "_le": ("_ew2",), "_gt": ("_ew2",), "_ge": ("_ew2",), "_and": ("_ew2",),
    "_or": ("_ew2",),
    "_change": ("_sub", "_ref"),
    "_crossover": ("_sub", "_ref", "_ew2"),
    "_crossunder": ("_sub", "_ref", "_ew2"),
    "_cross": ("_crossover", "_crossunder"),
    "_atr": ("_rma", "_tr"),
    "_rsi": ("_rma",),
    "_macd": ("_ema",),
    "_supertrend": ("_rma",),
    "_m_pow": ("_ew2",),
}


def _security_tf_ok(raw: Any) -> bool:
    tf = str(raw).upper().replace(" ", "")
    if tf in ("D", "1D"):
        return True
    if tf.endswith("H") and tf[:-1].isdigit():
        return int(tf[:-1]) > 0
    return tf.isdigit() and int(tf) > 0


def transpile(source: str, dialect: str = "AUTO") -> dict[str, Any]:
    """转译外部指标源码为自定义指标 Python 源码；返回 {status, sourceText?, warnings, error?, meta?}。"""
    try:
        return _transpile(source, dialect)
    except TranspileError as ex:
        return {"status": "FAILED", "error": str(ex), "warnings": [], "sourceText": None, "meta": None}
    except RecursionError:
        return {"status": "FAILED", "error": "source too deeply nested", "warnings": [], "sourceText": None, "meta": None}
    except Exception as ex:  # noqa: BLE001 — 转译器内部缺陷不得击穿通道
        return {
            "status": "FAILED",
            "error": f"transpiler internal error: {ex.__class__.__name__}",
            "warnings": [],
            "sourceText": None,
            "meta": None,
        }


def detect_dialect(source: str) -> str:
    if re.search(r"//@version=5", source) or re.search(r"^\s*indicator\s*\(", source, re.M):
        return "PINE_V5"
    return "UNKNOWN"


_HA_OPEN_DECL = re.compile(r"^\s*var\s+(?:float\s+)?haOpen\s*=")
_HA_OPEN_REASSIGN = re.compile(r"^\s*haOpen\s*:=")
_SWING_PH_INIT = re.compile(r"^\s*ph\s*=\s*true\s*$")
_SWING_PL_INIT = re.compile(r"^\s*pl\s*=\s*true\s*$")
_SWING_FOR = re.compile(r"^\s*for\s+i\s*=\s*0\s+to\s+right\s*$")
_SWING_ASSIGN = re.compile(r"^\s*(ph|pl)\s*:=")


def _rewrite_heikin_ashi(source: str) -> tuple[str, bool]:
    """把标准 Heikin Ashi ``var haOpen`` + ``haOpen :=`` 模式降为共享 helper。

    通用 ``:=`` 仍不在 v1 子集；本函数只处理 HA 的递归开盘价写法。
    """
    lines = source.splitlines(keepends=True)
    if not any(_HA_OPEN_DECL.match(line) for line in lines):
        return source, False
    if not any(_HA_OPEN_REASSIGN.match(line) for line in lines):
        return source, False
    rewritten = []
    inserted = False
    for line in lines:
        if _HA_OPEN_DECL.match(line):
            rewritten.append("haOpen = _heikin_ashi_open(open, high, low, close)\n")
            inserted = True
            continue
        if _HA_OPEN_REASSIGN.match(line):
            continue
        rewritten.append(line)
    return "".join(rewritten), inserted


def _rewrite_swing_points(source: str) -> tuple[str, bool]:
    """把 Swing Points 的 ``ph/pl = true`` + ``for i = 0 to right`` 模式降为 helper。

    通用 ``for``/``:=`` 仍不在 v1 子集；本函数只处理摆动高低点确认写法。
    """
    lines = source.splitlines(keepends=True)
    for_idx = None
    for index, line in enumerate(lines):
        if _SWING_FOR.match(line):
            for_idx = index
            break
    if for_idx is None:
        return source, False
    block_end = for_idx + 1
    seen_assign = False
    while block_end < len(lines):
        line = lines[block_end]
        if not line.strip():
            block_end += 1
            continue
        if not line[:1].isspace():
            break
        if _SWING_ASSIGN.match(line):
            seen_assign = True
            block_end += 1
            continue
        break
    if not seen_assign:
        return source, False
    rewritten = []
    for index, line in enumerate(lines):
        if index == for_idx:
            rewritten.append("[ph, pl] = _swing_flags(high, low, left, right)\n")
            continue
        if for_idx < index < block_end:
            continue
        if _SWING_PH_INIT.match(line) or _SWING_PL_INIT.match(line):
            continue
        rewritten.append(line)
    return "".join(rewritten), True


def _transpile(source: str, dialect: str) -> dict[str, Any]:
    if not source or not source.strip():
        raise TranspileError("sourceText must not be empty")
    if len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise TranspileError("sourceText exceeds 256KB limit")

    effective = dialect if dialect and dialect != "AUTO" else detect_dialect(source)
    if effective != "PINE_V5":
        if effective == "UNKNOWN" and dialect == "AUTO":
            raise TranspileError(
                "无法识别方言（当前仅支持 Pine Script v5；检测特征：//@version=5 或 indicator(...)）"
            )
        raise TranspileError(f"unsupported dialect: {effective}（当前仅支持 PINE_V5）")
    version_match = re.search(r"//@version=(\d+)", source)
    if version_match and version_match.group(1) != "5":
        raise TranspileError(f"仅支持 Pine Script v5（检测到 v{version_match.group(1)}）")

    source, ha_rewrite = _rewrite_heikin_ashi(source)
    source, swing_rewrite = _rewrite_swing_points(source)
    gen = _CodeGen()
    if ha_rewrite:
        gen.helper("_heikin_ashi_open")
    if swing_rewrite:
        gen.helper("_swing_flags")
    for lineno, tokens, positions in _statements(source):
        _emit_statement(gen, lineno, tokens, positions)

    if not gen.series_outputs:
        raise TranspileError("no plot() outputs found — an indicator needs at least one plot")

    gen.warmup = int(min(5000, max(250, (max(gen.period_values) * 3) if gen.period_values else 250)))
    generated = _assemble(gen)

    validation = validate_source(generated)
    if validation["status"] != "OK":
        raise TranspileError(
            "generated source failed sandbox validation: " + str(validation.get("error"))
        )

    return {
        "status": "OK",
        "sourceText": generated,
        "warnings": gen.warnings,
        "meta": {
            "overlay": gen.overlay,
            "warmup": gen.warmup,
            "params": gen.params,
            "series": gen.series_outputs,
        },
    }


def _emit_statement(
    gen: _CodeGen,
    lineno: int,
    tokens: list[tuple[str, str]],
    positions: list[tuple[int, int]] | None = None,
) -> None:
    positions = positions or []
    first_kind, first_val = tokens[0]

    def fail(message: str, index: int | None = None) -> TranspileError:
        idx = 0 if index is None else index
        if 0 <= idx < len(positions):
            tok_line, tok_col = positions[idx]
            return TranspileError(message, tok_line or lineno, tok_col)
        return TranspileError(message, lineno)

    if any(tok == ("op", "=>") for tok in tokens):
        raise fail("function definitions (=>) are outside the v1 subset",
                   next(i for i, tok in enumerate(tokens) if tok == ("op", "=>")))
    if any(tok == ("op", ":=") for tok in tokens):
        raise fail(":= reassignment is outside the v1 subset",
                   next(i for i, tok in enumerate(tokens) if tok == ("op", ":=")))

    if first_kind == "id" and first_val.startswith("//"):
        return  # 注释行（tokenize 已剥，防御）

    if first_val == "import" and first_kind == "id":
        raise fail("import is not allowed")
    if first_val == "type" and first_kind == "id":
        raise fail("type (UDT) 自定义类型不在 v1 子集（此类脚本建议等 Phase B LLM 通道）")

    # 头部/绘图语句
    if first_kind == "id" and "." not in first_val and tokens[1:2] == [("op", "(")]:
        parser = _Parser(tokens, lineno, positions)
        _, callname = parser.next()
        parser.next()  # (
        args, named = parser.call_args()
        if not parser.at_end():
            raise parser.err(f"unexpected trailing tokens after {callname}()", parser.pos)
        _emit_call_statement(gen, callname, args, named, lineno, tokens, positions)
        return

    # 元组解构：[a, b, c] = ta.macd(...)
    if tokens[0] == ("op", "["):
        names: list[str] = []
        scan = 1
        while scan < len(tokens) and tokens[scan] != ("op", "]"):
            kind_i, val_i = tokens[scan]
            if kind_i == "id" and "." not in val_i:
                names.append(val_i)
            elif kind_i != "op" or val_i != ",":
                raise fail("malformed tuple destructuring", scan)
            scan += 1
        if not names or scan >= len(tokens) or tokens[scan + 1 : scan + 2] != [("op", "=")]:
            raise fail("malformed tuple destructuring", scan)
        _emit_tuple_statement(gen, lineno, names, tokens, positions)
        return

    parser = _Parser(tokens, lineno, positions)
    if (
        first_kind == "id"
        and first_val in ("var", "varip")
        and tokens[1:2]
        and tokens[1][0] == "id"
    ):
        parser.next()
        # 可选类型注解：var float x = …
        peek = parser.peek()
        nxt = tokens[parser.pos + 1 : parser.pos + 2]
        if (
            peek
            and peek[0] == "id"
            and peek[1]
            in ("float", "int", "bool", "string", "color", "line", "label", "box", "table", "array", "matrix")
            and nxt
            and nxt[0][0] == "id"
        ):
            parser.next()
        gen.warn("var/varip 按普通赋值处理（无跨 bar 状态）", lineno)

    kind, val = parser.next()
    if kind != "id" or "." in val:
        raise parser.err(f"expected assignment target, got {val!r}", parser.pos - 1)

    parser.expect_op("=")
    gen._pending_input_var = _sanitize_key(val, "p")
    gen.line = lineno
    gen.tokens = tokens
    gen.positions = positions
    expr = parser.expr()
    if not parser.at_end():
        raise parser.err(f"unexpected trailing tokens: {parser.peek()[1]!r}", parser.pos)
    gen.known_vars.add(val)
    gen.body.append(f"    u_{val} = {gen.emit_expr(expr, lineno)}")
    gen._pending_input_var = None


def _emit_tuple_statement(
    gen: _CodeGen,
    lineno: int,
    names: list[str],
    tokens: list[tuple[str, str]],
    positions: list[tuple[int, int]] | None = None,
) -> None:
    parser = _Parser(tokens, lineno, positions)
    while parser.peek()[1] != "=":
        parser.next()
    parser.next()  # =
    gen.line = lineno
    gen.tokens = tokens
    gen.positions = positions or []
    expr = parser.expr()
    if not parser.at_end():
        raise parser.err(f"unexpected trailing tokens: {parser.peek()[1]!r}", parser.pos)
    for name in names:
        gen.known_vars.add(name)
    if expr[0] == "list":
        items = expr[1]
        if len(items) != len(names):
            raise TranspileError(
                f"tuple size mismatch: {len(names)} targets vs {len(items)} values", lineno
            )
        # 列表字面量逐元素发射，使 [len, mult] = [input.int(...), ...] 从左到右注册参数
        parts = []
        for name, item in zip(names, items):
            gen._pending_input_var = _sanitize_key(name, "p")
            parts.append(gen.emit_expr(item, lineno))
        gen._pending_input_var = None
        targets = ", ".join(f"u_{n}" for n in names)
        gen.body.append(f"    {targets} = {', '.join(parts)}")
        return
    emitted = gen.emit_expr(expr, lineno)
    targets = ", ".join(f"u_{n}" for n in names)
    gen.body.append(f"    {targets} = {emitted}")


def _emit_call_statement(
    gen: _CodeGen,
    name: str,
    args: list,
    named: dict,
    lineno: int,
    tokens: list[tuple[str, str]] | None = None,
    positions: list[tuple[int, int]] | None = None,
) -> None:
    # 头部/绘图语句的表达式在这里发射：先把语句坐标挂到 gen，未知标识符/函数
    # 的诊断才能带列号。
    gen.line = lineno
    gen.tokens = tokens or []
    gen.positions = positions or []
    if name == "strategy":
        raise TranspileError("strategy() 属策略脚本，请走策略转译通道", lineno)
    if name == "indicator":
        if args and args[0][0] == "str":
            gen.title = args[0][1]
        if "overlay" in named:
            ov = named["overlay"]
            if ov[0] == "id" and ov[1] in ("true", "false"):
                gen.overlay = ov[1] == "true"
        for skip in ("format", "precision", "max_bars_back", "timeframe"):
            if skip in named:
                gen.warn(f"indicator({skip}=…) 被忽略", lineno)
        return
    if name == "plot":
        if not args:
            raise TranspileError("plot() requires a series argument", lineno)
        if len(gen.series_outputs) >= MAX_PLOTS:
            raise TranspileError(f"too many plots (max {MAX_PLOTS})", lineno)
        title = None
        if len(args) > 1 and args[1][0] == "str":
            title = args[1][1]
        if "title" in named and named["title"][0] == "str":
            title = named["title"][1]
        color = None
        if len(args) > 2 and args[2][0] not in ("num",):
            gen.warn("plot 第 3 个位置参数（color）请改用 color= 命名参数", lineno)
        fallback = f"plot{gen.plot_count + 1}"
        color_node = named.get("color")
        if color_node is not None:
            color = _color_of(color_node, gen, lineno, title or fallback)
        style = "line"
        style_node = named.get("style")
        if style_node is not None and style_node[0] == "id":
            if style_node[1] == "plot.style_histogram":
                style = "histogram"
            elif style_node[1] != "plot.style_line":
                gen.warn(f"{style_node[1]} 降级为 line", lineno)
        elif style_node is not None and len(args) > 4:
            gen.warn("plot 位置参数 style 降级为 line", lineno)

        offset_code = None
        if "offset" in named:
            offset_code = _static_offset_code(gen, named["offset"], lineno)

        base_title = title or fallback
        key = _sanitize_key(base_title, fallback)
        while any(s["key"] == key for s in gen.series_outputs):
            key += "_2"
        gen.plot_count += 1
        gen.helper("_as_list")
        series_expr = gen.emit_expr(args[0], lineno)
        if offset_code is not None:
            gen.helper("_offset")
            gen.body.append(
                f"    u_tp{gen.plot_count} = _offset(_as_list({series_expr}, len(bars)), int({offset_code}))"
            )
        else:
            gen.body.append(f"    u_tp{gen.plot_count} = _as_list({series_expr}, len(bars))")
        entry: dict[str, Any] = {"key": key, "type": style}
        if color:
            entry["color"] = color
        gen.series_outputs.append(entry)
        for skip in ("linewidth", "display", "join", "editable", "show_last", "title"):
            if skip in named and skip != "title":
                gen.warn(f"plot({skip}=…) 被忽略", lineno)
        return
    if name == "hline":
        if not args:
            raise TranspileError("hline() requires a price argument", lineno)
        if len(gen.series_outputs) >= MAX_PLOTS:
            raise TranspileError(f"too many plots (max {MAX_PLOTS})", lineno)
        title = f"hline{gen.plot_count + 1}"
        if "title" in named and named["title"][0] == "str":
            title = named["title"][1]
        elif args[0][0] == "num":
            title = _fmt_value(args[0][1])
        key = _sanitize_key(title, f"hline{gen.plot_count + 1}")
        while any(s["key"] == key for s in gen.series_outputs):
            key += "_2"
        gen.plot_count += 1
        gen.body.append(
            f"    u_tp{gen.plot_count} = [{gen.emit_expr(args[0], lineno)}] * len(bars)"
        )
        gen.series_outputs.append({"key": key, "type": "line"})
        return
    if name in _SKIP_STATEMENTS:
        gen.warn(f"{name}(...) 被跳过（不影响数值输出）", lineno)
        return
    raise TranspileError(f"unsupported statement {name}(...)", lineno)


def _color_of(node, gen: _CodeGen, line: int, title: str) -> str | None:
    if node[0] == "str":
        return node[1]
    if node[0] == "id" and node[1] in _COLORS:
        return _COLORS[node[1]]
    if node[0] == "call" and node[1] == "color.new":
        if not node[2]:
            raise TranspileError("color.new requires arguments", line)
        if len(node[2]) >= 2 and not (node[2][1][0] == "num" and node[2][1][1] == 0):
            gen.warn("color.new 的透明度被忽略", line)
        return _color_of(node[2][0], gen, line, title)
    if node[0] == "ternary":
        gen.warn(
            f'plot("{title}") 的 color 是逐 bar 条件表达式；'
            "当前指标契约只支持整条线单色，已回退默认色，条件着色未生效",
            line,
        )
    else:
        gen.warn(f'plot("{title}") 的 color 无法在转译期解析，已回退默认色', line)
    return None


def _static_offset_code(gen: _CodeGen, node, line: int) -> str:
    """plot(offset=) 仅接受整数字面量 / 已知整数变量（均可带一元负号），返回 Python 表达式文本。"""
    neg = False
    while node[0] == "un" and node[1] == "neg":
        neg = not neg
        node = node[2]
    if node[0] == "num":
        if not isinstance(node[1], int):
            raise TranspileError("plot(offset=) 必须是整数", line)
        return repr(-node[1] if neg else node[1])
    if node[0] == "id" and node[1] in gen.known_vars:
        expr = f"u_{node[1]}"
        return f"-{expr}" if neg else expr
    raise TranspileError("plot(offset=) 仅支持整数常量或整数变量", line)


def _assemble(gen: _CodeGen) -> str:
    params_json = ",\n".join(
        "            {" + ", ".join(f'"{k}": {_fmt_value(v)}' for k, v in spec.items()) + "}"
        for spec in gen.params
    )
    series_json = ",\n".join(
        "            {" + ", ".join(f'"{k}": "{v}"' for k, v in spec.items()) + "}"
        for spec in gen.series_outputs
    )
    base_lines = []
    series_exprs = {
        "open": '[float(b["open"]) for b in bars]',
        "high": '[float(b["high"]) for b in bars]',
        "low": '[float(b["low"]) for b in bars]',
        "close": '[float(b["close"]) for b in bars]',
        "volume": '[float(b["volume"]) for b in bars]',
        "hl2": '[(float(b["high"]) + float(b["low"])) / 2.0 for b in bars]',
        "hlc3": '[(float(b["high"]) + float(b["low"]) + float(b["close"])) / 3.0 for b in bars]',
        "ohlc4": '[(float(b["open"]) + float(b["high"]) + float(b["low"]) + float(b["close"])) / 4.0 for b in bars]',
    }
    for name in _BASE_SERIES:
        if name in gen.base_series:
            base_lines.append(f"    {name} = {series_exprs[name]}")

    out_lines = []
    safe_title = re.sub(r"[\\\"\n\r]", " ", gen.title or "Transpiled Pine Script v5 indicator").strip()
    out_lines.append(f'"""{safe_title} — 由 Pine v5 转译生成（可继续手工修改）。"""')
    out_lines.append("META = {")
    out_lines.append(f'    "overlay": {str(gen.overlay).lower().capitalize()},')
    out_lines.append(f'    "warmup": {gen.warmup},')
    out_lines.append('    "params": [')
    out_lines.append(params_json or "")
    out_lines.append("    ],")
    out_lines.append('    "series": [')
    out_lines.append(series_json)
    out_lines.append("    ],")
    out_lines.append("}")
    out_lines.append("")
    # 传递补齐 helper 依赖后按名称排序发射（每个 helper 只定义一次）
    resolved: set[str] = set()
    stack = list(gen.used_helpers)
    while stack:
        name = stack.pop()
        if name in resolved:
            continue
        resolved.add(name)
        stack.extend(_HELPER_DEPS.get(name, ()))
    for name in sorted(resolved):
        out_lines.append(_HELPER_SOURCES[name])
        out_lines.append("")
    out_lines.append("")
    out_lines.append("def compute(ctx):")
    out_lines.append('    bars = ctx["bars"]')
    out_lines.extend(base_lines)
    out_lines.extend(gen.body)
    out_lines.append("    out = []")
    out_lines.append("    for i, b in enumerate(bars):")
    out_lines.append("        values = {}")
    for idx, spec in enumerate(gen.series_outputs, start=1):
        out_lines.append(f"        v = u_tp{idx}[i]")
        out_lines.append("        if v is not None:")
        out_lines.append(f'            values["{spec["key"]}"] = float(v) if isinstance(v, bool) else v')
    out_lines.append("        if values:")
    out_lines.append('            out.append({"openTime": b["openTime"], "values": values})')
    out_lines.append("    return out")
    return "\n".join(out_lines)
