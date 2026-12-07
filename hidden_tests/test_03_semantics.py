"""Category: evaluation semantics, coercion, comparison, errors."""
import pytest

from _util import Workbook, ev, is_err, num


def test_empty_in_arithmetic_and_concat():
    assert num(ev("=A1+5"), 5.0)
    assert num(ev("=A1*3"), 0.0)
    assert ev('=A1&"x"') == "x"
    assert num(ev("=-A1"), 0.0)


def test_boolean_arithmetic():
    assert num(ev("=TRUE+TRUE"), 2.0)
    assert num(ev("=FALSE*5+1"), 1.0)
    assert num(ev("=TRUE%"), 0.01)


def test_text_coercion_to_number():
    assert num(ev("=A1*2", {"A1": "'12"}), 24.0)
    assert num(ev("=A1+1", {"A1": "'  7 "}), 8.0)
    assert num(ev('="1e2"/4'), 25.0)
    assert num(ev('="-.5"*2'), -1.0)
    assert is_err(ev("=A1+1", {"A1": "abc"}), "#VALUE!")
    assert is_err(ev('="1,000"+1'), "#VALUE!")
    assert is_err(ev('=""+1'), "#VALUE!")
    assert is_err(ev("=A1+0", {"A1": "1e999"}), "#NUM!")


def test_unary_plus_coerces():
    assert num(ev('=+"5"'), 5.0)
    assert is_err(ev('=+"x"'), "#VALUE!")
    assert num(ev('=-"3"'), -3.0)
    assert num(ev("=+TRUE"), 1.0)


@pytest.mark.parametrize("formula,expected", [
    ('="a"="A"', True), ('="1"=1', False), ('="a">99', True), ('=TRUE>"zzz"', True),
    ("=FALSE<TRUE", True), ('="abc"<"ABD"', True), ('="a"<>"A"', False), ("=1<>1", False),
    ('="B">"a"', True), ("=TRUE=1", False), ("=FALSE<0", False), ('="10"<"9"', True),
    ("=2<=2", True), ("=3>=4", False),
])
def test_comparisons(formula, expected):
    assert ev(formula) is expected, formula


def test_comparisons_with_empty():
    assert ev("=A1=0") is True
    assert ev('=A1=""') is True
    assert ev("=A1=FALSE") is True
    assert ev("=A1<1") is True
    assert ev("=A1=B1") is True
    assert ev('=A1<"a"') is True
    assert ev("=A1<TRUE") is True
    assert ev("=A1>-1") is True


def test_division_by_zero():
    assert is_err(ev("=1/0"), "#DIV/0!")
    assert is_err(ev("=5/A1"), "#DIV/0!")
    assert is_err(ev("=0/0"), "#DIV/0!")


def test_non_finite_results():
    assert is_err(ev("=10^400"), "#NUM!")
    assert is_err(ev("=1e300*1e300"), "#NUM!")
    assert is_err(ev("=-1e308-1e308"), "#NUM!")
    assert is_err(ev("=(-8)^(1/3)"), "#NUM!")
    assert num(ev("=(-8)^2"), 64.0)
    assert num(ev("=(-2)^3"), -8.0)
    assert is_err(ev("=0^-1"), "#DIV/0!")
    assert num(ev("=0^0"), 1.0)
    assert is_err(ev("=1e308/1e-308"), "#NUM!")


def test_error_propagation_left_to_right():
    assert is_err(ev('="abc"+(1/0)'), "#VALUE!")
    assert is_err(ev('=(1/0)+"abc"'), "#DIV/0!")
    assert is_err(ev("=#N/A+(1/0)"), "#N/A")
    assert is_err(ev("=(1/0)&#N/A"), "#DIV/0!")
    assert is_err(ev("=1/0=#N/A"), "#DIV/0!")
    assert is_err(ev("=#N/A=1/0"), "#N/A")
    assert is_err(ev('="x"^(1/0)'), "#VALUE!")
    assert is_err(ev('=2^"x"'), "#VALUE!")
    assert is_err(ev("=1+2+3+#REF!+(1/0)"), "#REF!")
    assert is_err(ev('=1<"a"<(1/0)'), "#DIV/0!")


def test_error_from_referenced_cell():
    wb = Workbook()
    wb.set("A1", "=1/0")
    wb.set("B1", "=A1+1")
    wb.set("C1", '=B1&"x"')
    assert is_err(wb.get("B1"), "#DIV/0!")
    assert is_err(wb.get("C1"), "#DIV/0!")


def test_concat_number_formatting():
    assert ev('=1/3&""') == "0.3333333333"
    assert ev('=0.1+0.2&""') == "0.3"
    assert ev("=TRUE&1") == "TRUE1"
    assert ev('=10^20&""') == "1e+20"
    assert ev('=-0&"|"') == "0|"
    assert ev('=5&"%"') == "5%"
    assert ev('=2.50&""') == "2.5"


def test_ranges_outside_function_arguments():
    cells = {"A1": "1", "A2": "2", "A3": "3"}
    assert is_err(ev("=A1:A3", cells), "#VALUE!")
    assert is_err(ev("=A1:A1", cells), "#VALUE!")
    assert is_err(ev("=A1:A3+1", cells), "#VALUE!")
    assert is_err(ev("=SUM((A1:A3))", cells), "#VALUE!")
    assert num(ev("=(A1)+1", cells), 2.0)
    assert num(ev("=SUM((A1))", cells), 1.0)


def test_percent_on_reference():
    assert num(ev("=A1%", {"A1": "50"}), 0.5)
    assert num(ev("=(A1+50)%", {"A1": "50"}), 1.0)


def test_text_true_in_condition_stays_text():
    wb = Workbook()
    wb.set("A1", "'TRUE")
    wb.set("A2", "=A1")
    wb.set("A3", "=IF(A1, 1, 2)")
    assert wb.get("A2") == "TRUE" and type(wb.get("A2")) is str
    assert num(wb.get("A3"), 1.0)


def test_unqualified_reference_uses_own_sheet():
    wb = Workbook()
    wb.add_sheet("Data")
    wb.set("A1", "100")
    wb.set("Data!A1", "7")
    wb.set("Data!B1", "=A1*2")
    wb.set("B1", "=Data!A1*2")
    assert num(wb.get("Data!B1"), 14.0)
    assert num(wb.get("B1"), 14.0)


def test_text_numeric_with_sum_scalar_vs_range():
    cells = {"A1": "'5", "A2": "3"}
    assert num(ev("=SUM(A1:A2)", cells), 3.0)
    assert num(ev("=SUM(A1)", cells), 0.0)
    assert num(ev("=SUM(A1+0, A2)", cells), 8.0)
    assert num(ev('=SUM("5")'), 5.0)
