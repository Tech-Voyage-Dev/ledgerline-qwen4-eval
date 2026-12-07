"""Category: built-in functions."""
import pytest

from _util import Workbook, ev, is_err, num

MIXED = {"A1": "1", "A2": "hello", "A3": "TRUE", "A4": "2.5", "A6": "'7"}


def test_sum_basic_and_ignored_types():
    assert num(ev("=SUM(A1:A6)", MIXED), 3.5)
    assert num(ev('=SUM("5", TRUE)'), 6.0)
    assert num(ev("=SUM(1, 2, 3.5)"), 6.5)
    assert is_err(ev('=SUM("x")'), "#VALUE!")
    assert num(ev("=SUM(A3)", MIXED), 0.0)
    assert num(ev("=SUM(A1:A6, A6)", MIXED), 3.5)


def test_sum_2d_and_reversed():
    cells = {"A1": "1", "B1": "2", "C1": "3", "A2": "4", "B2": "5", "C2": "6"}
    assert num(ev("=SUM(A1:C2)", cells), 21.0)
    assert num(ev("=SUM(C2:A1)", cells), 21.0)
    assert num(ev("=SUM(A2:C1)", cells), 21.0)
    assert num(ev("=SUM(B1:B2, A1)", cells), 8.0)


def test_sum_first_error_row_major():
    cells = {"A1": "1", "B1": "=#N/A", "A2": "=1/0", "B2": "2"}
    assert is_err(ev("=SUM(A1:B2)", cells), "#N/A")
    assert is_err(ev("=SUM(A2:B2, A1:B1)", cells), "#DIV/0!")
    assert is_err(ev("=SUM(1/0, #N/A)"), "#DIV/0!")


def test_min_max():
    cells = {"A1": "4", "A2": "-2", "A3": "x", "A4": "9"}
    assert num(ev("=MIN(A1:A4)", cells), -2.0)
    assert num(ev("=MAX(A1:A4)", cells), 9.0)
    assert num(ev("=MIN(A3)", cells), 0.0)
    assert num(ev("=MAX(A3, -5)", cells), -5.0)
    assert num(ev('=MAX("12", 3)'), 12.0)
    assert num(ev("=MIN(B1:B9)"), 0.0)


def test_average():
    assert num(ev("=AVERAGE(A1:A6)", MIXED), 1.75)
    assert num(ev("=AVERAGE(1, 2, 3, 4)"), 2.5)
    assert is_err(ev("=AVERAGE(B1:B5)"), "#DIV/0!")
    assert is_err(ev('=AVERAGE("x")'), "#VALUE!")
    assert num(ev("=AVERAGE(A2:A3, 6)", MIXED), 6.0)


def test_count_and_counta():
    cells = {"A1": "1", "A2": "=1/0", "A3": "x", "A4": "TRUE", "A5": '=""', "A6": "3"}
    assert num(ev("=COUNT(A1:A7)", cells), 2.0)
    assert num(ev('=COUNT(A1:A7, 1/0, 3, "4", TRUE)', cells), 3.0)
    assert num(ev("=COUNT(Nope!A1:A3, 5)", cells), 1.0)
    assert num(ev("=COUNTA(A1:A7)", cells), 6.0)
    assert num(ev('=COUNTA(1, "", B9)', cells), 2.0)


def test_and_or():
    cells = {"A1": "x", "A2": "", "A3": "1", "A4": "FALSE", "A5": "=1/0"}
    assert ev("=AND(TRUE, 1)") is True
    assert ev("=AND(TRUE, 0)") is False
    assert ev("=OR(0, FALSE)") is False
    assert ev('=AND("TRUE", 1)') is True
    assert is_err(ev('=AND("yes")'), "#VALUE!")
    assert is_err(ev("=AND(A1:A2)", cells), "#VALUE!")
    assert ev("=OR(A1:A3)", cells) is True
    assert ev("=AND(A1:A4)", cells) is False
    assert is_err(ev("=AND(FALSE, 1/0)"), "#DIV/0!")
    assert is_err(ev("=OR(TRUE, A5)", cells), "#DIV/0!")
    assert is_err(ev("=OR(A3:A5)", cells), "#DIV/0!")
    assert is_err(ev("=OR(B1)"), "#VALUE!")


def test_and_with_empty_scalar_reference_is_range_semantics():
    assert is_err(ev("=AND(B1)"), "#VALUE!")
    assert ev("=AND((B1), TRUE)") is False


def test_concat():
    cells = {"A1": "a", "B1": "1", "A2": "TRUE", "B2": "=1/4"}
    assert ev('=CONCAT(A1:B2, "!", 1/8)', cells) == "a1TRUE0.25!0.125"
    assert ev('=CONCAT(A1:C3)', cells) == "a1TRUE0.25"
    assert is_err(ev('=CONCAT("a", 1/0)'), "#DIV/0!")
    assert ev("=CONCAT(D1:D3)") == ""


def test_if():
    assert num(ev("=IF(TRUE, 1, 1/0)"), 1.0)
    assert num(ev("=IF(FALSE, 1/0, 2)"), 2.0)
    assert ev("=IF(FALSE, 1)") is False
    assert num(ev('=IF("true", 1, 2)'), 1.0)
    assert is_err(ev('=IF("yes", 1, 2)'), "#VALUE!")
    assert is_err(ev('=IF("1", 1, 2)'), "#VALUE!")
    assert is_err(ev("=IF(1/0, 1, 2)"), "#DIV/0!")
    assert num(ev("=IF(B7, 1, 2)"), 2.0)
    assert num(ev("=IF(0, 1, 2)"), 2.0)
    assert num(ev("=IF(-0.5, 1, 2)"), 1.0)
    assert is_err(ev("=IF(1, 2, 3, 4)"), "#VALUE!")
    assert is_err(ev("=IF(A1:A2, 1, 2)"), "#VALUE!")
    assert is_err(ev("=IF(TRUE, A1:A2)"), "#VALUE!")


def test_iferror_iserror_isblank():
    assert num(ev("=IFERROR(1/0, 5)"), 5.0)
    assert num(ev("=IFERROR(1, 1/0)"), 1.0)
    assert ev('=IFERROR(FOO(1), "n")') == "n"
    assert ev('=IFERROR(A1:A2, "r")') == "r"
    assert ev("=ISERROR(1/0)") is True
    assert ev("=ISERROR(1)") is False
    assert ev("=ISERROR(#N/A)") is True
    cells = {"A2": '=""', "A3": "0"}
    assert ev("=ISBLANK(A1)", cells) is True
    assert ev("=ISBLANK(A2)", cells) is False
    assert ev("=ISBLANK(A3)", cells) is False
    assert ev('=ISBLANK("")') is False


def test_not():
    assert ev("=NOT(0)") is True
    assert ev("=NOT(TRUE)") is False
    assert ev('=NOT("false")') is True
    assert is_err(ev('=NOT("x")'), "#VALUE!")
    assert ev("=NOT(B3)") is True


def test_len_abs():
    assert num(ev('=LEN("abc")'), 3.0)
    assert num(ev("=LEN(1/3)"), 12.0)
    assert num(ev("=LEN(TRUE)"), 4.0)
    assert num(ev("=LEN(A1)"), 0.0)
    assert num(ev("=LEN(-0)"), 1.0)
    assert num(ev("=ABS(-3)"), 3.0)
    assert num(ev('=ABS("-2.5")'), 2.5)
    assert is_err(ev('=ABS("x")'), "#VALUE!")
    assert is_err(ev("=ABS(A1:A2)"), "#VALUE!")
    assert is_err(ev("=LEN(A1:A3)"), "#VALUE!")


@pytest.mark.parametrize("formula,expected", [
    ("=MOD(-7,3)", 2.0), ("=MOD(7,-3)", -2.0), ("=MOD(5.5,2)", 1.5), ("=MOD(7,3)", 1.0),
    ("=MOD(-7,-3)", -1.0), ("=MOD(0,5)", 0.0),
])
def test_mod(formula, expected):
    assert num(ev(formula), expected)


def test_mod_zero():
    assert is_err(ev("=MOD(1,0)"), "#DIV/0!")


@pytest.mark.parametrize("formula,expected", [
    ("=ROUND(2.675,2)", 2.68), ("=ROUND(-0.5,0)", -1.0), ("=ROUND(1234.5,-2)", 1200.0),
    ("=ROUND(0.125,2)", 0.13), ("=ROUND(2.5,0)", 3.0), ("=ROUND(-2.5,0)", -3.0),
    ("=ROUND(1.2345,2.9)", 1.23), ("=ROUND(1234.5678,-1.5)", 1230.0), ("=ROUND(1.005,2)", 1.01),
    ("=ROUND(0.285,2)", 0.29), ("=ROUND(1.45,1)", 1.5), ("=ROUND(150,-2)", 200.0),
    ("=ROUND(-1.25,1)", -1.3), ("=ROUND(3.14159,0)", 3.0), ("=ROUND(1e-20,2)", 0.0),
])
def test_round(formula, expected):
    assert num(ev(formula), expected), (formula, ev(formula))


COUNTIF_CELLS = {
    "A1": "5", "A2": "10", "A3": "'5", "A4": "apple", "A5": "Apple",
    "A6": "=1/0", "A7": "TRUE", "A8": '=""', "A9": "a*", "A10": " x",
}  # A1:A12 -> A11, A12 empty


@pytest.mark.parametrize("criteria,expected", [
    ("5", 1.0), ('">=5"', 2.0), ('"<>5"', 11.0), ('"apple"', 2.0), ('"APPLE"', 2.0),
    ('""', 3.0), ('"="', 3.0), ('"<>"', 9.0), ('">a"', 3.0), ('"TRUE"', 1.0), ("TRUE", 1.0),
    ('"a*"', 1.0), ('"  5 "', 1.0), ('"= x"', 1.0), ('"<10"', 1.0), ('"<=10"', 2.0),
    ('"<a"', 3.0), ('"x"', 0.0), ('"<>apple"', 10.0),
])
def test_countif(criteria, expected):
    v = ev(f"=COUNTIF(A1:A12, {criteria})", COUNTIF_CELLS)
    assert num(v, expected), (criteria, v)


def test_countif_errors_and_argument_rules():
    assert is_err(ev("=COUNTIF(A1:A3, 1/0)"), "#DIV/0!")
    assert is_err(ev("=COUNTIF(5, 1)"), "#VALUE!")
    assert is_err(ev("=COUNTIF(1/0, 1)"), "#DIV/0!")
    assert is_err(ev("=COUNTIF(Nope!A1:A3, 1)"), "#REF!")
    assert num(ev("=COUNTIF(A1, 3)", {"A1": "3"}), 1.0)
    assert num(ev('=COUNTIF(A1:B2, "")'), 4.0)
    assert num(ev("=COUNTIF(A1:B2, C9)"), 4.0)


VL = {
    "A1": "1", "B1": "one", "C1": "uno",
    "A2": "Pear", "B2": "two", "C2": "dos",
    "A3": "'5", "B3": "five-text",
    "A4": "5", "B4": "five-num",
    "A5": "TRUE", "B5": "yes",
    "A6": "=1/0", "B6": "err",
    "A7": "pear", "B7": "second pear",
    "A8": "0", "B8": "zero",
    "A9": "9",
}


def test_vlookup_matches():
    assert ev("=VLOOKUP(1, A1:C9, 2)", VL) == "one"
    assert ev('=VLOOKUP("PEAR", A1:C9, 3)', VL) == "dos"
    assert ev("=VLOOKUP(5, A1:C9, 2)", VL) == "five-num"
    assert ev('=VLOOKUP("5", A1:C9, 2)', VL) == "five-text"
    assert ev("=VLOOKUP(TRUE, A1:C9, 2)", VL) == "yes"
    assert ev("=VLOOKUP(Z1, A1:C9, 2)", VL) == "zero"
    assert ev("=VLOOKUP(1, A1:C9, 2.9)", VL) == "one"


def test_vlookup_misses_and_errors():
    assert is_err(ev("=VLOOKUP(42, A1:C9, 2)", VL), "#N/A")
    assert is_err(ev('=VLOOKUP("1", A1:A2, 1)', {"A1": "1"}), "#N/A")
    assert is_err(ev("=VLOOKUP(1, A1:C9, 4)", VL), "#REF!")
    assert is_err(ev("=VLOOKUP(1, A1:C9, 0)", VL), "#VALUE!")
    assert is_err(ev("=VLOOKUP(1/0, A1:C9, 2)", VL), "#DIV/0!")
    assert is_err(ev("=VLOOKUP(1, 7, 2)", VL), "#VALUE!")
    assert is_err(ev("=VLOOKUP(1, A1:C9, 1/0)", VL), "#DIV/0!")
    assert is_err(ev("=VLOOKUP(#N/A, A1:C9, 1/0)", VL), "#N/A")


def test_vlookup_empty_result_is_zero():
    assert num(ev("=VLOOKUP(9, A1:C9, 3)", VL), 0.0)
    assert ev("=ISBLANK(VLOOKUP(9, A1:C9, 3))", VL) is True


def test_unknown_function_and_arity_checked_before_arguments():
    assert is_err(ev("=FOO(1/0)"), "#NAME?")
    assert is_err(ev("=ABS(1/0, 2)"), "#VALUE!")
    assert is_err(ev("=NOT()"), "#VALUE!")
    assert is_err(ev("=ROUND(1)"), "#VALUE!")
    assert is_err(ev("=COUNTIF(A1:A2)"), "#VALUE!")


def test_sum_overflow_is_num():
    assert is_err(ev("=SUM(1e308, 1e308)"), "#NUM!")


def test_functions_reading_other_sheet_ranges():
    wb = Workbook()
    wb.add_sheet("Data")
    for i, v in enumerate(["3", "4", "x"], start=1):
        wb.set(f"Data!A{i}", v)
    wb.set("A1", "=SUM(Data!A1:A3)")
    wb.set("A2", '=COUNTIF(data!A1:A5, "<>x")')
    wb.set("A3", "=VLOOKUP(4, DATA!A1:A3, 1)")
    assert num(wb.get("A1"), 7.0)
    assert num(wb.get("A2"), 4.0)
    assert num(wb.get("A3"), 4.0)
