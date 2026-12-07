"""Category: dependency tracking, incremental recalculation, cycles."""
from _util import Workbook, is_err, num


def delta(wb, ref, raw):
    before = wb.recalc_count
    wb.set(ref, raw)
    return wb.recalc_count - before


def test_recalc_count_starts_at_zero_and_counts_formulas():
    wb = Workbook()
    assert wb.recalc_count == 0
    assert delta(wb, "A1", "5") == 0
    assert delta(wb, "B1", "=A1*2") == 1
    assert num(wb.get("B1"), 10.0)


def test_chain_propagation_and_count():
    wb = Workbook()
    wb.set("A1", "1")
    for i in range(2, 7):
        wb.set(f"A{i}", f"=A{i-1}+1")
    assert delta(wb, "A1", "10") == 5
    assert num(wb.get("A6"), 15.0)
    assert delta(wb, "A4", "=A3*100") == 3
    assert num(wb.get("A6"), 1202.0)


def test_diamond_evaluated_once_each():
    wb = Workbook()
    wb.set("A1", "1")
    wb.set("B1", "=A1")
    wb.set("C1", "=A1*10")
    wb.set("D1", "=B1+C1")
    assert delta(wb, "A1", "2") == 3
    assert num(wb.get("D1"), 22.0)


def test_lattice_each_cell_once():
    # Row 1 is input; every cell in rows 2..8 depends on the two cells above it.
    wb = Workbook()
    cols = "ABCDEFGH"
    for c in cols:
        wb.set(f"{c}1", "1")
    for r in range(2, 9):
        for i, c in enumerate(cols):
            right = cols[min(i + 1, len(cols) - 1)]
            wb.set(f"{c}{r}", f"={c}{r-1}+{right}{r-1}")
    # Changing H1 affects the cells of row r in columns max(A, H-(r-1)) .. H,
    # i.e. 2 + 3 + ... + 8 = 35 formula cells, each evaluated exactly once.
    assert delta(wb, "H1", "2") == 35
    # Verify a value against an independent recomputation.
    grid = {c: 1.0 for c in cols}
    grid["H"] = 2.0
    for r in range(2, 9):
        grid = {c: grid[c] + grid[cols[min(i + 1, 7)]] for i, c in enumerate(cols)}
    for c in cols:
        assert num(wb.get(f"{c}8"), grid[c])


def test_unrelated_cells_not_evaluated():
    wb = Workbook()
    wb.set("A1", "1")
    wb.set("B1", "=A1+1")
    wb.set("C1", "=5*5")
    wb.set("D1", "=C1+1")
    assert delta(wb, "A1", "2") == 1


def test_range_dependency_includes_empty_cells():
    wb = Workbook()
    wb.set("B1", "=SUM(A1:A10)")
    assert delta(wb, "A7", "4") == 1
    assert num(wb.get("B1"), 4.0)
    assert delta(wb, "A11", "4") == 0
    assert delta(wb, "A7", "") == 1
    assert num(wb.get("B1"), 0.0)


def test_noop_set_does_nothing():
    wb = Workbook()
    wb.set("A1", "1")
    wb.set("B1", "=A1")
    assert delta(wb, "A1", "1") == 0
    assert delta(wb, "B1", "=A1") == 0
    wb.set("A1", "2")
    assert wb.undo() is True
    assert num(wb.get("B1"), 1.0)


def test_untaken_branch_is_still_a_dependency():
    wb = Workbook()
    wb.set("B1", "=IF(TRUE, 1, A1)")
    assert delta(wb, "A1", "7") == 1


def test_formula_replaced_by_constant_drops_dependencies():
    wb = Workbook()
    wb.set("B1", "=A1")
    wb.set("B1", "5")
    assert delta(wb, "A1", "9") == 0
    assert num(wb.get("B1"), 5.0)


def test_clearing_input_recomputes():
    wb = Workbook()
    wb.set("A1", "4")
    wb.set("B1", "=A1*2")
    wb.set("A1", "")
    assert num(wb.get("B1"), 0.0)


def test_self_reference_cycle():
    wb = Workbook()
    wb.set("A1", "=A1+1")
    assert is_err(wb.get("A1"), "#CYCLE!")
    wb.set("B1", "=SUM(B1:B3)")
    assert is_err(wb.get("B1"), "#CYCLE!")


def test_two_cell_cycle_and_recovery():
    wb = Workbook()
    wb.set("A1", "=B1+1")
    wb.set("B1", "=A1+1")
    assert is_err(wb.get("A1"), "#CYCLE!") and is_err(wb.get("B1"), "#CYCLE!")
    wb.set("B1", "5")
    assert num(wb.get("A1"), 6.0) and num(wb.get("B1"), 5.0)


def test_cycle_through_untaken_branch():
    wb = Workbook()
    wb.set("A1", "=IF(TRUE, 1, A1)")
    assert is_err(wb.get("A1"), "#CYCLE!")


def test_cycle_downstream_and_iferror():
    wb = Workbook()
    wb.set("A1", "=B1")
    wb.set("B1", "=C1")
    wb.set("D1", "=A1+1")
    wb.set("E1", '=IFERROR(A1, "caught")')
    wb.set("F1", "=ISERROR(B1)")
    wb.set("C1", "=A1")
    for ref in ("A1", "B1", "C1", "D1"):
        assert is_err(wb.get(ref), "#CYCLE!"), ref
    assert wb.get("E1") == "caught"
    assert wb.get("F1") is True
    wb.set("C1", "5")
    assert num(wb.get("A1"), 5.0) and num(wb.get("B1"), 5.0)
    assert num(wb.get("D1"), 6.0)
    assert num(wb.get("E1"), 5.0)
    assert wb.get("F1") is False


def test_cycle_cells_are_not_counted():
    wb = Workbook()
    wb.set("B1", "=A1")
    assert delta(wb, "A1", "=B1") == 0
    assert is_err(wb.get("A1"), "#CYCLE!")


def test_cycle_plus_dependent_count():
    wb = Workbook()
    wb.set("C1", "=A1")
    wb.set("B1", "=A1")
    # Closing the loop: A1 and B1 become #CYCLE!, C1 is evaluated once.
    assert delta(wb, "A1", "=B1") == 1
    assert is_err(wb.get("C1"), "#CYCLE!")


def test_cycle_across_sheets():
    wb = Workbook()
    wb.add_sheet("Data")
    wb.set("A1", "=Data!A1")
    wb.set("Data!A1", "=Sheet1!A1")
    assert is_err(wb.get("A1"), "#CYCLE!")
    assert is_err(wb.get("Data!A1"), "#CYCLE!")
    wb.set("Data!A1", "3")
    assert num(wb.get("A1"), 3.0)


def test_missing_sheet_resolves_when_added():
    wb = Workbook()
    wb.set("A1", "=Data!A1+1")
    wb.set("A2", "=A1*10")
    assert is_err(wb.get("A1"), "#REF!") and is_err(wb.get("A2"), "#REF!")
    wb.add_sheet("data")
    assert num(wb.get("A1"), 1.0) and num(wb.get("A2"), 10.0)
    wb.set("DATA!A1", "5")
    assert num(wb.get("A2"), 60.0)
    wb.undo()
    assert num(wb.get("A2"), 10.0)
    wb.undo()
    assert is_err(wb.get("A1"), "#REF!") and is_err(wb.get("A2"), "#REF!")


def test_missing_sheet_range_resolves_when_added():
    wb = Workbook()
    wb.set("A1", "=SUM(Later!A1:A3)")
    assert is_err(wb.get("A1"), "#REF!")
    wb.add_sheet("Later")
    assert num(wb.get("A1"), 0.0)
    wb.set("Later!A2", "8")
    assert num(wb.get("A1"), 8.0)


def test_cross_sheet_range_dependency():
    wb = Workbook()
    wb.add_sheet("Data")
    wb.set("B1", "=SUM(Data!A1:A3)")
    assert delta(wb, "Data!A2", "4") == 1
    assert num(wb.get("B1"), 4.0)
    assert delta(wb, "A2", "100") == 0


def test_dependents_see_updated_values_in_order():
    wb = Workbook()
    wb.set("A1", "1")
    wb.set("Z9", "=A1*2")
    wb.set("B2", "=Z9+A1")
    wb.set("C3", "=B2*Z9")
    wb.set("A1", "3")
    assert num(wb.get("Z9"), 6.0)
    assert num(wb.get("B2"), 9.0)
    assert num(wb.get("C3"), 54.0)


def test_large_fan_out_count():
    wb = Workbook()
    wb.set("A1", "1")
    for i in range(1, 301):
        wb.set(f"B{i}", "=A1+1")
    wb.set("C1", "=SUM(B1:B300)")
    assert delta(wb, "A1", "2") == 301
    assert num(wb.get("C1"), 900.0)
