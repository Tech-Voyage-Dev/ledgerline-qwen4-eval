"""Category: insert_rows / delete_rows and reference rewriting."""
import pytest

from _util import Workbook, is_err, num


def col_a(wb, n):
    return [wb.raw(f"A{i}") for i in range(1, n + 1)]


def test_insert_moves_cells():
    wb = Workbook()
    for i, v in enumerate(["a", "b", "c"], start=1):
        wb.set(f"A{i}", v)
    wb.insert_rows("Sheet1", 2)
    assert col_a(wb, 4) == ["a", "", "b", "c"]
    assert wb.get("A2") is None


def test_insert_rewrites_single_refs():
    wb = Workbook()
    wb.set("A1", "1")
    wb.set("A3", "3")
    wb.set("A5", "=A1+A3")
    wb.insert_rows("Sheet1", 2)
    assert wb.raw("A6") == "=A1+A4"
    assert num(wb.get("A6"), 4.0)
    assert wb.get("A5") is None


def test_unchanged_refs_keep_original_text():
    wb = Workbook()
    wb.set("B5", "=a1 + a3*2")
    wb.insert_rows("Sheet1", 2)
    assert wb.raw("B6") == "=a1 + A4*2"


def test_insert_range_rules():
    wb = Workbook()
    wb.set("C1", "=SUM(A1:A3)")
    wb.set("C2", "=SUM(A2:A3)")
    wb.set("C3", "=SUM(A5:B9)")
    wb.insert_rows("Sheet1", 3, 2)
    # C1 and C2 stay; C3 moves to C5.
    assert wb.raw("C1") == "=SUM(A1:A5)"   # 3 is inside 1..3 -> end grows
    assert wb.raw("C2") == "=SUM(A2:A5)"
    assert wb.raw("C5") == "=SUM(A7:B11)"  # wholly below -> both ends move
    wb.set("D1", "=SUM(A1:A2)")
    wb.insert_rows("Sheet1", 3)
    assert wb.raw("D1") == "=SUM(A1:A2)"   # wholly above -> unchanged


def test_insert_before_first_row_of_range_moves_both():
    wb = Workbook()
    wb.set("C1", "=SUM(A2:A4)")
    wb.insert_rows("Sheet1", 2)
    assert wb.raw("C1") == "=SUM(A3:A5)"


def test_range_text_canonicalised_only_when_changed():
    wb = Workbook()
    wb.set("C1", "=SUM(a1 : b3)+SUM(b9:a7)")
    wb.insert_rows("Sheet1", 20)
    assert wb.raw("C1") == "=SUM(a1 : b3)+SUM(b9:a7)"
    wb.insert_rows("Sheet1", 2)
    assert wb.raw("C1") == "=SUM(A1:B4)+SUM(A8:B10)"


def test_cross_sheet_rewrite_keeps_prefix_spelling():
    wb = Workbook()
    wb.add_sheet("Data")
    wb.set("A2", "21")
    wb.set("Data!A1", "=Sheet1!A2*2")
    wb.set("Data!A2", "=sheet1!a2+SHEET1!A1")
    wb.set("Data!A3", "=A2")
    wb.insert_rows("Sheet1", 1)
    assert wb.raw("Data!A1") == "=Sheet1!A3*2"
    assert wb.raw("Data!A2") == "=sheet1!A3+SHEET1!A2"
    assert wb.raw("Data!A3") == "=A2"  # unqualified -> refers to Data, untouched
    assert num(wb.get("Data!A1"), 42.0)


def test_qualified_ref_to_own_sheet_is_rewritten():
    wb = Workbook()
    wb.set("A3", "=Sheet1!A1+A1")
    wb.insert_rows("Sheet1", 1)
    assert wb.raw("A4") == "=Sheet1!A2+A2"


def test_other_sheet_insert_leaves_formulas_alone():
    wb = Workbook()
    wb.add_sheet("Data")
    wb.set("A5", "=A1+Data!A1")
    wb.insert_rows("Data", 1)
    assert wb.raw("A5") == "=A1+Data!A2"
    wb.insert_rows("Data", 10)
    assert wb.raw("A5") == "=A1+Data!A2"


def test_delete_ref_inside_block_becomes_ref_error():
    wb = Workbook()
    wb.set("A2", "5")
    wb.set("A5", "=A2+1")
    wb.delete_rows("Sheet1", 2)
    assert wb.raw("A4") == "=#REF!+1"
    assert is_err(wb.get("A4"), "#REF!")


def test_delete_qualified_ref_drops_prefix():
    wb = Workbook()
    wb.add_sheet("Data")
    wb.set("Data!A1", "=Sheet1!A3+1")
    wb.delete_rows("Sheet1", 3)
    assert wb.raw("Data!A1") == "=#REF!+1"
    assert is_err(wb.get("Data!A1"), "#REF!")


def test_delete_shifts_refs_below():
    wb = Workbook()
    wb.set("A10", "9")
    wb.set("B1", "=A10*2")
    wb.delete_rows("Sheet1", 2, 3)
    assert wb.raw("B1") == "=A7*2"
    assert num(wb.get("B1"), 18.0)
    assert num(wb.get("A7"), 9.0)


@pytest.mark.parametrize("start,count,expected", [
    (3, 2, "=SUM(A2:A4)"),   # middle rows removed
    (1, 3, "=SUM(A1:A3)"),   # start inside block
    (5, 4, "=SUM(A2:A4)"),   # end inside block
    (2, 5, "=SUM(#REF!)"),   # whole range removed
    (7, 2, "=SUM(A2:A6)"),   # below range: unchanged
    (1, 1, "=SUM(A1:A5)"),   # above range: both move
])
def test_delete_range_rules(start, count, expected):
    wb = Workbook()
    wb.set("Z100", "=SUM(A2:A6)")
    wb.delete_rows("Sheet1", start, count)
    new_row = 100 - count
    assert wb.raw(f"Z{new_row}") == expected


def test_delete_values_and_removed_cells():
    wb = Workbook()
    for i in range(1, 7):
        wb.set(f"A{i}", str(i))
    wb.set("B1", "=SUM(A1:A6)")
    wb.delete_rows("Sheet1", 3, 2)
    assert num(wb.get("B1"), 1 + 2 + 5 + 6)
    assert col_a(wb, 6) == ["1", "2", "5", "6", "", ""]


def test_delete_whole_range_value_is_ref_error():
    wb = Workbook()
    wb.set("A3", "1")
    wb.set("C1", "=SUM(A3:A4)")
    wb.delete_rows("Sheet1", 3, 2)
    assert wb.raw("C1") == "=SUM(#REF!)"
    assert is_err(wb.get("C1"), "#REF!")


def test_unparseable_formula_untouched():
    wb = Workbook()
    wb.set("B5", "=A3+(")
    wb.insert_rows("Sheet1", 1)
    assert wb.raw("B6") == "=A3+("


def test_error_literals_and_strings_preserved():
    wb = Workbook()
    wb.set("B5", '=IFERROR(A3, #N/A) & "A3"')
    wb.insert_rows("Sheet1", 1)
    assert wb.raw("B6") == '=IFERROR(A4, #N/A) & "A3"'


def test_argument_checks():
    wb = Workbook()
    with pytest.raises(KeyError):
        wb.insert_rows("Nope", 1)
    with pytest.raises(KeyError):
        wb.delete_rows("Nope", 1)
    with pytest.raises(ValueError):
        wb.insert_rows("Sheet1", 0)
    with pytest.raises(ValueError):
        wb.delete_rows("Sheet1", 1, 0)
    with pytest.raises(ValueError):
        wb.insert_rows("Sheet1", 1000001)


def test_sheet_name_case_insensitive_in_structural_calls():
    wb = Workbook()
    wb.set("A1", "x")
    wb.insert_rows("sheet1", 1)
    assert wb.raw("A2") == "x"


def test_canonical_form_details():
    wb = Workbook()
    wb.set("D9", "=ab10+A03+aa5")
    wb.insert_rows("Sheet1", 1)
    assert wb.raw("D10") == "=AB11+A4+AA6"


def test_qualified_range_rewrite():
    wb = Workbook()
    wb.add_sheet("Data")
    wb.set("A1", "=SUM(data!a1:b2)+COUNT(Data!B3:A5)")
    wb.insert_rows("Data", 1)
    assert wb.raw("A1") == "=SUM(data!A2:B3)+COUNT(Data!A4:B6)"


def test_formula_moves_and_dependencies_follow():
    wb = Workbook()
    wb.set("A1", "1")
    wb.set("A2", "=A1+1")
    wb.set("A3", "=A2+1")
    wb.insert_rows("Sheet1", 2)
    assert wb.raw("A4") == "=A3+1"
    wb.set("A1", "10")
    assert num(wb.get("A4"), 12.0)
    wb.set("A2", "100")
    assert num(wb.get("A4"), 12.0)


def test_multi_row_insert_count():
    wb = Workbook()
    wb.set("A4", "=A3")
    wb.insert_rows("Sheet1", 3, 5)
    assert wb.raw("A9") == "=A8"
