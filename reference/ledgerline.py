"""Ledgerline reference implementation.

Used only to validate the hidden test suite. Never show this file to the model
under test, and keep it out of any workspace an agent can read.
"""
from __future__ import annotations

import math
import re
import sys
from decimal import ROUND_HALF_UP, Decimal, localcontext

if sys.getrecursionlimit() < 10000:
    sys.setrecursionlimit(10000)

MAX_ROW = 1_000_000
MAX_COL = 18278  # ZZZ
ERROR_CODES = ("#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#N/A", "#NUM!", "#CYCLE!", "#PARSE!")


class CellError:
    __slots__ = ("code",)

    def __init__(self, code: str):
        object.__setattr__(self, "code", code)

    def __setattr__(self, name, value):
        raise AttributeError("CellError is immutable")

    def __eq__(self, other):
        return isinstance(other, CellError) and other.code == self.code

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return hash(("CellError", self.code))

    def __repr__(self):
        return f"CellError({self.code!r})"

    def __str__(self):
        return self.code


E_DIV0 = CellError("#DIV/0!")
E_VALUE = CellError("#VALUE!")
E_REF = CellError("#REF!")
E_NAME = CellError("#NAME?")
E_NA = CellError("#N/A")
E_NUM = CellError("#NUM!")
E_CYCLE = CellError("#CYCLE!")
E_PARSE = CellError("#PARSE!")

NUM_RE = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
NUMTOK_RE = re.compile(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")
REFSHAPE_RE = re.compile(r"([A-Za-z]+)([0-9]+)\Z")
SHEET_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,30}\Z")
API_REF_RE = re.compile(r"(?:([A-Za-z][A-Za-z0-9_]*)!)?([A-Za-z]+)([0-9]+)\Z")


def col_to_num(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n


def num_to_col(n: int) -> str:
    out = ""
    while n:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


def _valid(col: int, row: int) -> bool:
    return 1 <= col <= MAX_COL and 1 <= row <= MAX_ROW


# ---------------------------------------------------------------- formatting

def fmt_number(x: float) -> str:
    if x == 0:
        return "0"
    if x.is_integer() and abs(x) < 1e15:
        return str(int(x))
    return format(x, ".10g")


def fmt_value(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, float):
        return fmt_number(v)
    if isinstance(v, CellError):
        return v.code
    return v


# ---------------------------------------------------------------- coercion

def to_number(v):
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, float):
        return v
    if v is None:
        return 0.0
    if isinstance(v, CellError):
        return v
    s = v.strip()
    if NUM_RE.match(s):
        x = float(s)
        return x if math.isfinite(x) else E_NUM
    return E_VALUE


def to_text(v):
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, float):
        return fmt_number(v)
    if v is None:
        return ""
    return v  # str or CellError


def to_bool(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, float):
        return v != 0
    if v is None:
        return False
    if isinstance(v, CellError):
        return v
    u = v.upper()
    if u == "TRUE":
        return True
    if u == "FALSE":
        return False
    return E_VALUE


def _rank(v) -> int:
    if isinstance(v, bool):
        return 2
    if isinstance(v, str):
        return 1
    return 0


def _zero_like(v):
    if isinstance(v, bool):
        return False
    if isinstance(v, str):
        return ""
    return 0.0


def compare(a, b, op):
    if isinstance(a, CellError):
        return a
    if isinstance(b, CellError):
        return b
    if a is None and b is None:
        a = b = 0.0
    elif a is None:
        a = _zero_like(b)
    elif b is None:
        b = _zero_like(a)
    ra, rb = _rank(a), _rank(b)
    if ra != rb:
        x, y = ra, rb
    elif ra == 1:
        x, y = a.lower(), b.lower()
    else:
        x, y = a, b
    if op == "=":
        return x == y
    if op == "<>":
        return x != y
    if op == "<":
        return x < y
    if op == "<=":
        return x <= y
    if op == ">":
        return x > y
    return x >= y


def _finite(x):
    if isinstance(x, complex) or not math.isfinite(x):
        return E_NUM
    return x


def arith(op, x, y):
    """x, y are floats."""
    try:
        if op == "+":
            r = x + y
        elif op == "-":
            r = x - y
        elif op == "*":
            r = x * y
        elif op == "/":
            if y == 0:
                return E_DIV0
            r = x / y
        else:  # ^
            if x == 0 and y < 0:
                return E_DIV0
            r = x ** y
    except ZeroDivisionError:
        return E_DIV0
    except OverflowError:
        return E_NUM
    return _finite(r)


# ---------------------------------------------------------------- tokenizer

class ParseError(Exception):
    pass


def tokenize(text: str):
    toks = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in " \t\r\n":
            i += 1
            continue
        start = i
        if ("0" <= ch <= "9") or (ch == "." and i + 1 < n and "0" <= text[i + 1] <= "9"):
            m = NUMTOK_RE.match(text, i)
            toks.append(("NUM", m.group(), start, m.end()))
            i = m.end()
        elif ch == '"':
            j = i + 1
            buf = []
            while True:
                if j >= n:
                    raise ParseError("unterminated string")
                if text[j] == '"':
                    if j + 1 < n and text[j + 1] == '"':
                        buf.append('"')
                        j += 2
                        continue
                    j += 1
                    break
                buf.append(text[j])
                j += 1
            toks.append(("STR", "".join(buf), start, j))
            i = j
        elif ch == "#":
            for code in ERROR_CODES:
                if text[i:i + len(code)].upper() == code:
                    toks.append(("ERR", code, start, i + len(code)))
                    i += len(code)
                    break
            else:
                raise ParseError("bad error literal")
        elif ch.isascii() and (ch.isalpha() or ch == "_"):
            m = IDENT_RE.match(text, i)
            word, j = m.group(), m.end()
            if j < n and text[j] == "!":
                m2 = IDENT_RE.match(text, j + 1)
                if not m2:
                    raise ParseError("bad sheet reference")
                rm = REFSHAPE_RE.match(m2.group())
                if not rm:
                    raise ParseError("bad sheet reference")
                toks.append(("REF", (word, rm.group(1), rm.group(2)), start, m2.end()))
                i = m2.end()
                continue
            if j < n and text[j] == "(":
                toks.append(("FUNC", word.upper(), start, j))
            else:
                rm = REFSHAPE_RE.match(word)
                if rm:
                    toks.append(("REF", (None, rm.group(1), rm.group(2)), start, j))
                elif word.upper() in ("TRUE", "FALSE"):
                    toks.append(("BOOL", word.upper() == "TRUE", start, j))
                else:
                    toks.append(("NAME", word, start, j))
            i = j
        else:
            two = text[i:i + 2]
            if two in ("<>", "<=", ">="):
                toks.append(("OP", two, start, i + 2))
                i += 2
            elif ch in "+-*/^&%=<>(),:":
                toks.append(("OP", ch, start, i + 1))
                i += 1
            else:
                raise ParseError(f"unexpected character {ch!r}")
    return toks


# ---------------------------------------------------------------- parser

BINARY = {"=": 1, "<>": 1, "<": 1, "<=": 1, ">": 1, ">=": 1,
          "&": 2, "+": 3, "-": 3, "*": 4, "/": 4, "^": 6}


def _ref_node(tok):
    sheet, letters, digits = tok[1]
    return ("ref", sheet, col_to_num(letters), int(digits))


class Parser:
    def __init__(self, toks):
        self.toks = toks
        self.i = 0

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else None

    def is_op(self, tok, *ops):
        return tok is not None and tok[0] == "OP" and tok[1] in ops

    def parse(self):
        if not self.toks:
            raise ParseError("empty formula")
        node = self.expr(1)
        if self.i != len(self.toks):
            raise ParseError("trailing tokens")
        return node

    def expr(self, min_prec):
        left = self.prefix()
        while True:
            t = self.peek()
            if t is None or t[0] != "OP" or t[1] not in BINARY:
                break
            prec = BINARY[t[1]]
            if prec < min_prec:
                break
            if prec == 6:
                self.i += 1
                right = self.expr(6)
                left = ("pow", left, right)
                continue
            items = []
            while True:
                t = self.peek()
                if t is None or t[0] != "OP" or BINARY.get(t[1]) != prec:
                    break
                self.i += 1
                items.append((t[1], self.expr(prec + 1)))
            left = ("chain", prec, left, items)
        return left

    def prefix(self):
        t = self.peek()
        if t is None:
            raise ParseError("unexpected end")
        if self.is_op(t, "-", "+"):
            self.i += 1
            return ("unary", t[1], self.expr(6))
        node = self.primary()
        while self.is_op(self.peek(), "%"):
            self.i += 1
            node = ("pct", node)
        return node

    def primary(self):
        t = self.peek()
        if t is None:
            raise ParseError("unexpected end")
        kind = t[0]
        self.i += 1
        if kind == "NUM":
            x = float(t[1])
            return ("num", x) if math.isfinite(x) else ("err", "#NUM!")
        if kind == "STR":
            return ("str", t[1])
        if kind == "BOOL":
            return ("bool", t[1])
        if kind == "ERR":
            return ("err", t[1])
        if kind == "NAME":
            return ("name", t[1])
        if kind == "REF":
            if self.is_op(self.peek(), ":"):
                self.i += 1
                t2 = self.peek()
                if t2 is None or t2[0] != "REF" or t2[1][0] is not None:
                    raise ParseError("bad range")
                self.i += 1
                a, b = _ref_node(t), _ref_node(t2)
                return ("range", a[1], a[2], a[3], b[2], b[3])
            return _ref_node(t)
        if kind == "FUNC":
            name = t[1]
            if not self.is_op(self.peek(), "("):
                raise ParseError("expected (")
            self.i += 1
            args = []
            if self.is_op(self.peek(), ")"):
                self.i += 1
                return ("call", name, args)
            while True:
                args.append(self.expr(1))
                nt = self.peek()
                if self.is_op(nt, ","):
                    self.i += 1
                    continue
                if self.is_op(nt, ")"):
                    self.i += 1
                    break
                raise ParseError("expected , or )")
            return ("call", name, args)
        if kind == "OP" and t[1] == "(":
            inner = self.expr(1)
            if not self.is_op(self.peek(), ")"):
                raise ParseError("expected )")
            self.i += 1
            if inner[0] in ("ref", "range"):
                return ("paren", inner)
            return inner
        raise ParseError(f"unexpected token {t[1]!r}")


def parse_formula(text: str):
    return Parser(tokenize(text)).parse()


def collect_deps(ast, own):
    refs, ranges, sheets = set(), [], set()
    stack = [ast]
    while stack:
        n = stack.pop()
        t = n[0]
        if t == "ref":
            s = n[1].lower() if n[1] is not None else own
            if n[1] is not None:
                sheets.add(s)
            if _valid(n[2], n[3]):
                refs.add((s, n[2], n[3]))
        elif t == "range":
            s = n[1].lower() if n[1] is not None else own
            if n[1] is not None:
                sheets.add(s)
            if _valid(n[2], n[3]) and _valid(n[4], n[5]):
                ranges.append((s, min(n[2], n[4]), min(n[3], n[5]), max(n[2], n[4]), max(n[3], n[5])))
        elif t == "unary":
            stack.append(n[2])
        elif t in ("pct", "paren"):
            stack.append(n[1])
        elif t == "pow":
            stack.append(n[1])
            stack.append(n[2])
        elif t == "chain":
            stack.append(n[2])
            stack.extend(x for _, x in n[3])
        elif t == "call":
            stack.extend(n[2])
    return refs, ranges, sheets


# ---------------------------------------------------------------- rewriting

def _rewrite_formula(raw: str, own: str, target: str, edit) -> str:
    body = raw[1:]
    try:
        toks = tokenize(body)
        Parser(toks).parse()
    except ParseError:
        return raw
    kind, a, count = edit  # ("ins", before_row, count) / ("del", start_row, count)
    out, last, i = [], 0, 0
    while i < len(toks):
        t = toks[i]
        if t[0] != "REF":
            i += 1
            continue
        is_range = (i + 2 < len(toks) and toks[i + 1][0] == "OP" and toks[i + 1][1] == ":"
                    and toks[i + 2][0] == "REF" and toks[i + 2][1][0] is None)
        sheet = t[1][0]
        resolved = sheet.lower() if sheet is not None else own
        prefix = sheet + "!" if sheet is not None else ""
        if is_range:
            t2 = toks[i + 2]
            span = (t[2], t2[3])
            i += 3
        else:
            span = (t[2], t[3])
            i += 1
        if resolved != target:
            continue
        new = None
        if is_range:
            c1, r1 = col_to_num(t[1][1]), int(t[1][2])
            c2, r2 = col_to_num(t2[1][1]), int(t2[1][2])
            if not (_valid(c1, r1) and _valid(c2, r2)):
                continue
            c1, c2 = min(c1, c2), max(c1, c2)
            r1, r2 = min(r1, r2), max(r1, r2)
            if kind == "ins":
                if a <= r1:
                    n1, n2 = r1 + count, r2 + count
                elif a <= r2:
                    n1, n2 = r1, r2 + count
                else:
                    continue
                if n1 > MAX_ROW:
                    new = "#REF!"
                else:
                    n2 = min(n2, MAX_ROW)
            else:
                ds, de = a, a + count - 1
                if r1 >= ds and r2 <= de:
                    new = "#REF!"
                else:
                    first = r1 if r1 < ds else de + 1
                    lastk = r2 if r2 > de else ds - 1
                    n1 = first if first < ds else first - count
                    n2 = lastk if lastk < ds else lastk - count
                    if n1 == r1 and n2 == r2:
                        continue
            if new is None:
                new = f"{prefix}{num_to_col(c1)}{n1}:{num_to_col(c2)}{n2}"
        else:
            c, r = col_to_num(t[1][1]), int(t[1][2])
            if not _valid(c, r):
                continue
            if kind == "ins":
                if r < a:
                    continue
                nr = r + count
                new = "#REF!" if nr > MAX_ROW else f"{prefix}{num_to_col(c)}{nr}"
            else:
                ds, de = a, a + count - 1
                if ds <= r <= de:
                    new = "#REF!"
                elif r > de:
                    new = f"{prefix}{num_to_col(c)}{r - count}"
                else:
                    continue
        out.append(body[last:span[0]])
        out.append(new)
        last = span[1]
    if not out:
        return raw
    out.append(body[last:])
    return "=" + "".join(out)


# ---------------------------------------------------------------- model

class _Sheet:
    __slots__ = ("name", "cells", "formulas")

    def __init__(self, name):
        self.name = name
        self.cells = {}
        self.formulas = set()


class _Cell:
    __slots__ = ("raw", "value", "formula", "ast", "refs", "ranges", "sheets")

    def __init__(self, raw):
        self.raw = raw
        self.value = None
        self.formula = False
        self.ast = None
        self.refs = ()
        self.ranges = ()
        self.sheets = ()


FUNCS = {
    "SUM": (1, None), "MIN": (1, None), "MAX": (1, None), "AVERAGE": (1, None),
    "COUNT": (1, None), "COUNTA": (1, None), "AND": (1, None), "OR": (1, None),
    "CONCAT": (1, None), "COUNTIF": (2, 2), "VLOOKUP": (3, 3), "IF": (2, 3),
    "IFERROR": (2, 2), "MOD": (2, 2), "ROUND": (2, 2), "ISERROR": (1, 1),
    "ISBLANK": (1, 1), "NOT": (1, 1), "LEN": (1, 1), "ABS": (1, 1),
}


class Workbook:
    def __init__(self):
        self._sheets = {}
        self._dependents = {}
        self._range_deps = {}
        self._sheet_refs = {}
        self.recalc_count = 0
        self._undo = []
        self._redo = []
        self._txn = None
        self._add_sheet_raw("Sheet1")

    # ------------------------------------------------------------ helpers
    def _add_sheet_raw(self, name):
        self._sheets[name.lower()] = _Sheet(name)

    def _key(self, ref):
        if not isinstance(ref, str):
            raise TypeError("ref must be str")
        m = API_REF_RE.match(ref)
        if not m:
            raise ValueError(f"bad reference {ref!r}")
        sname, letters, digits = m.groups()
        if len(letters) > 3:
            raise ValueError(f"bad column in {ref!r}")
        row = int(digits)
        if not 1 <= row <= MAX_ROW:
            raise ValueError(f"bad row in {ref!r}")
        skey = sname.lower() if sname else "sheet1"
        if skey not in self._sheets:
            raise KeyError(sname)
        return (skey, col_to_num(letters), row)

    def _sheet_key(self, sheet):
        if not isinstance(sheet, str):
            raise TypeError("sheet must be str")
        skey = sheet.lower()
        if skey not in self._sheets:
            raise KeyError(sheet)
        return skey

    def _cell(self, key):
        sh = self._sheets.get(key[0])
        if sh is None:
            return None
        return sh.cells.get((key[1], key[2]))

    # ------------------------------------------------------------ public
    def get(self, ref):
        c = self._cell(self._key(ref))
        return None if c is None else c.value

    def display(self, ref):
        return fmt_value(self.get(ref))

    def raw(self, ref):
        c = self._cell(self._key(ref))
        return "" if c is None else c.raw

    def set(self, ref, raw):
        key = self._key(ref)
        if not isinstance(raw, str):
            raise TypeError("raw must be str")
        c = self._cell(key)
        old = "" if c is None else c.raw
        if old == raw:
            return
        self._apply_set(key, raw)
        self._record(("set", key, old, raw))

    def add_sheet(self, name):
        if not isinstance(name, str):
            raise TypeError("name must be str")
        if not SHEET_RE.match(name):
            raise ValueError(f"bad sheet name {name!r}")
        if name.lower() in self._sheets:
            raise ValueError(f"duplicate sheet {name!r}")
        self._do_add_sheet(name)
        self._record(("addsheet", name))

    def insert_rows(self, sheet, before_row, count=1):
        skey = self._sheet_key(sheet)
        self._check_rows(before_row, count)
        self._structural(skey, ("ins", before_row, count))

    def delete_rows(self, sheet, start_row, count=1):
        skey = self._sheet_key(sheet)
        self._check_rows(start_row, count)
        self._structural(skey, ("del", start_row, count))

    def begin(self):
        if self._txn is not None:
            raise RuntimeError("transaction already open")
        self._txn = []

    def commit(self):
        if self._txn is None:
            raise RuntimeError("no transaction")
        ops, self._txn = self._txn, None
        if ops:
            self._undo.append(ops)
            self._redo.clear()

    def rollback(self):
        if self._txn is None:
            raise RuntimeError("no transaction")
        ops, self._txn = self._txn, None
        for op in reversed(ops):
            self._revert(op)

    def undo(self):
        if self._txn is not None:
            raise RuntimeError("transaction open")
        if not self._undo:
            return False
        group = self._undo.pop()
        for op in reversed(group):
            self._revert(op)
        self._redo.append(group)
        return True

    def redo(self):
        if self._txn is not None:
            raise RuntimeError("transaction open")
        if not self._redo:
            return False
        group = self._redo.pop()
        for op in group:
            self._apply(op)
        self._undo.append(group)
        return True

    # ------------------------------------------------------------ history
    def _record(self, op):
        if self._txn is not None:
            self._txn.append(op)
        else:
            self._undo.append([op])
            self._redo.clear()

    def _revert(self, op):
        kind = op[0]
        if kind == "set":
            self._apply_set(op[1], op[2])
        elif kind == "addsheet":
            self._remove_sheet(op[1])
        else:
            self._restore(op[1])

    def _apply(self, op):
        kind = op[0]
        if kind == "set":
            self._apply_set(op[1], op[3])
        elif kind == "addsheet":
            self._do_add_sheet(op[1])
        else:
            self._restore(op[2])

    # ------------------------------------------------------------ mutation core
    def _do_add_sheet(self, name):
        self._add_sheet_raw(name)
        self._recalc_from(list(self._sheet_refs.get(name.lower(), ())))

    def _remove_sheet(self, name):
        skey = name.lower()
        sh = self._sheets[skey]
        roots = []
        for (c, r) in list(sh.cells):
            self._install((skey, c, r), "")
            roots.append((skey, c, r))
        dependents = []
        for k in roots:
            dependents.extend(self._dependents_of(k))
        del self._sheets[skey]
        roots = list(self._sheet_refs.get(skey, ())) + dependents
        self._recalc_from([k for k in roots if self._cell(k) is not None])

    def _apply_set(self, key, raw):
        self._install(key, raw)
        self._recalc_from([key])

    def _install(self, key, raw):
        skey, col, row = key
        sh = self._sheets[skey]
        old = sh.cells.get((col, row))
        if old is not None:
            if old.formula:
                self._unindex(key, old)
                sh.formulas.discard((col, row))
            del sh.cells[(col, row)]
        if raw == "":
            return
        cell = _Cell(raw)
        if raw.startswith("="):
            cell.formula = True
            try:
                cell.ast = parse_formula(raw[1:])
            except ParseError:
                cell.ast = None
                cell.value = E_PARSE
            if cell.ast is not None:
                refs, ranges, sheets = collect_deps(cell.ast, skey)
                cell.refs, cell.ranges, cell.sheets = refs, ranges, sheets
                self._index(key, cell)
            sh.formulas.add((col, row))
        elif raw.startswith("'"):
            cell.value = raw[1:]
        else:
            s = raw.strip()
            if NUM_RE.match(s) and math.isfinite(float(s)):
                cell.value = float(s)
            elif s.upper() in ("TRUE", "FALSE"):
                cell.value = s.upper() == "TRUE"
            else:
                cell.value = raw
        sh.cells[(col, row)] = cell

    def _index(self, fkey, cell):
        for k in cell.refs:
            self._dependents.setdefault(k, set()).add(fkey)
        for (s, c1, r1, c2, r2) in cell.ranges:
            self._range_deps.setdefault(s, {}).setdefault(fkey, []).append((c1, r1, c2, r2))
        for s in cell.sheets:
            self._sheet_refs.setdefault(s, set()).add(fkey)

    def _unindex(self, fkey, cell):
        for k in cell.refs:
            d = self._dependents.get(k)
            if d is not None:
                d.discard(fkey)
                if not d:
                    del self._dependents[k]
        for (s, *_r) in cell.ranges:
            d = self._range_deps.get(s)
            if d is not None:
                d.pop(fkey, None)
                if not d:
                    del self._range_deps[s]
        for s in cell.sheets:
            d = self._sheet_refs.get(s)
            if d is not None:
                d.discard(fkey)
                if not d:
                    del self._sheet_refs[s]

    def _check_rows(self, row, count):
        for v in (row, count):
            if not isinstance(v, int) or isinstance(v, bool):
                raise TypeError("row and count must be int")
        if not 1 <= row <= MAX_ROW or count < 1:
            raise ValueError("bad row or count")

    def _snapshot(self):
        names = [sh.name for sh in self._sheets.values()]
        raws = {}
        for skey, sh in self._sheets.items():
            for (c, r), cell in sh.cells.items():
                raws[(skey, c, r)] = cell.raw
        return (names, raws)

    def _restore(self, snap):
        names, raws = snap
        self._sheets = {}
        self._dependents = {}
        self._range_deps = {}
        self._sheet_refs = {}
        for name in names:
            self._add_sheet_raw(name)
        for key, raw in raws.items():
            self._install(key, raw)
        all_formulas = [(skey, c, r) for skey, sh in self._sheets.items() for (c, r) in sh.formulas]
        self._evaluate_set(set(all_formulas))

    def _structural(self, target, edit):
        before = self._snapshot()
        names, raws = before
        kind, a, count = edit
        new_raws = {}
        for (s, c, r), raw in raws.items():
            nr = r
            if s == target:
                if kind == "ins":
                    if r >= a:
                        nr = r + count
                        if nr > MAX_ROW:
                            continue
                else:
                    if a <= r <= a + count - 1:
                        continue
                    if r > a + count - 1:
                        nr = r - count
            if raw.startswith("="):
                raw = _rewrite_formula(raw, s, target, edit)
            new_raws[(s, c, nr)] = raw
        after = (list(names), new_raws)
        self._restore(after)
        self._record(("snap", before, after))

    # ------------------------------------------------------------ recalculation
    def _dependents_of(self, key):
        res = list(self._dependents.get(key, ()))
        rd = self._range_deps.get(key[0])
        if rd:
            _, col, row = key
            for f, rects in rd.items():
                for (c1, r1, c2, r2) in rects:
                    if c1 <= col <= c2 and r1 <= row <= r2:
                        res.append(f)
                        break
        return res

    def _recalc_from(self, roots):
        affected = set()
        stack = []
        for k in roots:
            c = self._cell(k)
            if c is not None and c.formula:
                affected.add(k)
            stack.append(k)
        expanded = set()
        while stack:
            k = stack.pop()
            if k in expanded:
                continue
            expanded.add(k)
            for f in self._dependents_of(k):
                if f not in affected:
                    affected.add(f)
                    stack.append(f)
        if affected:
            self._evaluate_set(affected)

    def _evaluate_set(self, S):
        by_sheet_col = None
        fwd = {}

        def forward(fkey):
            nonlocal by_sheet_col
            out = fwd.get(fkey)
            if out is not None:
                return out
            cell = self._cell(fkey)
            out = [k for k in cell.refs if k in S]
            if cell.ranges:
                if by_sheet_col is None:
                    by_sheet_col = {}
                    for k in S:
                        by_sheet_col.setdefault(k[0], {}).setdefault(k[1], []).append((k[2], k))
                for (s, c1, r1, c2, r2) in cell.ranges:
                    cols = by_sheet_col.get(s)
                    if not cols:
                        continue
                    for c, rows in cols.items():
                        if c1 <= c <= c2:
                            for r, k in rows:
                                if r1 <= r <= r2:
                                    out.append(k)
            fwd[fkey] = out
            return out

        index, low = {}, {}
        onstack = set()
        stack = []
        counter = 0
        order = []
        for v in S:
            if v in index:
                continue
            index[v] = low[v] = counter
            counter += 1
            stack.append(v)
            onstack.add(v)
            work = [(v, iter(forward(v)))]
            while work:
                node, it = work[-1]
                pushed = False
                for w in it:
                    if w not in index:
                        index[w] = low[w] = counter
                        counter += 1
                        stack.append(w)
                        onstack.add(w)
                        work.append((w, iter(forward(w))))
                        pushed = True
                        break
                    if w in onstack and index[w] < low[node]:
                        low[node] = index[w]
                if pushed:
                    continue
                work.pop()
                if work:
                    parent = work[-1][0]
                    if low[node] < low[parent]:
                        low[parent] = low[node]
                if low[node] == index[node]:
                    comp = []
                    while True:
                        w = stack.pop()
                        onstack.discard(w)
                        comp.append(w)
                        if w == node:
                            break
                    order.append(comp)
        for comp in order:
            if len(comp) > 1 or comp[0] in fwd.get(comp[0], ()):
                for k in comp:
                    self._cell(k).value = E_CYCLE
            else:
                self._compute(comp[0])

    def _compute(self, key):
        cell = self._cell(key)
        if cell.ast is None:
            v = E_PARSE
        else:
            v = self._eval(cell.ast, key[0])
            if v is None:
                v = 0.0
        cell.value = v
        self.recalc_count += 1

    # ------------------------------------------------------------ evaluation
    def _ref_value(self, node, own):
        _, sname, col, row = node
        sh = self._sheets.get(sname.lower() if sname is not None else own)
        if sh is None or not _valid(col, row):
            return E_REF
        c = sh.cells.get((col, row))
        return None if c is None else c.value

    def _range(self, node, own):
        if node[0] == "ref":
            _, sname, c1, r1 = node
            c2, r2 = c1, r1
        else:
            _, sname, c1, r1, c2, r2 = node
        sh = self._sheets.get(sname.lower() if sname is not None else own)
        if sh is None or not (_valid(c1, r1) and _valid(c2, r2)):
            return E_REF
        return (sh, min(c1, c2), min(r1, r2), max(c1, c2), max(r1, r2))

    @staticmethod
    def _range_items(rng):
        """Non-empty cells of a range as (row, col, value), row-major."""
        sh, c1, r1, c2, r2 = rng
        cells = sh.cells
        area = (c2 - c1 + 1) * (r2 - r1 + 1)
        if area <= len(cells):
            out = []
            for r in range(r1, r2 + 1):
                for c in range(c1, c2 + 1):
                    cell = cells.get((c, r))
                    if cell is not None:
                        out.append((r, c, cell.value))
            return out
        out = [(r, c, cell.value) for (c, r), cell in cells.items()
               if c1 <= c <= c2 and r1 <= r <= r2]
        out.sort(key=lambda t: (t[0], t[1]))
        return out

    def _range_values(self, rng):
        return [t[2] for t in self._range_items(rng)]

    def _eval(self, node, own):
        t = node[0]
        if t == "num" or t == "str" or t == "bool":
            return node[1]
        if t == "ref":
            return self._ref_value(node, own)
        if t == "chain":
            return self._eval_chain(node, own)
        if t == "call":
            return self._call(node[1], node[2], own)
        if t == "err":
            return CellError(node[1])
        if t == "name":
            return E_NAME
        if t == "range":
            return E_VALUE
        if t == "paren":
            inner = node[1]
            return self._ref_value(inner, own) if inner[0] == "ref" else E_VALUE
        if t == "unary":
            x = to_number(self._eval(node[2], own))
            if isinstance(x, CellError):
                return x
            return -x if node[1] == "-" else x
        if t == "pct":
            x = to_number(self._eval(node[1], own))
            if isinstance(x, CellError):
                return x
            return x / 100.0
        if t == "pow":
            x = to_number(self._eval(node[1], own))
            if isinstance(x, CellError):
                return x
            y = to_number(self._eval(node[2], own))
            if isinstance(y, CellError):
                return y
            return arith("^", x, y)
        raise AssertionError(t)

    def _eval_chain(self, node, own):
        _, prec, first, items = node
        acc = self._eval(first, own)
        if prec == 1:
            for op, rn in items:
                if isinstance(acc, CellError):
                    return acc
                acc = compare(acc, self._eval(rn, own), op)
            return acc
        if prec == 2:
            s = to_text(acc)
            if isinstance(s, CellError):
                return s
            parts = [s]
            for _op, rn in items:
                r = to_text(self._eval(rn, own))
                if isinstance(r, CellError):
                    return r
                parts.append(r)
            return "".join(parts)
        x = to_number(acc)
        if isinstance(x, CellError):
            return x
        for op, rn in items:
            y = to_number(self._eval(rn, own))
            if isinstance(y, CellError):
                return y
            x = arith(op, x, y)
            if isinstance(x, CellError):
                return x
        return x

    # ------------------------------------------------------------ functions
    def _call(self, name, args, own):
        spec = FUNCS.get(name)
        if spec is None:
            return E_NAME
        lo, hi = spec
        if len(args) < lo or (hi is not None and len(args) > hi):
            return E_VALUE
        return getattr(self, "_f_" + name)(args, own)

    @staticmethod
    def _is_rangeish(node):
        return node[0] in ("ref", "range")

    def _collect_numbers(self, args, own):
        nums = []
        for a in args:
            if self._is_rangeish(a):
                rng = self._range(a, own)
                if isinstance(rng, CellError):
                    return rng
                for v in self._range_values(rng):
                    if isinstance(v, CellError):
                        return v
                    if type(v) is float:
                        nums.append(v)
            else:
                x = to_number(self._eval(a, own))
                if isinstance(x, CellError):
                    return x
                nums.append(x)
        return nums

    def _f_SUM(self, args, own):
        nums = self._collect_numbers(args, own)
        if isinstance(nums, CellError):
            return nums
        total = 0.0
        for x in nums:
            total += x
            if not math.isfinite(total):
                return E_NUM
        return total

    def _f_MIN(self, args, own):
        nums = self._collect_numbers(args, own)
        if isinstance(nums, CellError):
            return nums
        return min(nums) if nums else 0.0

    def _f_MAX(self, args, own):
        nums = self._collect_numbers(args, own)
        if isinstance(nums, CellError):
            return nums
        return max(nums) if nums else 0.0

    def _f_AVERAGE(self, args, own):
        nums = self._collect_numbers(args, own)
        if isinstance(nums, CellError):
            return nums
        if not nums:
            return E_DIV0
        total = 0.0
        for x in nums:
            total += x
        return _finite(total / len(nums))

    def _f_COUNT(self, args, own):
        n = 0
        for a in args:
            if self._is_rangeish(a):
                rng = self._range(a, own)
                if isinstance(rng, CellError):
                    continue
                n += sum(1 for v in self._range_values(rng) if type(v) is float)
            elif type(self._eval(a, own)) is float:
                n += 1
        return float(n)

    def _f_COUNTA(self, args, own):
        n = 0
        for a in args:
            if self._is_rangeish(a):
                rng = self._range(a, own)
                if isinstance(rng, CellError):
                    n += 1
                    continue
                n += len(self._range_items(rng))
            elif self._eval(a, own) is not None:
                n += 1
        return float(n)

    def _logic_values(self, args, own):
        vals = []
        for a in args:
            if self._is_rangeish(a):
                rng = self._range(a, own)
                if isinstance(rng, CellError):
                    return rng
                for v in self._range_values(rng):
                    if isinstance(v, CellError):
                        return v
                    if type(v) is float:
                        vals.append(v != 0)
                    elif type(v) is bool:
                        vals.append(v)
            else:
                b = to_bool(self._eval(a, own))
                if isinstance(b, CellError):
                    return b
                vals.append(b)
        if not vals:
            return E_VALUE
        return vals

    def _f_AND(self, args, own):
        vals = self._logic_values(args, own)
        return vals if isinstance(vals, CellError) else all(vals)

    def _f_OR(self, args, own):
        vals = self._logic_values(args, own)
        return vals if isinstance(vals, CellError) else any(vals)

    def _f_CONCAT(self, args, own):
        parts = []
        for a in args:
            if self._is_rangeish(a):
                rng = self._range(a, own)
                if isinstance(rng, CellError):
                    return rng
                for v in self._range_values(rng):
                    s = to_text(v)
                    if isinstance(s, CellError):
                        return s
                    parts.append(s)
            else:
                s = to_text(self._eval(a, own))
                if isinstance(s, CellError):
                    return s
                parts.append(s)
        return "".join(parts)

    def _f_IF(self, args, own):
        b = to_bool(self._eval(args[0], own))
        if isinstance(b, CellError):
            return b
        if b:
            return self._eval(args[1], own)
        if len(args) == 3:
            return self._eval(args[2], own)
        return False

    def _f_IFERROR(self, args, own):
        v = self._eval(args[0], own)
        if isinstance(v, CellError):
            return self._eval(args[1], own)
        return v

    def _f_ISERROR(self, args, own):
        return isinstance(self._eval(args[0], own), CellError)

    def _f_ISBLANK(self, args, own):
        return self._eval(args[0], own) is None

    def _f_NOT(self, args, own):
        b = to_bool(self._eval(args[0], own))
        return b if isinstance(b, CellError) else (not b)

    def _f_LEN(self, args, own):
        s = to_text(self._eval(args[0], own))
        return s if isinstance(s, CellError) else float(len(s))

    def _f_ABS(self, args, own):
        x = to_number(self._eval(args[0], own))
        return x if isinstance(x, CellError) else abs(x)

    def _f_MOD(self, args, own):
        a = to_number(self._eval(args[0], own))
        if isinstance(a, CellError):
            return a
        b = to_number(self._eval(args[1], own))
        if isinstance(b, CellError):
            return b
        if b == 0:
            return E_DIV0
        return _finite(a % b)

    def _f_ROUND(self, args, own):
        x = to_number(self._eval(args[0], own))
        if isinstance(x, CellError):
            return x
        d = to_number(self._eval(args[1], own))
        if isinstance(d, CellError):
            return d
        d = int(d)  # truncates toward zero
        if d > 340:
            return x
        if d < -340:
            return 0.0
        with localcontext() as ctx:
            ctx.prec = 1000
            q = Decimal(repr(x)).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP)
            return _finite(float(q))

    def _range_arg(self, node, own):
        if not self._is_rangeish(node):
            v = self._eval(node, own)
            return v if isinstance(v, CellError) else E_VALUE
        return self._range(node, own)

    def _f_COUNTIF(self, args, own):
        rng = self._range_arg(args[0], own)
        if isinstance(rng, CellError):
            return rng
        crit = self._eval(args[1], own)
        if isinstance(crit, CellError):
            return crit
        op, operand = _parse_criteria(crit)
        _, c1, r1, c2, r2 = rng
        values = self._range_values(rng)
        empties = (c2 - c1 + 1) * (r2 - r1 + 1) - len(values)
        test_op = "=" if op == "<>" else op
        hits = sum(1 for v in values if _crit_match(test_op, operand, v))
        empty_hit = _crit_match(test_op, operand, None)
        hits += empties if empty_hit else 0
        if op == "<>":
            total = (c2 - c1 + 1) * (r2 - r1 + 1)
            return float(total - hits)
        return float(hits)

    def _f_VLOOKUP(self, args, own):
        key = self._eval(args[0], own)
        if isinstance(key, CellError):
            return key
        if key is None:
            key = 0.0
        rng = self._range_arg(args[1], own)
        if isinstance(rng, CellError):
            return rng
        col = to_number(self._eval(args[2], own))
        if isinstance(col, CellError):
            return col
        col = int(col)
        sh, c1, r1, c2, r2 = rng
        if col < 1:
            return E_VALUE
        if col > c2 - c1 + 1:
            return E_REF
        for r, _c, v in self._range_items((sh, c1, r1, c1, r2)):
            if type(v) is not type(key):
                continue
            if (v.lower() == key.lower()) if isinstance(v, str) else (v == key):
                cell = sh.cells.get((c1 + col - 1, r))
                return None if cell is None else cell.value
        return E_NA


def _parse_criteria(crit):
    if isinstance(crit, bool) or isinstance(crit, float):
        return "=", crit
    if crit is None:
        return "=", ""
    s = crit
    op = "="
    rest = s
    for cand in (">=", "<=", "<>", ">", "<", "="):
        if s.startswith(cand):
            op, rest = cand, s[len(cand):]
            break
    st = rest.strip()
    if NUM_RE.match(st) and math.isfinite(float(st)):
        return op, float(st)
    if st.upper() in ("TRUE", "FALSE"):
        return op, st.upper() == "TRUE"
    return op, rest


def _cmp(x, y, op):
    if op == "=":
        return x == y
    if op == "<":
        return x < y
    if op == "<=":
        return x <= y
    if op == ">":
        return x > y
    return x >= y


def _crit_match(op, operand, v):
    if isinstance(operand, bool):
        return type(v) is bool and _cmp(v, operand, op)
    if isinstance(operand, float):
        return type(v) is float and _cmp(v, operand, op)
    if operand == "" and op == "=":
        return v is None or (type(v) is str and v == "")
    return type(v) is str and _cmp(v.lower(), operand.lower(), op)
