"""Public tests for Ledgerline. Your solution must pass these; a much larger
hidden test suite checks every rule in TASK.md."""
import pytest

from ledgerline import CellError, Workbook


def err(v, code):
    return isinstance(v, CellError) and v.code == code


def test_worked_example():
    wb = Workbook()
    wb.set("A1", "10")
    wb.set("A2", "=A1*2")
    assert wb.get("A2") == 20.0 and wb.display("A2") == "20"
    wb.set("A3", '=A2&" units"')
    assert wb.get("A3") == "20 units"
    wb.set("B1", "=1/0")
    assert wb.get("B1") == CellError("#DIV/0!")
    wb.set("B2", "=IFERROR(B1, -1)")
    assert wb.get("B2") == -1.0
    wb.set("C1", "=SUM(A1:A3, 5)")
    assert wb.get("C1") == 35.0


def test_input_classification():
    wb = Workbook()
    wb.set("A1", " 42 ")
    wb.set("A2", "'42")
    wb.set("A3", "true")
    wb.set("A4", "hello world")
    assert wb.get("A1") == 42.0 and type(wb.get("A1")) is float
    assert wb.get("A2") == "42" and wb.raw("A2") == "'42"
    assert wb.get("A3") is True
    assert wb.get("A4") == "hello world"


def test_precedence():
    wb = Workbook()
    cases = {"=-2^2": -4.0, "=2^3^2": 512.0, "=2+3*4": 14.0, "=50%": 0.5}
    for i, (f, expected) in enumerate(cases.items(), start=1):
        wb.set(f"A{i}", f)
        assert wb.get(f"A{i}") == expected, f


def test_parse_and_name_errors():
    wb = Workbook()
    wb.set("A1", "=1+")
    wb.set("A2", "=nosuchfn(1)")
    wb.set("A3", "=A0")
    assert err(wb.get("A1"), "#PARSE!")
    assert err(wb.get("A2"), "#NAME?")
    assert err(wb.get("A3"), "#REF!")


def test_comparison_and_concat():
    wb = Workbook()
    wb.set("A1", '="abc"="ABC"')
    wb.set("A2", '="a"&1+2')
    assert wb.get("A1") is True
    assert wb.get("A2") == "a3"


def test_display_numbers():
    wb = Workbook()
    wb.set("A1", "=1/3")
    wb.set("A2", "=0.1+0.2")
    assert wb.display("A1") == "0.3333333333"
    assert wb.display("A2") == "0.3"


def test_round_half_away_from_zero():
    wb = Workbook()
    wb.set("A1", "=ROUND(2.675, 2)")
    assert wb.get("A1") == 2.68


def test_countif_basic():
    wb = Workbook()
    for i, v in enumerate(["1", "5", "9", "x"], start=1):
        wb.set(f"A{i}", v)
    wb.set("B1", '=COUNTIF(A1:A4, ">=5")')
    assert wb.get("B1") == 2.0


def test_vlookup_basic():
    wb = Workbook()
    wb.set("A1", "apple")
    wb.set("B1", "3")
    wb.set("B2", '=VLOOKUP("APPLE", A1:B1, 2)')
    assert wb.get("B2") == 3.0


def test_incremental_recalc_count():
    wb = Workbook()
    wb.set("A1", "1")
    wb.set("B1", "=A1")
    wb.set("C1", "=A1")
    wb.set("D1", "=B1+C1")
    before = wb.recalc_count
    wb.set("A1", "2")
    assert wb.recalc_count - before == 3
    assert wb.get("D1") == 4.0


def test_cycle():
    wb = Workbook()
    wb.set("A1", "=B1")
    wb.set("B1", "=A1")
    assert err(wb.get("A1"), "#CYCLE!")
    wb.set("B1", "7")
    assert wb.get("A1") == 7.0


def test_sheets():
    wb = Workbook()
    wb.add_sheet("Data")
    wb.set("Data!A1", "=Sheet1!A1+1")
    assert wb.get("Data!A1") == 1.0
    with pytest.raises(KeyError):
        wb.get("Missing!A1")


def test_insert_rows_rewrites():
    wb = Workbook()
    wb.set("A1", "10")
    wb.set("A2", "=A1*2")
    wb.insert_rows("Sheet1", 1)
    assert wb.raw("A3") == "=A2*2"
    assert wb.get("A3") == 20.0


def test_delete_rows_ref_error():
    wb = Workbook()
    wb.set("A1", "1")
    wb.set("A3", "=A1+1")
    wb.delete_rows("Sheet1", 1)
    assert wb.raw("A2") == "=#REF!+1"
    assert err(wb.get("A2"), "#REF!")


def test_undo_redo():
    wb = Workbook()
    wb.set("A1", "1")
    wb.set("A1", "2")
    assert wb.undo() is True
    assert wb.get("A1") == 1.0
    assert wb.redo() is True
    assert wb.get("A1") == 2.0


def test_transactions():
    wb = Workbook()
    wb.set("A1", "1")
    wb.begin()
    wb.set("A1", "5")
    assert wb.get("A1") == 5.0
    wb.rollback()
    assert wb.get("A1") == 1.0
    with pytest.raises(RuntimeError):
        wb.commit()


def test_chain_of_3000_no_recursion_error():
    wb = Workbook()
    wb.set("A1", "1")
    for i in range(2, 3001):
        wb.set(f"A{i}", f"=A{i-1}+1")
    wb.set("A1", "2")
    assert wb.get("A3000") == 3001.0
