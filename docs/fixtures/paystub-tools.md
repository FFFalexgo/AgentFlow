**Paystub fixture tools**

The `dlmlfraud_124_paystub_test` fixture uses `sum_line_items` for `current_gross_pay_check` and both `sum_line_items` and `values_match` for `current_total_deductions_check`. These references are configured in the package's `overlay.json`.

`sum_line_items(values)` uses Python's floating-point sum and returns zero for an empty list. `values_match(computed, reported, tolerance=1.00)` accepts an absolute difference less than or equal to the tolerance. The default allows a one-dollar difference; callers can supply another tolerance.

`tools/paystub_tools.py` defines the sum tool and re-exports the comparison tool from `fixtures/shared_tools/comparison_tools.py`. Run from the repository root so the `fixtures` package is importable. Workspace initialization snapshots `paystub_tools.py`; it does not snapshot the imported shared comparison module. Reproducing an execution therefore also requires the corresponding repository version of `fixtures/shared_tools`.

Run the offline fixture tests from the repository root:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/fixtures/test_paystub_tools.py -q
```
