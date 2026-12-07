"""Category: undo, redo, transactions."""
import pytest

from _util import Workbook, is_err, num


def test_undo_redo_set():
    wb = Workbook()
    wb.set("A1", "1")
    wb.set("B1", "=A1*2")
    wb.set("A1", "5")
    assert num(wb.get("B1"), 10.0)
    assert wb.undo() is True
    assert wb.raw("A1") == "1" and num(wb.get("B1"), 2.0)
    assert wb.redo() is True
    assert wb.raw("A1") == "5" and num(wb.get("B1"), 10.0)


def test_empty_histories_return_false():
    wb = Workbook()
    assert wb.undo() is False
    assert wb.redo() is False
    wb.set("A1", "1")
    assert wb.undo() is True
    assert wb.get("A1") is None
    assert wb.undo() is False
    assert wb.redo() is True
    assert wb.redo() is False


def test_new_mutation_clears_redo():
    wb = Workbook()
    wb.set("A1", "1")
    wb.set("A1", "2")
    wb.undo()
    wb.set("A2", "x")
    assert wb.redo() is False
    assert wb.raw("A1") == "1"


def test_multiple_undo_in_order():
    wb = Workbook()
    for v in ["a", "b", "c"]:
        wb.set("A1", v)
    wb.undo()
    assert wb.raw("A1") == "b"
    wb.undo()
    assert wb.raw("A1") == "a"
    wb.undo()
    assert wb.raw("A1") == ""
    wb.redo()
    wb.redo()
    assert wb.raw("A1") == "b"


def test_failed_calls_record_nothing():
    wb = Workbook()
    wb.set("A1", "1")
    with pytest.raises(ValueError):
        wb.set("A0", "2")
    with pytest.raises(ValueError):
        wb.add_sheet("bad name")
    with pytest.raises(KeyError):
        wb.insert_rows("Nope", 1)
    assert wb.undo() is True
    assert wb.get("A1") is None
    assert wb.undo() is False


def test_transaction_commit_is_one_step():
    wb = Workbook()
    wb.set("A1", "1")
    wb.begin()
    wb.set("A1", "2")
    wb.set("A2", "=A1*3")
    assert num(wb.get("A2"), 6.0)
    wb.commit()
    assert wb.undo() is True
    assert wb.raw("A1") == "1" and wb.get("A2") is None
    assert wb.redo() is True
    assert num(wb.get("A2"), 6.0)


def test_empty_transaction_records_nothing():
    wb = Workbook()
    wb.set("A1", "1")
    wb.begin()
    wb.set("A1", "1")  # no-op
    wb.commit()
    assert wb.undo() is True
    assert wb.get("A1") is None


def test_rollback_restores_and_keeps_histories():
    wb = Workbook()
    wb.set("A1", "1")
    wb.set("B1", "=A1+1")
    wb.set("A1", "2")
    wb.undo()  # A1 back to 1, redo holds the change to 2
    wb.begin()
    wb.set("A1", "50")
    wb.set("C1", "=B1*2")
    wb.insert_rows("Sheet1", 1)
    wb.add_sheet("Temp")
    assert num(wb.get("C2"), 102.0)
    wb.rollback()
    assert wb.raw("A1") == "1" and num(wb.get("B1"), 2.0)
    assert wb.get("C1") is None and wb.get("C2") is None
    with pytest.raises(KeyError):
        wb.get("Temp!A1")
    assert wb.redo() is True
    assert wb.raw("A1") == "2" and num(wb.get("B1"), 3.0)


def test_transaction_runtime_errors():
    wb = Workbook()
    with pytest.raises(RuntimeError):
        wb.commit()
    with pytest.raises(RuntimeError):
        wb.rollback()
    wb.begin()
    with pytest.raises(RuntimeError):
        wb.begin()
    with pytest.raises(RuntimeError):
        wb.undo()
    with pytest.raises(RuntimeError):
        wb.redo()
    wb.commit()
    wb.begin()
    wb.rollback()


def test_undo_add_sheet():
    wb = Workbook()
    wb.set("A1", "=Data!A1+1")
    wb.add_sheet("Data")
    assert num(wb.get("A1"), 1.0)
    wb.undo()
    with pytest.raises(KeyError):
        wb.get("Data!A1")
    assert is_err(wb.get("A1"), "#REF!")
    wb.redo()
    assert num(wb.get("A1"), 1.0)


def test_undo_redo_insert_rows():
    wb = Workbook()
    wb.set("A1", "1")
    wb.set("A2", "=a1 + 1")
    wb.set("A3", "=SUM(A1:A2)")
    wb.insert_rows("Sheet1", 2)
    assert wb.raw("A4") == "=SUM(A1:A3)"
    wb.undo()
    assert [wb.raw(f"A{i}") for i in range(1, 5)] == ["1", "=a1 + 1", "=SUM(A1:A2)", ""]
    assert num(wb.get("A3"), 3.0)
    wb.redo()
    assert [wb.raw(f"A{i}") for i in range(1, 5)] == ["1", "", "=a1 + 1", "=SUM(A1:A3)"]
    assert num(wb.get("A4"), 3.0)


def test_undo_delete_rows_restores_cells():
    wb = Workbook()
    wb.set("A1", "1")
    wb.set("A2", "2")
    wb.set("A3", "=A2*10")
    wb.delete_rows("Sheet1", 2)
    assert wb.raw("A2") == "=#REF!*10"
    wb.undo()
    assert wb.raw("A2") == "2" and wb.raw("A3") == "=A2*10"
    assert num(wb.get("A3"), 20.0)


def test_undo_clear_restores_content():
    wb = Workbook()
    wb.set("A1", "'007")
    wb.set("A1", "")
    wb.undo()
    assert wb.raw("A1") == "'007" and wb.get("A1") == "007"


def test_undo_restores_cycle_state():
    wb = Workbook()
    wb.set("A1", "=B1")
    wb.set("B1", "=A1")
    assert is_err(wb.get("A1"), "#CYCLE!")
    wb.undo()
    assert num(wb.get("A1"), 0.0) and wb.get("B1") is None
    wb.redo()
    assert is_err(wb.get("B1"), "#CYCLE!")


def test_mixed_transaction_undo():
    wb = Workbook()
    wb.begin()
    wb.add_sheet("Data")
    wb.set("Data!A1", "4")
    wb.set("A1", "=Data!A1*2")
    wb.commit()
    assert num(wb.get("A1"), 8.0)
    wb.undo()
    assert wb.get("A1") is None
    with pytest.raises(KeyError):
        wb.get("Data!A1")
    wb.redo()
    assert num(wb.get("A1"), 8.0)
