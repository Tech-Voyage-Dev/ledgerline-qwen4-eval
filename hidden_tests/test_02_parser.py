"""Category: tokenizer, grammar, precedence, parse errors."""
import pytest

from _util import Workbook, ev, is_err, num


@pytest.mark.parametrize("formula,expected", [
    ("=-2^2", -4.0), ("=2^-1", 0.5), ("=2^3^2", 512.0), ("=-2*3", -6.0),
    ("=2*3+4*5", 26.0), ("=2+3*4", 14.0), ("=(2+3)*4", 20.0), ("=10-4-3", 3.0),
    ("=100/10/5", 2.0), ("=50%", 0.5), ("=-50%", -0.5), ("=200%%", 0.02),
    ("=--2", 2.0), ("=----2", 2.0), ("=-(-(3))", 3.0), ("=+-+3", -3.0),
    ("=-2^-2", -0.25), ("=2^2*3", 12.0), ("=3*2^2", 12.0), ("=2^(1+1)", 4.0),
    ("=10%*50", 5.0), ("=-3^2+1", -8.0), ("=(-3)^2", 9.0),
])
def test_precedence(formula, expected):
    assert num(ev(formula), expected), (formula, ev(formula))


@pytest.mark.parametrize("formula,expected", [
    ("=1<2<3", False), ("=1+2=3", True), ("=3>2=TRUE", True), ('="a"&"b"="AB"', True),
    ("=1<2=TRUE", True), ("=2>1>0", True),
])
def test_comparison_precedence(formula, expected):
    assert ev(formula) is expected


def test_concat_precedence():
    assert ev('="a"&1+2') == "a3"
    assert ev('=1+2&3+4') == "37"
    assert ev('="x"&2^3') == "x8"


def test_string_literals():
    assert ev('="He said ""hi"""') == 'He said "hi"'
    assert ev('=""') == ""
    assert ev('=""""') == '"'
    assert ev('="a,b(c)"') == "a,b(c)"


def test_whitespace():
    assert num(ev("=  1 +\t2 "), 3.0)
    assert num(ev("= SUM( 1 , 2 )"), 3.0)
    assert num(ev("=\n1\r\n*\n2"), 2.0)


@pytest.mark.parametrize("formula,expected", [
    ("=1.", 1.0), ("=.5", 0.5), ("=1e3", 1000.0), ("=1E-2", 0.01), ("=007", 7.0), ("=1.5e+1", 15.0),
])
def test_number_literals(formula, expected):
    assert num(ev(formula), expected)


@pytest.mark.parametrize("formula", [
    "=1 2", "=A1 B1", "=A1:B2:C3", "=", "=   ", "=SUM(1,,2)", "=SUM(1,)", "=SUM(,1)", "=(1+2",
    "=1+", "=)(", "=SUM (1)", "=1@2", "=#FOO", "=Sheet1!foo", "=A1:Sheet1!B2", '="abc',
    "=1e", "=*2", "=1+*2", "=(", "=()", "=A1:", "=:A1", "=1,2", "=Sheet1!", "=1.5.3", "=SUM(1 2)",
    "=2(3)", "=A1!B1C",
])
def test_parse_errors(formula):
    assert is_err(ev(formula), "#PARSE!"), (formula, ev(formula))


def test_error_literals():
    assert is_err(ev("=#N/A"), "#N/A")
    assert is_err(ev("=#ref!"), "#REF!")
    assert is_err(ev("=#DIV/0!+1"), "#DIV/0!")
    assert is_err(ev("=#name?"), "#NAME?")
    assert is_err(ev("=#CYCLE!"), "#CYCLE!")


def test_names_and_unknown_functions():
    assert is_err(ev("=foo"), "#NAME?")
    assert is_err(ev("=foo+1"), "#NAME?")
    assert is_err(ev("=1+foo"), "#NAME?")
    assert is_err(ev("=UNKNOWNFN(1)"), "#NAME?")
    assert is_err(ev("=TRUE()"), "#NAME?")
    assert is_err(ev("=NOW()"), "#NAME?")
    assert is_err(ev("=A1(2)"), "#NAME?")
    assert is_err(ev("=_x"), "#NAME?")


def test_boolean_literals():
    assert ev("=TRUE") is True
    assert ev("=false") is False
    assert ev("=tRuE") is True


def test_out_of_range_references():
    assert is_err(ev("=A0"), "#REF!")
    assert is_err(ev("=ABCD1"), "#REF!")
    assert is_err(ev("=A1000001"), "#REF!")
    assert is_err(ev("=Nope!A1"), "#REF!")
    assert is_err(ev("=A0+1"), "#REF!")


def test_references_case_insensitive():
    assert num(ev("=a1*2", {"A1": "4"}), 8.0)
    assert num(ev("=sheet1!a1*2", {"A1": "4"}), 8.0)
    assert num(ev("=SHEET1!A1+Sheet1!a1", {"A1": "4"}), 8.0)
    assert num(ev("=A01", {"A1": "4"}), 4.0)


def test_function_names_case_insensitive():
    assert num(ev("=sum(1,2)"), 3.0)
    assert num(ev("=Sum(1,2)"), 3.0)
    assert num(ev("=iF(1, 2, 3)"), 2.0)


def test_zero_argument_call_is_arity_error():
    assert is_err(ev("=SUM()"), "#VALUE!")
    assert is_err(ev("=IF()"), "#VALUE!")


def test_number_literal_overflow():
    assert is_err(ev("=1e999"), "#NUM!")
    assert is_err(ev("=1e999*0"), "#NUM!")


def test_range_syntax_forms():
    cells = {"A1": "1", "B1": "2", "A2": "3", "B2": "4"}
    assert num(ev("=SUM(A1:B2)", cells), 10.0)
    assert num(ev("=SUM(B2:A1)", cells), 10.0)
    assert num(ev("=SUM(a1 : b2)", cells), 10.0)
    assert num(ev("=SUM(Sheet1!A1:B2)", cells), 10.0)


def test_parse_error_formula_has_no_dependencies():
    wb = Workbook()
    wb.set("B1", "=A1+(")
    before = wb.recalc_count
    wb.set("A1", "5")
    assert is_err(wb.get("B1"), "#PARSE!")
    assert wb.recalc_count == before
