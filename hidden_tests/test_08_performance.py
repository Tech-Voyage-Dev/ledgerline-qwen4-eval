"""Category: robustness and performance.

Time limits are deliberately generous (about 20x the reference implementation on
a laptop); they exist to catch quadratic or area-proportional algorithms.
"""
import time

import pytest

from _util import Workbook, is_err, num

pytestmark = pytest.mark.perf


def timed(fn):
    t0 = time.perf_counter()
    fn()
    return time.perf_counter() - t0


def test_long_chain_no_recursion_error():
    wb = Workbook()
    n = 20000

    def build():
        wb.set("A1", "1")
        for i in range(2, n + 1):
            wb.set(f"A{i}", f"=A{i-1}+1")

    assert timed(build) < 20
    assert num(wb.get(f"A{n}"), float(n))
    before = wb.recalc_count
    assert timed(lambda: wb.set("A1", "1000")) < 10
    assert wb.recalc_count - before == n - 1
    assert num(wb.get(f"A{n}"), float(n + 999))


def test_long_chain_cycle_detection():
    wb = Workbook()
    n = 5000
    for i in range(2, n + 1):
        wb.set(f"A{i}", f"=A{i-1}+1")
    assert timed(lambda: wb.set("A1", f"=A{n}")) < 10
    assert is_err(wb.get("A1"), "#CYCLE!") and is_err(wb.get(f"A{n}"), "#CYCLE!")
    wb.set("A1", "0")
    assert num(wb.get(f"A{n}"), float(n - 1))


def test_huge_ranges_are_sparse():
    wb = Workbook()
    for i in range(1, 1001):
        wb.set(f"A{i * 997}", str(i))

    def run():
        wb.set("AA1", "=SUM(A1:Z1000000)")
        wb.set("AA2", '=COUNTIF(A1:Z1000000, ">500")')
        wb.set("AA3", '=COUNTIF(A1:Z1000000, "")')
        wb.set("AA4", "=COUNT(A1:Z1000000)")
        wb.set("AA5", "=VLOOKUP(1000, A1:A1000000, 1)")
        for k in range(20):
            wb.set("A997", str(k))

    assert timed(run) < 10
    total = sum(range(2, 1001)) + 19
    assert num(wb.get("AA1"), float(total))
    assert num(wb.get("AA2"), 500.0)
    # 26 columns x 1,000,000 rows minus the 1000 values (formulas live in column AA)
    assert num(wb.get("AA3"), float(26_000_000 - 1000))
    assert num(wb.get("AA4"), 1000.0)
    assert num(wb.get("AA5"), 1000.0)


def test_many_edits_under_one_sum():
    wb = Workbook()
    for i in range(1, 10001):
        wb.set(f"A{i}", "1")
    wb.set("AA1", "=SUM(A1:A10000)")

    def edits():
        for k in range(200):
            wb.set(f"A{k * 37 + 1}", "2")

    assert timed(edits) < 20
    assert num(wb.get("AA1"), 10200.0)


def test_deep_parentheses():
    f = "=" + "(" * 200 + "1+1" + ")" * 200
    wb = Workbook()
    wb.set("A1", f)
    assert num(wb.get("A1"), 2.0)
    g = "=" + "-(" * 150 + "3" + ")" * 150
    wb.set("A2", g)
    assert num(wb.get("A2"), 3.0)


def test_deep_nested_if():
    f = "=" + "IF(TRUE, " * 150 + "7" + ")" * 150
    wb = Workbook()
    wb.set("A1", f)
    assert num(wb.get("A1"), 7.0)


def test_long_operator_chains():
    wb = Workbook()
    wb.set("A1", "=" + "+".join(["1"] * 1000))
    wb.set("A2", "=" + "&".join(['"a"'] * 1000))
    wb.set("A3", "=" + "*".join(["1"] * 1000) + "*5")
    wb.set("A4", "=" + "-".join(["1"] * 1000))
    assert num(wb.get("A1"), 1000.0)
    assert wb.get("A2") == "a" * 1000
    assert num(wb.get("A3"), 5.0)
    assert num(wb.get("A4"), -998.0)


def test_insert_row_into_long_chain():
    wb = Workbook()
    n = 5000
    wb.set("A1", "1")
    for i in range(2, n + 1):
        wb.set(f"A{i}", f"=A{i-1}+1")
    assert timed(lambda: wb.insert_rows("Sheet1", 1)) < 15
    assert wb.raw(f"A{n + 1}") == f"=A{n}+1"
    assert num(wb.get(f"A{n + 1}"), float(n))
    wb.set("A2", "10")
    assert num(wb.get(f"A{n + 1}"), float(n + 9))
