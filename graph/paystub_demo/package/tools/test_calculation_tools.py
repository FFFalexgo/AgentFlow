"""Tests for the paystub_standard calculation tools' subset-sum solver.

Run from this directory:
    python -m pytest tools/test_calculation_tools.py -v
"""

import calculation_tools as m


def _items(pairs: list[tuple[str, float]]) -> list[dict]:
    return [{"label": label, "value": value} for label, value in pairs]


def test_full_sum_matches_no_drop():
    res = m.find_matching_subset(_items([("a", 10.0), ("b", 20.0), ("c", 5.0)]), 35.0)
    assert res["found"] is True
    assert res["dropped"] == []
    assert res["computed"] == 35.0


def test_drops_the_single_spurious_row():
    res = m.find_matching_subset(_items([("a", 10.0), ("b", 20.0), ("dup", 20.0)]), 30.0)
    assert res["found"] is True
    # b and dup have identical values, so dropping either is a correct single-drop solution.
    assert len(res["dropped"]) == 1
    assert res["dropped"][0] in ("b", "dup")
    assert res["computed"] == 30.0


def test_prefers_largest_subset_over_coincidental_small_one():
    # 30 could be {30} alone, but the full set {10,20} also sums to 30; prefer dropping fewest.
    res = m.find_matching_subset(_items([("a", 10.0), ("b", 20.0), ("c", 30.0)]), 30.0)
    assert res["found"] is True
    # Dropping one item (c) keeps the most rows; the lone {c} match would drop two.
    assert res["dropped"] == ["c"]


def test_task49_matches_ground_truth_subset():
    items = _items([
        ("Commission", 71727.13), ("Bonus", 106727.67), ("Stat Holid", 7214.68),
        ("Sick Pay", 681.84), ("Demo Benef", 9850.00), ("Vac Accrua", 4500.59),
        ("Vac paid", 4260.59), ("Vac owed", 240.00), ("BonVacAcc", 6340.70),
        ("BonVacPaid", 6340.70), ("BonVacOwed", 0.00), ("EI hours", 1864.00),
    ])
    res = m.find_matching_subset(items, 196952.61)
    assert res["found"] is True
    assert res["computed"] == 196952.61
    # Ground-truth subset for page 53822896.
    kept = set(res["subset"])
    assert {"Commission", "Bonus", "Stat Holid", "Sick Pay", "Vac paid", "BonVacPaid"} <= kept
    assert {"Demo Benef", "Vac Accrua", "BonVacAcc", "Vac owed", "EI hours"} <= set(res["dropped"])


def test_no_match_reports_candidates():
    res = m.find_matching_subset(_items([("a", 10.0)]), 7.0)
    assert res["found"] is False
    assert "reason" in res
    assert res["non_zero_items"] == [{"label": "a", "value": 10.0}]


def test_zero_target_with_only_zero_rows():
    res = m.find_matching_subset(_items([("z", 0.0)]), 0.0)
    assert res["found"] is True
    assert res["computed"] == 0.0


def test_too_many_nonzero_items_bails_safely():
    items = _items([(f"r{i}", float(i + 1)) for i in range(m.MAX_SUBSET_ITEMS + 1)])
    res = m.find_matching_subset(items, 1.0)
    assert res["found"] is False
    assert "max supported" in res["reason"]


def test_cent_precision_no_float_drift():
    res = m.find_matching_subset(_items([("a", 0.10), ("b", 0.20)]), 0.30)
    assert res["found"] is True
    assert res["dropped"] == []
