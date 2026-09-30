#!/usr/bin/env python3
"""Generate the paystub_standard authoring plan for policy2graph compile."""
import json
from pathlib import Path

CALC_CONVENTIONS = (
    "\n\nOutput conventions:\n"
    "- `verification` must contain exactly: `calculation`, `stated`, `valid`, `_sources`. "
    "No other fields (no `formula`, `calculated`, `calculated_value`, `stated_value`, or `computed`).\n"
    '- `calculation`: arithmetic expression formatted as "<formula> = <computed_value>". '
    'Empty string "" when skipped.\n'
    "- `stated`: value from the document's own printed summary line. "
    'Empty string "" when absent. Never re-derive from line items.\n'
    "- `valid`: true when calculation matches stated; false when mismatched; null when the stated "
    "value does not exist or the formula is empty (rule is skipped).\n"
    '- Skip: set valid: null, calculation: "", stated: "" when the stated value is absent '
    "from the document, or the formula is empty (required operands missing or non-numerical).\n"
    '- Ghost-zero: when all formula operands and the stated value are zero, set valid: null, calculation: "".\n'
    "- Monetary normalization: strip commas and ensure full decimal for formula values "
    '(e.g. "52000" becomes "52000.00"). Record source values verbatim in `_sources`.\n'
    "- Bilingual: paystub may be in English or French. Key equivalents: "
    '"Gains à ce jour"/"Gains date" = YTD Gross Pay (never Net Pay), '
    '"Retenues totales" = Total Deductions, "Paie nette" = Net Pay, '
    '"Rémunération régulière" = Regular Pay, "Salaire Brut" = Gross Salary, '
    '"Régime de retraite"/"Rentes" = Pension Plan (deduction, not earnings), '
    '"Date de paiement"/"Date de chèque" = Pay Date, "Maladie" = Sick (ambiguous).'
)

EXCLUSION_LIST = (
    "\n\nDeduction exclusion list (NOT earnings — never include in gross pay): "
    "Federal Tax, Provincial Tax, CPP, CPP2, QPP, QPP2, EI, Union Dues, Pension Plan, "
    "Group Benefits, Garnishments, Taxable Benefits (TB), Advance Repayments. "
    "When a label is ambiguous, ask: does it increase the employee's gross pay? If not, exclude it."
)

CTRL = {
    "on_missing_input": "needs_review",
    "on_invalid_output": "retry",
    "on_error": "needs_review",
    "max_attempts": 2,
}

REF3 = [{"source_id": "policy", "segment_id": "segment_3"}]
REF4 = [{"source_id": "policy", "segment_id": "segment_4"}]
REF5 = [{"source_id": "policy", "segment_id": "segment_5"}]

ALL_CALC_NODES = [
    "current_base_pay_check", "current_gross_pay_check", "ytd_gross_pay_check",
    "current_total_deductions_check", "ytd_total_deductions_check",
    "current_net_pay_check", "ytd_net_pay_check",
]
ALL_NODES = ALL_CALC_NODES + ["expected_fields_check", "numerical_fields_check", "ei_check", "cpp_check"]

# ── segments ────────────────────────────────────────────────────────────────

segments = [
    {
        "segment_id": "segment_1",
        "title": "Description and Rule Inventory",
        "locator": {"start": "## 1. Detailed Description (line 10)", "end": "## 2. Calculation Rules (line 38)"},
        "text": "This skill verifies a standard (non-government) Canadian paystub against fraud-detection rules. "
                "Rule inventory defines 11 output keys: Current_Base_Pay, Current_Gross_Pay, YTD_Gross_Pay, "
                "Current_Total_Deductions, YTD_Total_Deductions, Current_Net_Pay, YTD_Net_Pay, Expected_Fields, "
                "Numerical_Fields, EI, CPP.",
    },
    {
        "segment_id": "segment_2",
        "title": "Calculation Rules Shared Framework",
        "locator": {"start": "## 2. Calculation Rules (Shared Framework) (line 38)", "end": "## 3. Rule: Current_Base_Pay (line 88)"},
        "text": "Shared calc conventions: verification fields (calculation, stated, valid, _sources), skip rules, "
                "ghost-zero handling, monetary normalization, deduction exclusion list, bilingual support labels.",
    },
    {
        "segment_id": "segment_3",
        "title": "Calculation Rules",
        "locator": {"start": "## 3. Rule: Current_Base_Pay (line 88)", "end": "## 10. Rule: Expected_Fields (line 178)"},
        "text": "Rules §3–§9: Current_Base_Pay (rate × hours), Current_Gross_Pay (sum current earnings), "
                "YTD_Gross_Pay (sum YTD earnings), Current_Total_Deductions (sum current deductions), "
                "YTD_Total_Deductions (sum YTD deductions), Current_Net_Pay (gross − deductions), "
                "YTD_Net_Pay (YTD gross − YTD deductions).",
    },
    {
        "segment_id": "segment_4",
        "title": "Field and Content Checks",
        "locator": {"start": "## 10. Rule: Expected_Fields (line 178)", "end": "## 12. Rule: EI (line 224)"},
        "text": "Rule §10: Expected_Fields — check presence of 8 required fields. "
                "Rule §11: Numerical_Fields — verify all numerical cells contain numbers, not text.",
    },
    {
        "segment_id": "segment_5",
        "title": "Government Deduction Cap Checks",
        "locator": {"start": "## 12. Rule: EI (line 224)", "end": "end of document"},
        "text": "Rule §12: EI — validate YTD EI against annual cap. "
                "Rule §13: CPP — validate YTD CPP/CPP2/QPP against annual caps with branch determination.",
    },
]

# ── source items ────────────────────────────────────────────────────────────

source_items = [
    # segment_1
    {"source_item_id": "item_1", "segment_id": "segment_1",
     "text": "This skill verifies a standard (non-government) Canadian paystub against fraud-detection rules.",
     "disposition": "descriptive"},
    {"source_item_id": "item_2", "segment_id": "segment_1",
     "text": "Rule inventory table: 11 output keys with fixed names and rule descriptions. "
             "In every rule's output, the rule field must be the exact Rule Description from the table. "
             "Output keys are fixed. No outcome field.",
     "disposition": "memory"},
    # segment_2
    {"source_item_id": "item_3", "segment_id": "segment_2",
     "text": "Shared output fields: calculation (formula = computed_value), stated (from document summary), "
             "valid (boolean or null). verification must contain only calculation, stated, valid, _sources.",
     "disposition": "memory"},
    {"source_item_id": "item_4", "segment_id": "segment_2",
     "text": "Skip rules: skip when stated value absent or formula empty. Ghost-zero: all zero → valid null, "
             "calculation empty.",
     "disposition": "memory"},
    {"source_item_id": "item_5", "segment_id": "segment_2",
     "text": "Monetary value normalization: strip commas, ensure .00 decimal for working values. "
             "Source values verbatim.",
     "disposition": "memory"},
    {"source_item_id": "item_6", "segment_id": "segment_2",
     "text": "Deduction exclusion list: Federal Tax, Provincial Tax, CPP, CPP2, QPP, QPP2, EI, Union Dues, "
             "Pension Plan, Group Benefits, Garnishments, Taxable Benefits (TB), Advance Repayments.",
     "disposition": "memory"},
    {"source_item_id": "item_7", "segment_id": "segment_2",
     "text": "Bilingual support: French equivalents for paystub labels.",
     "disposition": "memory"},
    # segment_3
    {"source_item_id": "item_8", "segment_id": "segment_3",
     "text": "Current_Base_Pay: base pay = rate × hours. Normalization: if rate equals base pay, use rate alone. "
             "Skip if hours/rate missing or rate not hourly.",
     "disposition": "node"},
    {"source_item_id": "item_9", "segment_id": "segment_3",
     "text": "Current_Gross_Pay: sum current-period earnings items. Include earnings (Regular Pay, Overtime, "
             "Vacation Pay, etc.), exclude deductions. Sick/Maladie is ambiguous.",
     "disposition": "node"},
    {"source_item_id": "item_10", "segment_id": "segment_3",
     "text": "YTD_Gross_Pay: same logic as Current_Gross_Pay applied to YTD column.",
     "disposition": "node"},
    {"source_item_id": "item_11", "segment_id": "segment_3",
     "text": "Current_Total_Deductions: sum all current-period deduction items. Exclude non-numerical.",
     "disposition": "node"},
    {"source_item_id": "item_12", "segment_id": "segment_3",
     "text": "YTD_Total_Deductions: same logic as Current_Total_Deductions applied to YTD column.",
     "disposition": "node"},
    {"source_item_id": "item_13", "segment_id": "segment_3",
     "text": "Current_Net_Pay: net = current gross − current total deductions. Use document summary or "
             "calculated values.",
     "disposition": "node"},
    {"source_item_id": "item_14", "segment_id": "segment_3",
     "text": "YTD_Net_Pay: same logic as Current_Net_Pay applied to YTD column.",
     "disposition": "node"},
    # segment_4
    {"source_item_id": "item_15", "segment_id": "segment_4",
     "text": "Expected_Fields: check presence of Employer_Name, Current_Regular_Pay, YTD_Regular_Pay, Pay_Date, "
             "YTD_CPP_QPP, Current_CPP_QPP, YTD_EI, Current_EI. Normalization rules for each field.",
     "disposition": "node"},
    {"source_item_id": "item_16", "segment_id": "segment_4",
     "text": "Numerical_Fields: check all numerical cells for non-numeric content. Valid if only numbers/symbols, "
             "invalid if contains text.",
     "disposition": "node"},
    # segment_5
    {"source_item_id": "item_17", "segment_id": "segment_5",
     "text": "EI: validate YTD EI against annual cap using Pay_Date, Current_EI, YTD_EI from document. "
             "Skip if current non-zero. Invalid if both zero/blank. Compare YTD to cap otherwise.",
     "disposition": "node"},
    {"source_item_id": "item_18", "segment_id": "segment_5",
     "text": "CPP: validate CPP/CPP2/QPP against annual caps. Determine province, pay date, presentation "
             "branch (A-E). Branch-specific validity rules.",
     "disposition": "node"},
]

# ── target nodes ────────────────────────────────────────────────────────────

target_nodes = []

# 1. Current Base Pay
target_nodes.append({
    "node_id": "current_base_pay_check",
    "segment_id": "segment_3",
    "source_item_ids": ["item_8"],
    "title": "Current base pay check",
    "category": "process",
    "prompt": (
        "Read the paystub content from `html_table` in memory (the paystub image converted to HTML table format).\n\n"
        "Task: Verify the Current Base Pay calculation.\n"
        "Output key: `Current_Base_Pay`\n"
        'Rule: "The current base pay should equal rate * hours."\n\n'
        "Steps:\n"
        "1. From `html_table`, identify the hourly rate and hours worked for the current period.\n"
        "2. If rate equals the current base pay value, ignore hours and use the rate value alone as the formula.\n"
        "3. Skip the rule if: hours or rate are missing, empty, non-numerical, or zero; or if rate is not "
        "unambiguously hourly (e.g. labelled Weekly, Bi-weekly, Semi-monthly, Monthly, Annual).\n"
        "4. Read the stated Current Base Pay (or Regular Pay) total from the document's own printed summary line "
        "in `html_table`. If absent, skip.\n"
        "5. Calculate: rate × hours. Compare to stated value. Match → valid: true. Mismatch → valid: false."
        + CALC_CONVENTIONS
    ),
    "result_requirement": (
        'Return a JSON object keyed by `Current_Base_Pay` containing `rule` '
        '("The current base pay should equal rate * hours.") and `verification` '
        "with `calculation`, `stated`, `valid`, and `_sources`. "
        "Summarize the rate, hours, formula, stated value, and whether the check passed or was skipped."
    ),
    "policy_refs": REF3,
    "knowledge_refs": [],
    "skills": [],
    "control": CTRL,
    "next": ["current_gross_pay_check"],
})

# 2. Current Gross Pay
target_nodes.append({
    "node_id": "current_gross_pay_check",
    "segment_id": "segment_3",
    "source_item_ids": ["item_9"],
    "title": "Current gross pay check",
    "category": "process",
    "prompt": (
        "Read the paystub content from `html_table` in memory (the paystub image converted to HTML table format).\n\n"
        "Task: Verify the Current Gross Pay calculation.\n"
        "Output key: `Current_Gross_Pay`\n"
        'Rule: "The current gross pay should equal the sum of all current earnings items."\n\n'
        "Steps:\n"
        "1. From `html_table`, identify all current-period earnings rows.\n"
        "2. Include line items that increase pay: Regular Pay, Overtime, Vacation Pay, Bonus, Commission, "
        "Shift Premium, etc.\n"
        "3. Exclude non-earnings items (see deduction exclusion list below).\n"
        "4. Sick/Maladie items are ambiguous — use context to decide whether to include, exclude, or subtract. "
        "If truly indeterminate, exclude the row.\n"
        "5. Exclude any item with a non-numerical value.\n"
        "6. Read the stated Current Gross Pay from the document's own printed summary line in `html_table`. "
        "If absent → skip.\n"
        "7. If no valid earnings items remain → skip.\n"
        "8. Calculate: sum of all included current earnings items. Compare to stated. "
        "Match → valid: true. Mismatch → valid: false."
        + EXCLUSION_LIST
        + CALC_CONVENTIONS
    ),
    "result_requirement": (
        'Return a JSON object keyed by `Current_Gross_Pay` containing `rule` '
        '("The current gross pay should equal the sum of all current earnings items.") and `verification` '
        "with `calculation`, `stated`, `valid`, and `_sources`. "
        "List the earnings items included and excluded, the computed sum, the stated value, and whether the check passed."
    ),
    "policy_refs": REF3,
    "knowledge_refs": [],
    "skills": [],
    "control": CTRL,
    "next": ["ytd_gross_pay_check"],
})

# 3. YTD Gross Pay
target_nodes.append({
    "node_id": "ytd_gross_pay_check",
    "segment_id": "segment_3",
    "source_item_ids": ["item_10"],
    "title": "YTD gross pay check",
    "category": "process",
    "prompt": (
        "Read the paystub content from `html_table` in memory (the paystub image converted to HTML table format).\n\n"
        "Task: Verify the YTD Gross Pay calculation.\n"
        "Output key: `YTD_Gross_Pay`\n"
        'Rule: "The YTD gross pay should equal the sum of all YTD earnings items."\n\n'
        "Same logic as Current Gross Pay, applied to the YTD column:\n"
        "1. From `html_table`, identify all YTD earnings rows.\n"
        "2. Include items that increase pay: Regular Pay, Overtime, Vacation Pay, Bonus, Commission, "
        "Shift Premium, etc.\n"
        "3. Exclude non-earnings items (see deduction exclusion list below).\n"
        "4. Sick/Maladie: use context; if indeterminate, exclude.\n"
        "5. Exclude any item with a non-numerical value.\n"
        "6. Read the stated YTD Gross Pay from the document's own printed YTD summary line in `html_table`. "
        "If absent → skip.\n"
        "7. If no valid earnings items remain → skip.\n"
        "8. Calculate: sum of YTD earnings. Compare to stated. Match → valid: true. Mismatch → valid: false."
        + EXCLUSION_LIST
        + CALC_CONVENTIONS
    ),
    "result_requirement": (
        'Return a JSON object keyed by `YTD_Gross_Pay` containing `rule` '
        '("The YTD gross pay should equal the sum of all YTD earnings items.") and `verification` '
        "with `calculation`, `stated`, `valid`, and `_sources`. "
        "List the YTD earnings items included, the computed sum, the stated value, and whether the check passed."
    ),
    "policy_refs": REF3,
    "knowledge_refs": [],
    "skills": [],
    "control": CTRL,
    "next": ["current_total_deductions_check"],
})

# 4. Current Total Deductions
target_nodes.append({
    "node_id": "current_total_deductions_check",
    "segment_id": "segment_3",
    "source_item_ids": ["item_11"],
    "title": "Current total deductions check",
    "category": "process",
    "prompt": (
        "Read the paystub content from `html_table` in memory (the paystub image converted to HTML table format).\n\n"
        "Task: Verify the Current Total Deductions calculation.\n"
        "Output key: `Current_Total_Deductions`\n"
        'Rule: "The current total deductions should equal the sum of all current deduction items."\n\n'
        "Steps:\n"
        "1. From `html_table`, identify all current-period items in the deductions section.\n"
        "2. Exclude any item with a non-numerical value.\n"
        "3. Read the stated Current Total Deductions from the document's own printed deductions subtotal line "
        '(e.g. "Total Deductions", "Payroll Deductions") in `html_table`. If absent → skip.\n'
        "4. If no valid deduction items remain → skip.\n"
        "5. Calculate: sum of all included current deduction items. Compare to stated. "
        "Match → valid: true. Mismatch → valid: false."
        + CALC_CONVENTIONS
    ),
    "result_requirement": (
        'Return a JSON object keyed by `Current_Total_Deductions` containing `rule` '
        '("The current total deductions should equal the sum of all current deduction items.") and `verification` '
        "with `calculation`, `stated`, `valid`, and `_sources`. "
        "List the deduction items included, the computed sum, the stated value, and whether the check passed."
    ),
    "policy_refs": REF3,
    "knowledge_refs": [],
    "skills": [],
    "control": CTRL,
    "next": ["ytd_total_deductions_check"],
})

# 5. YTD Total Deductions
target_nodes.append({
    "node_id": "ytd_total_deductions_check",
    "segment_id": "segment_3",
    "source_item_ids": ["item_12"],
    "title": "YTD total deductions check",
    "category": "process",
    "prompt": (
        "Read the paystub content from `html_table` in memory (the paystub image converted to HTML table format).\n\n"
        "Task: Verify the YTD Total Deductions calculation.\n"
        "Output key: `YTD_Total_Deductions`\n"
        'Rule: "The YTD total deductions should equal the sum of all YTD deduction items."\n\n'
        "Same logic as Current Total Deductions, applied to the YTD column:\n"
        "1. From `html_table`, identify all YTD deduction items.\n"
        "2. Exclude any item with a non-numerical value.\n"
        "3. Read the stated YTD Total Deductions from the document's own printed YTD deductions subtotal line. "
        "If absent → skip.\n"
        "4. If no valid deduction items remain → skip.\n"
        "5. Calculate: sum of YTD deduction items. Compare to stated. "
        "Match → valid: true. Mismatch → valid: false."
        + CALC_CONVENTIONS
    ),
    "result_requirement": (
        'Return a JSON object keyed by `YTD_Total_Deductions` containing `rule` '
        '("The YTD total deductions should equal the sum of all YTD deduction items.") and `verification` '
        "with `calculation`, `stated`, `valid`, and `_sources`. "
        "List the YTD deduction items, computed sum, stated value, and whether the check passed."
    ),
    "policy_refs": REF3,
    "knowledge_refs": [],
    "skills": [],
    "control": CTRL,
    "next": ["current_net_pay_check"],
})

# 6. Current Net Pay
target_nodes.append({
    "node_id": "current_net_pay_check",
    "segment_id": "segment_3",
    "source_item_ids": ["item_13"],
    "title": "Current net pay check",
    "category": "process",
    "prompt": (
        "Read the paystub content from `html_table` in memory (the paystub image converted to HTML table format).\n\n"
        "Task: Verify the Current Net Pay calculation.\n"
        "Output key: `Current_Net_Pay`\n"
        'Rule: "The current net pay should equal current gross pay - current total deductions."\n\n'
        "Steps:\n"
        "1. From `html_table`, determine the Current Gross Pay and Current Total Deductions. "
        "Use the values from the document's own printed summary lines or independently calculated values.\n"
        "2. Exclude any operand with a non-numerical value.\n"
        "3. Read the stated Current Net Pay from the document's own dedicated printed Net Pay line in `html_table`. "
        "If no dedicated Net Pay line exists → skip.\n"
        "4. Calculate: Current Gross Pay − Current Total Deductions. Compare to stated. "
        "Match → valid: true. Mismatch → valid: false."
        + CALC_CONVENTIONS
    ),
    "result_requirement": (
        'Return a JSON object keyed by `Current_Net_Pay` containing `rule` '
        '("The current net pay should equal current gross pay - current total deductions.") and `verification` '
        "with `calculation`, `stated`, `valid`, and `_sources`. "
        "Report the gross pay, deductions, computed net pay, stated value, and whether the check passed."
    ),
    "policy_refs": REF3,
    "knowledge_refs": [],
    "skills": [],
    "control": CTRL,
    "next": ["ytd_net_pay_check"],
})

# 7. YTD Net Pay
target_nodes.append({
    "node_id": "ytd_net_pay_check",
    "segment_id": "segment_3",
    "source_item_ids": ["item_14"],
    "title": "YTD net pay check",
    "category": "process",
    "prompt": (
        "Read the paystub content from `html_table` in memory (the paystub image converted to HTML table format).\n\n"
        "Task: Verify the YTD Net Pay calculation.\n"
        "Output key: `YTD_Net_Pay`\n"
        'Rule: "The YTD net pay should equal YTD gross pay - YTD total deductions."\n\n'
        "Same logic as Current Net Pay, applied to the YTD column:\n"
        "1. From `html_table`, determine the YTD Gross Pay and YTD Total Deductions. "
        "Use the values from the document's own printed YTD summary lines or independently calculated values.\n"
        "2. Exclude any operand with a non-numerical value.\n"
        "3. Read the stated YTD Net Pay from the document's own dedicated printed YTD Net Pay line. "
        "If no dedicated YTD Net Pay line exists → skip.\n"
        "4. Calculate: YTD Gross Pay − YTD Total Deductions. Compare to stated. "
        "Match → valid: true. Mismatch → valid: false."
        + CALC_CONVENTIONS
    ),
    "result_requirement": (
        'Return a JSON object keyed by `YTD_Net_Pay` containing `rule` '
        '("The YTD net pay should equal YTD gross pay - YTD total deductions.") and `verification` '
        "with `calculation`, `stated`, `valid`, and `_sources`. "
        "Report the YTD gross, YTD deductions, computed YTD net, stated value, and whether the check passed."
    ),
    "policy_refs": REF3,
    "knowledge_refs": [],
    "skills": [],
    "control": CTRL,
    "next": ["expected_fields_check"],
})

# 8. Expected Fields
target_nodes.append({
    "node_id": "expected_fields_check",
    "segment_id": "segment_4",
    "source_item_ids": ["item_15"],
    "title": "Expected fields check",
    "category": "process",
    "prompt": (
        "Read `document_fields` from memory. This is a JSON object with pre-extracted fields from the paystub.\n\n"
        "Task: Verify that all expected fields are present in the document.\n"
        "Output key: `Expected_Fields`\n"
        'Rule: "The expected fields must be present in the document."\n\n'
        "Check these fields from `document_fields`:\n"
        "- `Employer_Name` — the organization name only (not address).\n"
        "- `Current_Regular_Pay` — current-period amount for standard regular pay or salary.\n"
        "- `YTD_Regular_Pay` — YTD amount for the same label.\n"
        "- `Pay_Date` — formatted as YYYYMMDD.\n"
        "- `YTD_CPP_QPP` — may appear as Government Pension.\n"
        "- `Current_CPP_QPP` — may appear as Government Pension.\n"
        "- `YTD_EI`\n"
        "- `Current_EI`\n\n"
        "Validity:\n"
        '- A field is present: true when its value in `document_fields` is non-blank; present: false with value: "" '
        "when blank or absent.\n"
        "- A field is valid: true when present and non-blank; valid: false when missing or blank.\n"
        "- Overall valid: true only when ALL 8 fields are valid."
    ),
    "result_requirement": (
        'Return a JSON object keyed by `Expected_Fields` containing `rule` '
        '("The expected fields must be present in the document."), '
        "`fields` (object mapping each field name to its value and valid status), "
        "and overall `valid`. Summarize which fields were found and which were missing."
    ),
    "policy_refs": REF4,
    "knowledge_refs": [],
    "skills": [],
    "control": CTRL,
    "next": ["numerical_fields_check"],
})

# 9. Numerical Fields
target_nodes.append({
    "node_id": "numerical_fields_check",
    "segment_id": "segment_4",
    "source_item_ids": ["item_16"],
    "title": "Numerical fields check",
    "category": "process",
    "prompt": (
        "Read the paystub content from `html_table` in memory (the paystub image converted to HTML table format).\n\n"
        "Task: Verify that all numerical fields contain numerical values, not text.\n"
        "Output key: `Numerical_Fields`\n"
        'Rule: "All numerical fields have numerical values, not text."\n\n'
        "Check every cell in `html_table` that is expected to contain a number.\n\n"
        "Validity:\n"
        "- A cell is valid if it is: empty, or contains only numbers, symbols, or punctuation "
        '(e.g. $, comma, period, hyphen).\n'
        "- A cell is invalid if it contains text where a number is expected "
        '(e.g. "amount", "three hundred").\n'
        "- Consider whether special characters or symbols make sense for financial or business reasons "
        "before marking a cell invalid.\n"
        "- Overall valid: true if ALL numerical cells are valid; false if ANY cell is invalid.\n"
        "- Record each invalid cell when found."
    ),
    "result_requirement": (
        'Return a JSON object keyed by `Numerical_Fields` containing `rule` '
        '("All numerical fields have numerical values, not text."), '
        "`invalid_cells` (array of invalid cells found, each with field name and value), "
        "and `valid`. Summarize the check result."
    ),
    "policy_refs": REF4,
    "knowledge_refs": [],
    "skills": [],
    "control": CTRL,
    "next": ["ei_check"],
})

# 10. EI Check
target_nodes.append({
    "node_id": "ei_check",
    "segment_id": "segment_5",
    "source_item_ids": ["item_17"],
    "title": "EI annual limit check",
    "category": "process",
    "prompt": (
        "Read `document_fields` from memory to obtain `Pay_Date`, `Current_EI`, and `YTD_EI`.\n"
        "Look up the annual EI cap from the `ei_data` resource file for the pay year derived from `Pay_Date`.\n\n"
        "Task: Validate the YTD EI deductions against the annual cap.\n"
        "Output key: `EI`\n"
        'Rule: "YTD EI deductions should be within the annual limit if current EI deductions are 0."\n\n'
        "Normalization:\n"
        "- Format Pay_Date as YYYYMMDD.\n"
        '- Record Current and YTD as the verbatim string from `document_fields`.\n'
        '- When a value is present but zero, use "0" (not "0.00").\n'
        '- When a value is absent, use "".\n\n'
        "Validity rules:\n"
        "- If Current EI is non-zero → skip the check, valid: true.\n"
        "- If Current EI is 0 or blank AND YTD EI is also 0 or blank → valid: false.\n"
        "- If Current EI is 0 or blank AND YTD EI is not 0 or blank → "
        "if YTD EI ≤ EI cap → valid: true; otherwise → valid: false."
    ),
    "result_requirement": (
        'Return a JSON object keyed by `EI` containing `rule` '
        '("YTD EI deductions should be within the annual limit if current EI deductions are 0."), '
        "the Pay_Date, Current and YTD EI values, the applicable annual cap, and `valid`. "
        "Summarize the check result."
    ),
    "policy_refs": REF5,
    "knowledge_refs": [],
    "skills": [],
    "control": CTRL,
    "next": ["cpp_check"],
})

# 11. CPP Check
target_nodes.append({
    "node_id": "cpp_check",
    "segment_id": "segment_5",
    "source_item_ids": ["item_18"],
    "title": "CPP/QPP annual limit check",
    "category": "process",
    "prompt": (
        "Read `document_fields` from memory to obtain `Pay_Date`, `Current_CPP_QPP`, `YTD_CPP_QPP`, "
        "and `Employee_Address` (used to determine the employee's province).\n"
        "Read `html_table` from memory to identify whether CPP2/QPP2 is listed separately, "
        "combined under Government Pension, or absent, and to read YTD_Gross_Pay "
        "(needed for CPP2/QPP2 pensionable cap check).\n"
        "Look up annual caps from `cpp_data`, `cpp2_data`, `qpp_data`, `qpp2_data` resource files "
        "for the pay year derived from `Pay_Date`.\n\n"
        "Task: Validate the YTD CPP/CPP2/QPP deductions against the applicable annual caps.\n"
        "Output key: `CPP`\n"
        'Rule: "YTD CPP/CPP2/QPP deductions should be within the annual limit if current CPP/CPP2/QPP '
        'deductions are 0."\n\n'
        "Normalization:\n"
        "- Determine the employee's province as a two-letter code from `document_fields.Employee_Address`. "
        "If province cannot be determined → valid: false for all pension entries.\n"
        "- Format Pay_Date as YYYYMMDD.\n"
        "- If province is QC → use QPP/QPP2 caps. Otherwise → use CPP/CPP2 caps.\n"
        '- When a value is present but zero, use "0" (not "0.00"). When absent, use "".\n\n'
        "Determine pension presentation branch:\n"
        "- Branch A (Pre-2024): Pay_Date < 20240101 → CPP or QPP only.\n"
        "- Branch B (Separate post-2024): Pay_Date ≥ 20240101 and CPP/QPP and CPP2/QPP2 are listed as "
        "separate rows → check CPP+CPP2 or QPP+QPP2.\n"
        "- Branch C (Combined Government Pension): Pay_Date ≥ 20240101 and both combined under "
        '"Government Pension" → use Combined_CPP key.\n'
        "- Branch D (Combined under CPP/QPP, over cap): Pay_Date ≥ 20240101, only CPP/QPP displayed, "
        "YTD_Gross_Pay > pensionable cap → use Combined_CPP key.\n"
        "- Branch E (CPP only, under cap): Pay_Date ≥ 20240101, only CPP/QPP displayed, "
        "YTD_Gross_Pay ≤ pensionable cap → CPP or QPP only, CPP2/QPP2 not yet required.\n\n"
        "Validity rules per branch:\n\n"
        "Branch A — Pre-2024 (CPP or QPP only):\n"
        "- Current non-zero → skip, valid: true.\n"
        "- Both current and YTD 0/blank → valid: false.\n"
        "- Current 0/blank, YTD not 0/blank → if YTD ≤ cap → valid: true; else valid: false.\n\n"
        "Branch B — Separate CPP + CPP2 (or QPP + QPP2), post-2024:\n"
        "Apply Branch A logic independently to each of CPP/QPP and CPP2/QPP2.\n"
        "For CPP2/QPP2 specifically: when both current and YTD are 0/blank, check YTD_Gross_Pay: "
        'if YTD_Gross_Pay ≤ pensionable cap → valid: true with note "CPP2/QPP2 not required"; '
        "otherwise → valid: false.\n\n"
        "Branch C & D — Combined under Combined_CPP:\n"
        "Cap = CPP/QPP cap + CPP2/QPP2 cap for the pay year.\n"
        "- Current non-zero → skip, valid: true.\n"
        "- Both current and YTD 0/blank → valid: false.\n"
        "- Current 0/blank, YTD not 0/blank → if YTD ≤ combined cap → valid: true; else valid: false.\n\n"
        "Branch E — Post-2024, CPP only, under pensionable cap:\n"
        "Apply Branch A logic to CPP/QPP row only. Do not add CPP2/QPP2 sub-entry.\n\n"
        "For Quebec employees, replace CPP/CPP2 keys with QPP/QPP2 throughout. "
        "Combined_CPP key name is unchanged regardless of province."
    ),
    "result_requirement": (
        'Return a JSON object keyed by `CPP` containing `rule` '
        '("YTD CPP/CPP2/QPP deductions should be within the annual limit if current CPP/CPP2/QPP deductions are 0."), '
        "the Pay_Date, province, determined branch (A-E), the pension entries with their Current/YTD values "
        "and applicable caps, and `valid` for each entry. Summarize the check result."
    ),
    "policy_refs": REF5,
    "knowledge_refs": [],
    "skills": [],
    "control": CTRL,
    "next": [],
})

# ── memory variables ────────────────────────────────────────────────────────

memory_variables = [
    {
        "name": "page_map",
        "definition": "Mapping of page keys to their image and OCR file paths within the request documents.",
        "scope": "document",
        "kind": "runtime",
        "consuming_node_ids": ALL_NODES,
    },
    {
        "name": "html_table",
        "definition": (
            "The paystub image content converted to HTML table format, "
            "enabling agents to clearly read and parse the structured tabular data."
        ),
        "scope": "document",
        "kind": "runtime",
        "consuming_node_ids": [
            "current_base_pay_check", "current_gross_pay_check", "ytd_gross_pay_check",
            "current_total_deductions_check", "ytd_total_deductions_check",
            "current_net_pay_check", "ytd_net_pay_check",
            "numerical_fields_check", "cpp_check",
        ],
    },
    {
        "name": "document_fields",
        "definition": (
            "Fields extracted from the paystub document by the pre-run hook. "
            "JSON object with keys: Employer_Name, Employee_Address, Current_Regular_Pay, YTD_Regular_Pay, "
            "Pay_Date, Start_Date, End_Date, YTD_CPP_QPP, Current_CPP_QPP, YTD_EI, Current_EI. "
            'A field set to "" means it was not found in the source.'
        ),
        "scope": "document",
        "kind": "runtime",
        "consuming_node_ids": ["expected_fields_check", "ei_check", "cpp_check"],
    },
]

# ── plan assembly ───────────────────────────────────────────────────────────

plan = {
    "plan_metadata": {
        "policy_id": "paystub_standard",
        "graph_id": "paystub_standard",
        "graph_version": "1.0.0",
        "generated_at": "2026-08-18T20:10:00Z",
        "model": "Claude Opus 4 (GitHub Copilot)",
        "reasoning_effort": "high",
    },
    "policy_sources": {
        "policy": {
            "title": "Paystub Standard Check",
            "version": "0.1.0",
            "uri": "policy.md",
        }
    },
    "segments": segments,
    "source_items": source_items,
    "target_nodes": target_nodes,
    "entry_nodes": ["current_base_pay_check"],
    "memory_variables": memory_variables,
    "topology_transformations": [
        {
            "kind": "reroute",
            "description": (
                "Document observation handled by pre-run hook instead of observe nodes. "
                "Hook populates page_map, html_table, and document_fields in memory; "
                "all process nodes read from these memory variables."
            ),
            "affected_node_ids": ["current_base_pay_check"],
        }
    ],
    "warnings": [
        {
            "code": "no_observe_nodes",
            "message": "No observe nodes in graph; document reading handled by pre-run hook.",
        },
        {
            "code": "ei_cpp_data_external",
            "message": "EI/CPP/QPP cap data referenced from resource CSV files, not embedded in graph.",
        },
    ],
    "review_status": "generated",
}

# ── write ───────────────────────────────────────────────────────────────────

out = Path(__file__).resolve().parent / "authoring-plan.json"
out.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(f"wrote {out}")
