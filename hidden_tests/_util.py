"""Helpers shared by the hidden tests."""
import math

from ledgerline import CellError, Workbook  # noqa: F401  (re-exported)


def is_err(value, code):
    return isinstance(value, CellError) and getattr(value, "code", None) == code


def num(value, expected, tol=1e-9):
    return (type(value) is float) and math.isclose(value, expected, rel_tol=tol, abs_tol=tol)


def ev(formula, cells=None, sheets=()):
    """Evaluate one formula in a fresh workbook. `cells` maps ref -> raw."""
    wb = Workbook()
    for s in sheets:
        wb.add_sheet(s)
    for ref, raw in (cells or {}).items():
        wb.set(ref, raw)
    wb.set("ZZ999", formula)
    return wb.get("ZZ999")


def disp(formula, cells=None):
    wb = Workbook()
    for ref, raw in (cells or {}).items():
        wb.set(ref, raw)
    wb.set("ZZ999", formula)
    return wb.display("ZZ999")
