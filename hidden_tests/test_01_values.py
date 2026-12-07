"""Category: cell input, API references, value types, display format."""
import pytest

from _util import CellError, Workbook, disp, ev, is_err, num


def test_empty_cell_defaults():
    wb = Workbook()
    assert wb.get("A1") is None
    assert wb.display("A1") == ""
    assert wb.raw("A1") == ""


@pytest.mark.parametrize("raw,expected", [
    ("42", 42.0), (" 42 ", 42.0), ("1e3", 1000.0), ("+5", 5.0),
    ("-0.5", -0.5), ("1.", 1.0), (".5", 0.5), ("2E-2", 0.02),
])
def test_number_input(raw, expected):
    wb = Workbook()
    wb.set("A1", raw)
    assert num(wb.get("A1"), expected)
    assert wb.raw("A1") == raw


@pytest.mark.parametrize("raw,expected", [
    ("1,000", "1,000"), (" text ", " text "), ("abc", "abc"),
    ("1e", "1e"), ("--5", "--5"), ("1e999", "1e999"), ("#DIV/0!", "#DIV/0!"),
])
def test_text_input(raw, expected):
    wb = Workbook()
    wb.set("A1", raw)
    v = wb.get("A1")
    assert type(v) is str and v == expected


def test_apostrophe_text():
    wb = Workbook()
    wb.set("A1", "'123")
    assert wb.get("A1") == "123" and type(wb.get("A1")) is str
    assert wb.raw("A1") == "'123"
    wb.set("A2", "'=1+1")
    assert wb.get("A2") == "=1+1"


@pytest.mark.parametrize("raw,expected", [("true", True), (" FALSE ", False), ("True", True)])
def test_boolean_input(raw, expected):
    wb = Workbook()
    wb.set("A1", raw)
    assert wb.get("A1") is expected
    assert wb.display("A1") == ("TRUE" if expected else "FALSE")


def test_clear_cell():
    wb = Workbook()
    wb.set("A1", "5")
    wb.set("A1", "")
    assert wb.get("A1") is None and wb.raw("A1") == ""


def test_reference_case_and_leading_zero():
    wb = Workbook()
    wb.set("b7", "9")
    assert num(wb.get("B7"), 9.0)
    assert num(wb.get("B07"), 9.0)
    assert num(wb.get("Sheet1!B7"), 9.0)
    assert num(wb.get("sheet1!b7"), 9.0)


@pytest.mark.parametrize("ref", ["A0", "A1000001", "AAAA1", "1A", "A", "", "$A$1", " A1", "A 1", "A1 ", "!A1", "Sheet1!"])
def test_bad_refs_raise_value_error(ref):
    wb = Workbook()
    with pytest.raises(ValueError):
        wb.get(ref)


def test_unknown_sheet_and_type_errors():
    wb = Workbook()
    with pytest.raises(KeyError):
        wb.get("Nope!A1")
    with pytest.raises(KeyError):
        wb.set("Nope!A1", "1")
    with pytest.raises(TypeError):
        wb.get(5)
    with pytest.raises(TypeError):
        wb.set("A1", 5)


def test_extreme_valid_address():
    wb = Workbook()
    wb.set("ZZZ1000000", "7")
    assert num(wb.get("zzz1000000"), 7.0)


def test_sheet_names():
    wb = Workbook()
    wb.add_sheet("Data_2")
    wb.set("data_2!A1", "3")
    assert num(wb.get("DATA_2!A1"), 3.0)
    for bad in ["1abc", "a b", "", "x" * 32, "Sheet1", "sheet1", "DATA_2", "na-me"]:
        with pytest.raises(ValueError):
            wb.add_sheet(bad)
    wb.add_sheet("x" * 31)


@pytest.mark.parametrize("formula,expected", [
    ("=3", "3"), ("=-12", "-12"), ("=0.1+0.2", "0.3"), ("=1/3", "0.3333333333"),
    ("=10^20", "1e+20"), ("=2.5*10^-7", "2.5e-07"), ("=-0", "0"), ("=10^15", "1e+15"),
    ("=123456789012345", "123456789012345"), ("=100000", "100000"), ("=2/3", "0.6666666667"),
    ("=1234567.891", "1234567.891"),
])
def test_number_display(formula, expected):
    assert disp(formula) == expected


def test_display_other_types():
    assert disp('="hi"') == "hi"
    assert disp("=1=1") == "TRUE"
    assert disp("=1/0") == "#DIV/0!"
    assert disp('=""') == ""


def test_cell_error_semantics():
    a, b, c = CellError("#N/A"), CellError("#N/A"), CellError("#REF!")
    assert a == b and a != c
    assert hash(a) == hash(b)
    assert str(a) == "#N/A" and a.code == "#N/A"
    assert a != "#N/A"
    assert len({a, b, c}) == 2


def test_formula_results_are_floats():
    for f in ["=1+1", '=LEN("ab")', "=COUNT(1,2)", "=ABS(-2)", "=ROUND(2.4,0)", "=SUM(1)"]:
        v = ev(f)
        assert type(v) is float, (f, v)


def test_empty_formula_result_is_zero():
    assert num(ev("=A1"), 0.0)
    assert num(ev("=Z99"), 0.0)
    assert num(ev("=IF(TRUE, Q5)"), 0.0)


def test_workbooks_are_independent():
    w1, w2 = Workbook(), Workbook()
    w1.set("A1", "1")
    w1.add_sheet("Other")
    assert w2.get("A1") is None
    with pytest.raises(KeyError):
        w2.get("Other!A1")


def test_formula_text_value_kept():
    wb = Workbook()
    wb.set("A1", "hello")
    wb.set("A2", "=A1")
    wb.set("A3", "TRUE")
    wb.set("A4", "=A3")
    assert wb.get("A2") == "hello"
    assert wb.get("A4") is True
    assert is_err(ev("=#VALUE!"), "#VALUE!")
