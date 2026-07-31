# Legacy Node to Adapted Graph and Policy Source Comparison

## Purpose

This review compares every node in the legacy SOPStruct graph with the generated [`graph.json`](../graph.json), [`overlay.json`](../overlay.json), and the authoritative [`policy.md`](../policy.md). It accounts for retained, transformed, reordered, and removed nodes.

The review distinguishes structural validity from semantic correctness. A node may validate against the JSON Schema while still failing to implement the policy during execution.

## Summary

| Measure | Result |
| --- | --- |
| Legacy nodes | 28 |
| Adapted nodes | 23 |
| Retained legacy nodes | 23 |
| Removed legacy nodes | 5 |
| Retained nodes assigned to their source SOPStruct segment | 23 of 23 |
| Legacy `static_prompt` values preserved verbatim in the overlay | 22 of 22 |
| Schema validation | Passed |
| Material execution defects | 1 |
| Additional semantic clarifications required | 5 |

All legacy nodes are accounted for. The smaller adapted node count results from removing one non-executable policy summary, one configuration prohibition, and three redundant terminal nodes.

## Root and Structural Comparison

| Legacy field | Adapted treatment | Assessment |
| --- | --- | --- |
| `sop_metadata` | Replaced by `graph_metadata` and `policy_sources` | Appropriate. Counts are derived rather than stored. The policy ID and version are retained. |
| `segments` | Preserved as `segments`, with identifiers normalized to `segment_1` through `segment_8` | Correct. Titles and node origins are preserved. Segment 1 is empty because its only legacy node was non-executable. |
| `structured_sop` | Converted to the `nodes` map | Correct structural migration. Category and routing semantics require node-level review below. |
| `edges` | Compiled into each node's `next` or `branches` | Correct schema adaptation. Some ordering was intentionally corrected to make supporting operations precede the checks that depend on them. |
| `initial_state` | Not emitted as a graph field | Consistent with the current schema. Runtime information is supplied through memory and executor context. |
| `goal_state` | Replaced by terminal branches on `decide_final_disposition` | Correct. The three legacy terminal nodes no longer need separate executable operations. |
| `validation` | Not embedded in the graph | Correct. Validation results belong in conversion and review artifacts. |
| `static_prompt` | Copied verbatim into node guidance in `overlay.json` | Correct separation of human-authored guidance from policy-derived graph prompts. |

## Node-by-Node Comparison

| Legacy node | Policy source | Legacy representation | Adapted representation | Routing comparison | Assessment |
| --- | --- | --- | --- | --- | --- |
| `knowledge_policy_summary` | [Policy Summary](#source-policy-summary) | Non-executable `Knowledge` node containing a policy overview | Removed; `segment_1` remains with no executable nodes | Legacy entry routing through the summary was removed; `check_1_1_side_by_side_template` is now the entry node | **Correctly removed.** Detailed rules remain grounded in their source segments. |
| `check_1_1_side_by_side_template` | [§1.1](#source-11-side-by-side-template-results) | `Information Processing`; present submitted document and matched template side by side | `process`; creates a directly comparable side-by-side presentation and retains whether the presentation requirement was met | Same successor: `check_1_2_french_localization` | **Correct.** The matched template is required by the policy even though it is not a predefined memory variable. |
| `check_1_2_french_localization` | [§1.2](#source-12-french-localization-of-rules) | `Information Processing`; localize checked rules or line items for French paystubs | `process`; localizes applicable labels and records not-applicable for non-French documents | Same successor: `check_2_1_government_paystub_suppression` | **Correct.** The adapted prompt adds a useful explicit non-French case without changing the requirement. |
| `check_2_1_government_paystub_suppression` | [§2.1](#source-21-government-paystub-rule-suppression) | `Information Processing`; identify government documents and suppress standard checks | `process`; instructs the agent to enable or suppress checks and require review if a limited set is unavailable | Still routes unconditionally to `check_2_2_skip_blank_pages`, followed by every standard check | **Incorrect execution design.** A prompt cannot change graph scheduling. The graph executes the checks that the policy requires it to suppress. This must be represented through routing or executor-supported enablement. |
| `check_2_2_skip_blank_pages` | [§2.2](#source-22-skip-blank-pages) | `Information Processing`; detect and skip blank pages | `process`; excludes blank pages and retains evidence that validation was not run on them | Legacy next was the removed CPP2 node; adapted next is the reordered aggregation node | **Correct.** Blank-page exclusion now occurs before aggregation and validation. |
| `check_2_3_remove_cpp2_validation` | [§2.3](#source-23-remove-cpp2-validation) | Executable `Information Processing` node for a configuration prohibition | Removed; the CPP2 prohibition is added to the pension-limit node | Bypassed rather than scheduled | **Removal is correct, absorption is incomplete.** CPP2 should not be an executable check, but the receiving pension node still needs the corrections described below. |
| `check_3_1_expected_field_presence` | [§3.1](#source-31-expected-field-presence-check) | `Information Processing`; locate expected fields and capture values | `observe`; captures every expected value, alias, empty value, and source evidence | Same logical successor: `check_3_2_numerical_field_content` | **Correct.** `observe` better represents the operation. The policy's Reject severity correctly replaces the legacy Suspicious severity. |
| `check_3_2_numerical_field_content` | [§3.2](#source-32-numerical-field-content-check) | `Information Processing`; contextual content validation with pass/fail text | `decide`; bounded outcomes `valid_content` and `invalid_content` | Both outcomes continue to `check_3_3_payment_date_alias`, preserving full-check execution | **Correct.** The bounded result records the validation status while allowing later checks to continue. |
| `check_3_3_payment_date_alias` | [§3.3](#source-33-payment-date-alias-detection) | `Information Processing`; find payment date through aliases | `observe`; retains the date, matched alias, evidence, or an explicit missing observation | Same successor: `check_3_4_identify_valid_pay_types` | **Correct.** The extracted date remains available for later date checks. |
| `check_3_4_identify_valid_pay_types` | [§3.4](#source-34-identify-valid-pay-types) | `Information Processing`; recognize regular or alternative English and French pay types | `decide`; outcomes `regular_pay_found`, `valid_alternative_found`, and `no_valid_pay_type_found` | All outcomes continue to `check_4_1_current_base_pay` | **Needs clarification.** The source says to apply “existing validation behavior” when no valid type is found but does not define that behavior. The adapted graph should require review instead of leaving the fallback implicit. |
| `check_4_1_current_base_pay` | [§4.1](#source-41-current-base-pay-check) | `Information Processing`; calculate rate × hours with blank-formula and rate-equals-base exceptions | `decide`; outcomes `matches`, `does_not_match`, and `formula_blank` | All outcomes continue to `check_4_2_current_gross_pay` | **Mostly correct.** `formula_blank` should explicitly be neutral and not a failed check so final disposition cannot misclassify it. |
| `check_4_2_current_gross_pay` | [§4.2](#source-42-current-gross-pay-check) | `Information Processing`; sum current earnings and exclude non-earnings and non-numerical items | `decide`; `matches` or `does_not_match`, retaining included and excluded items and calculations | Adapted next is the reordered sick-adjustment node instead of YTD gross pay | **Correct.** The calculation meaning is preserved and the reordered successor prepares later YTD checks. |
| `check_4_3_ytd_gross_pay` | [§4.3](#source-43-ytd-gross-pay-check) | `Information Processing`; sum YTD earnings | `decide`; recalculates after supported sick adjustments and returns `matches` or `does_not_match` | Moved after `check_4_9_sick_adjustment_ytd`; next is reordered sign normalization | **Correct.** Supporting adjustment now precedes the calculation it governs. |
| `check_4_4_current_total_deductions` | [§4.4](#source-44-current-total-deductions-check) | `Information Processing`; sum current deductions | `decide`; calculates after sign normalization and returns `matches` or `does_not_match` | Same logical successor: `check_4_5_ytd_total_deductions` | **Correct.** Negative, parenthetical, and duplicate handling are applied before comparison. |
| `check_4_5_ytd_total_deductions` | [§4.5](#source-45-ytd-total-deductions-check) | `Information Processing`; sum YTD deductions | `decide`; includes sign normalization and supported sick adjustments | Same successor: `check_4_6_current_net_pay` | **Correct.** The adapted calculation incorporates the policy's supporting rules. |
| `check_4_6_current_net_pay` | [§4.6](#source-46-current-net-pay-check) | `Information Processing`; current gross pay minus current deductions | `decide`; normalized calculation with `matches` or `does_not_match` | Same successor: `check_4_7_ytd_net_pay` | **Correct.** Inputs, calculation, comparison, and evidence are retained. |
| `check_4_7_ytd_net_pay` | [§4.7](#source-47-ytd-net-pay-check) | `Information Processing`; YTD gross pay minus YTD deductions | `decide`; includes supported adjustments and normalized signs | Legacy next was the sign-normalization node; adapted next is `check_4_11_ei_annual_limit` because normalization was moved earlier | **Correct.** The reordered graph no longer calculates before normalizing its inputs. |
| `check_4_8_negative_parenthetical_deductions` | [§4.8](#source-48-negative--parenthetical-deductions) | `Information Processing`; normalize negative and parenthetical values after several calculations | `process`; normalizes signs and duplicate items before deduction and net-pay calculations | Moved before `check_4_4_current_total_deductions` | **Correct.** This fixes a dependency-order problem in the legacy graph. |
| `check_4_9_sick_adjustment_ytd` | [§4.9](#source-49-sick-adjustment-ytd-handling) | `Information Processing`; apply sick adjustment after YTD calculations | `process`; prepares adjusted YTD expectations and retains remaining discrepancies | Moved before `check_4_3_ytd_gross_pay` | **Correct with a source ambiguity retained.** Failure to apply an adjustment is Reject-level, while a remaining discrepancy is described as suspicious by the same policy section. |
| `check_4_10_multi_page_aggregation` | [§4.10](#source-410-multi-page-aggregation) | `Information Processing`; aggregate after most calculations | `process`; aggregates non-blank pages before field and calculation checks | Moved immediately after blank-page exclusion | **Correct.** This fixes the legacy ordering so downstream checks use combined paystub-level values. |
| `check_4_11_ei_annual_limit` | [§4.11](#source-411-ei-annual-limit-check) | `Information Processing`; conditional EI cap validation | `decide`; bounded `valid` or `invalid` outcomes with date, values, cap, rule, and evidence | Same logical successor: pension-limit validation | **Correct with a runtime dependency.** The policy does not provide an approved CRA cap reference, so requiring review when cap data is unavailable is appropriate. |
| `check_4_12_cpp_cpp2_qpp_annual_limit` | [§4.12](#source-412-cppcpp2qpp-annual-limit-check) and [§2.3](#source-23-remove-cpp2-validation) | `Information Processing`; validates CPP, CPP2, QPP, QPP2, and combined amounts despite the separate CPP2-removal rule | `decide`; gives the explicit CPP2 removal precedence and validates CPP, QPP, and QPP2 | Same logical successor: business-day validation | **Incomplete.** Excluding CPP2 is reasonable, but combined QPP/QPP2 handling for Quebec is omitted. The node ID and title also continue to claim CPP2 validation. Combined CPP/CPP2 values should require review when they cannot be evaluated without CPP2. |
| `check_5_1_deposit_date_business_day` | [§5.1](#source-51-deposit-date-business-day-check) | `Information Processing`; validate weekday and statutory holiday | `decide`; outcomes `valid_business_day` and `invalid_business_day` with review when holiday data is unavailable | Same successor: static-net-pay detection | **Correct with a runtime dependency.** No approved statutory-holiday reference is supplied by the source package. |
| `check_6_1_static_net_pay` | [§6.1](#source-61-static-net-pay-detection) | `Information Processing`; detect repeated `.00` net pay and label it suspicious | `decide`; outcomes `suspicious_static_round_amount` and `no_static_round_amount` | Same successor: final disposition | **Needs severity clarification.** Detection of the defined pattern should contribute Suspicious. Failure of the detector itself belongs to executor error handling, not a separate Reject semantic result. |
| `decide_final_disposition` | [Decision Logic](#source-decision-logic) | `Decision`; chooses Reject, Suspicious, or Clear, then routes to a separate terminal node | `decide`; terminal branches `reject`, `suspicious`, and `clear` | Terminal branches replace the three legacy terminal nodes | **Correct structurally.** The executor must expose every prior enabled-check result and normalized severity to this node. |
| `end_reject` | [Decision Logic](#source-decision-logic) | Terminal `Information Processing` node that restates Reject | Removed; terminal `reject` branch has `next: []` | Redundant node eliminated | **Correctly removed.** No executable policy operation is lost. |
| `end_suspicious` | [Decision Logic](#source-decision-logic) | Terminal `Information Processing` node that restates Suspicious | Removed; terminal `suspicious` branch has `next: []` | Redundant node eliminated | **Correctly removed.** No executable policy operation is lost. |
| `end_clear` | [Decision Logic](#source-decision-logic) | Terminal `Information Processing` node that restates Clear | Removed; terminal `clear` branch has `next: []` | Redundant node eliminated | **Correctly removed.** No executable policy operation is lost. |

## Authoritative Policy Source

The excerpts below reproduce the operative source language used in the comparison. Formatting-only separators and repeated description labels are omitted where they add no additional rule.

### Source: Policy Summary

> This policy defines the fraud-check requirements for paystub validation. It covers six areas of validation:
>
> 1. **Presentation & Localization** — Template comparison results must be displayed side-by-side, and rule labels must be shown in French for French-language paystubs.
> 2. **Document Routing & Exceptions** — Government-issued paystubs (Service Canada, National Defence, Government of Canada) receive suppressed or limited validation; blank pages are skipped; and CPP2 validation has been removed entirely.
> 3. **Field Extraction & Identification** — The tool must confirm presence of expected fields (employer name, regular pay, YTD values, payment date, CPP/QPP, EI), verify that numerical fields contain valid content, detect payment-date aliases, and recognize a broad set of valid pay types in both English and French.
> 4. **Pay Calculations & Validation** — The tool recalculates and cross-checks base pay, gross pay, total deductions, and net pay for both current and YTD figures. It also handles negative/parenthetical deductions, sick adjustments, multi-page aggregation, and annual EI and CPP/QPP/CPP2 cap validation.
> 5. **Date / Business-Day Checks** — Deposit dates must fall on valid business days, excluding weekends and statutory holidays.
> 6. **Anomaly Detection** — Static net pay amounts ending in `.00` across pay periods are flagged as suspicious.
>
> Final disposition follows a three-tier decision: **Reject** if any Reject-level check fails, **Suspicious** if any Suspicious-level check fails, and **Clear** otherwise.

Source: [`policy.md`, Summary](../policy.md#summary)

### Source: 1.1 Side-by-side template results

> **Information:** Template comparison results should be displayed side-by-side so that documents can be compared more easily without sweeping views.
>
> - Template comparison results should be presented in a side-by-side layout that places the submitted document and the matched template next to each other.
> - The side-by-side view should let a reviewer compare corresponding fields directly, without sweeping across or toggling between separate views.
>
> **If this fails:** Reject

Source: [`policy.md`, §1.1](../policy.md#11-side-by-side-template-results)

### Source: 1.2 French localization of rules

> **Information:** For French paystubs, the rule or line item being checked should be displayed in French so that rule failures are clearly and correctly localized.
>
> - For French paystubs, the rule or line item being checked should be displayed in French rather than English.
> - The localized rule and line-item labels should match the terminology used on the document so that rule failures are clearly and correctly understood by French-language reviewers.
>
> **If this fails:** Reject

Source: [`policy.md`, §1.2](../policy.md#12-french-localization-of-rules)

### Source: 2.1 Government paystub rule suppression

> **Information:** Suppress validation rules for Service Canada, National Defence paystubs, and Government of Canada paystubs, with limited checks applied based on document type.
>
> - The tool should identify Service Canada, National Defence, and Government of Canada paystubs.
> - For these employers, the standard validation rules should be suppressed.
> - Only a limited set of checks should be applied, selected based on the document type.
>
> **If this fails:** Reject

Source: [`policy.md`, §2.1](../policy.md#21-government-paystub-rule-suppression)

### Source: 2.2 Skip blank pages

> **Information:** Do not run validation checks on blank pages to prevent incorrect flags and ensure only relevant paystub data is evaluated.
>
> - The tool should detect blank pages within a paystub submission.
> - Validation checks should not be run on blank pages, so that only relevant paystub data is evaluated and incorrect flags are avoided.
>
> **If this fails:** Reject

Source: [`policy.md`, §2.2](../policy.md#22-skip-blank-pages)

### Source: 2.3 Remove CPP2 validation

> **Information:** Remove the CPP2 validation rule entirely, as CPP2 can be blank when the contributor has not reached the applicable threshold.
>
> - The CPP2 validation rule should be removed entirely, so CPP2 amounts are no longer validated or flagged.
> - CPP2 can legitimately be blank when the contributor has not reached the applicable earnings threshold.
>
> **If this fails:** Reject

Source: [`policy.md`, §2.3](../policy.md#23-remove-cpp2-validation)

### Source: 3.1 Expected field presence check

> **Information:** The expected fields must be present in the document.
>
> - The tool should check whether each expected paystub field is present; if a field is present, capture its content/value, and if it is absent, record an empty value.
> - Fields may appear in English or French.
> - The expected fields are:
>   - Employer (Company) Name — can be found in the logo.
>   - Current Regular Pay/Salary Amount — the "current" amount for standard, regular pay or salary; may appear as "Regular Time", not the "rate" amount.
>   - YTD Regular Pay/Salary Amount — the "YTD" amount for standard, regular pay or salary; may appear as "Regular Time".
>   - Payment Date — may appear as "Advice Date".
>   - YTD CPP/QPP — may appear as Government Pension.
>   - Current CPP/QPP — may appear as Government Pension.
>   - YTD EI.
>   - Current EI.
>
> **If this fails:** Reject

Source: [`policy.md`, §3.1](../policy.md#31-expected-field-presence-check)

### Source: 3.2 Numerical field content check

> **Information:** All numerical fields have numerical values, not text.
>
> - The tool should check that every cell contains the type of characters it is supposed to, using contextual reasoning rather than rigid rules.
> - Before marking a cell as invalid, consider whether the field could legitimately contain special characters for financial or business reasons.
> - Cells that are empty, or that contain only numbers, symbols, or punctuation, are valid.
> - If any cell is invalid, return the field name and its content; if all fields are valid, return an empty result.
>
> **If this fails:** Reject

Source: [`policy.md`, §3.2](../policy.md#32-numerical-field-content-check)

### Source: 3.3 Payment date alias detection

> **Information:** Support payment date alias detection to ensure the payment date is identified even when labeled differently on the document.
>
> - The tool should detect payment date aliases so the payment date is identified even when it is labeled with a different heading on the document (for example, wording other than "Payment Date").
> - Once identified through an alias, the payment date should be used by the downstream date-based checks.
>
> **If this fails:** Reject

Source: [`policy.md`, §3.3](../policy.md#33-payment-date-alias-detection)

### Source: 3.4 Identify valid pay types

> **Information:** Support identification of all pay types on paystubs, ensuring documents are not flagged as suspicious when "Regular Pay" is not present but other valid pay types are detected.
>
> - The tool should recognize multiple pay types, including Bank Stat, Commission, Shift Premium, Overtime, Hourly Wage, Salary, Maternity Top-Up, Bonus, and Gross Salary (including French: "Salaire Brut") etc.
> - If "Regular Pay" is not found, the system should search for alternative pay type line items.
>   - If any valid pay type is identified, the paystub should not be flagged as suspicious due to missing "Regular Pay".
> - The system should support both English and French pay type labels.
> - If no valid pay type is identified, existing validation behavior should apply.
>
> **If this fails:** Reject

Source: [`policy.md`, §3.4](../policy.md#34-identify-valid-pay-types)

### Source: 4.1 Current base pay check

> **Information:** The current base pay should equal rate × hours.
>
> - Calculate the current base pay as rate × hours.
> - If the hours or rate values are missing, empty, non-numerical, or zero, leave the formula blank.
> - If the rate already equals the current base pay, ignore hours and use the rate as the base pay.
>
> **If this fails:** Reject

Source: [`policy.md`, §4.1](../policy.md#41-current-base-pay-check)

### Source: 4.2 Current gross pay check

> **Information:** The current gross pay should equal the sum of all current earnings items.
>
> - Calculate the current gross pay as the sum of all Current items that represent earnings.
> - Use reasoning to determine which line items represent an increase in pay, carefully excluding items that are not earnings (such as advanced repayment, pension plan contributions, union dues, and taxable benefits (TBI)).
> - Exclude any item that uses non-numerical values from the calculation.
>
> **If this fails:** Reject

Source: [`policy.md`, §4.2](../policy.md#42-current-gross-pay-check)

### Source: 4.3 YTD gross pay check

> **Information:** The YTD gross pay should equal the sum of all YTD earnings items.
>
> - Calculate the YTD gross pay as the sum of all YTD items that represent earnings.
> - Use reasoning to determine which line items represent an increase in pay, carefully excluding items that are not earnings (such as advanced repayment, pension plan contributions, union dues, and taxable benefits (TBI)).
> - Exclude any item that uses non-numerical values from the calculation.
>
> **If this fails:** Reject

Source: [`policy.md`, §4.3](../policy.md#43-ytd-gross-pay-check)

### Source: 4.4 Current total deductions check

> **Information:** The current total deductions should equal the sum of all current deduction items.
>
> - Calculate the total deductions as the sum of all Current deduction items.
> - Exclude any item that uses non-numerical values from the calculation.
>
> **If this fails:** Reject

Source: [`policy.md`, §4.4](../policy.md#44-current-total-deductions-check)

### Source: 4.5 YTD total deductions check

> **Information:** The YTD total deductions should equal the sum of all YTD deduction items.
>
> - Calculate the total deductions as the sum of all YTD deduction items.
> - Exclude any item that uses non-numerical values from the calculation.
>
> **If this fails:** Reject

Source: [`policy.md`, §4.5](../policy.md#45-ytd-total-deductions-check)

### Source: 4.6 Current net pay check

> **Information:** The current net pay should equal current gross pay - current total deductions.
>
> - Calculate the current net pay by subtracting Current Total Deductions from Current Gross Pay.
> - Exclude any item that uses non-numerical values from the calculation.
>
> **If this fails:** Reject

Source: [`policy.md`, §4.6](../policy.md#46-current-net-pay-check)

### Source: 4.7 YTD net pay check

> **Information:** The YTD net pay should equal YTD gross pay - YTD total deductions.
>
> - Calculate the YTD net pay by subtracting YTD Total Deductions from YTD Gross Pay.
> - Exclude any item that uses non-numerical values from the calculation.
>
> **If this fails:** Reject

Source: [`policy.md`, §4.7](../policy.md#47-ytd-net-pay-check)

### Source: 4.8 Negative / parenthetical deductions

> **Information:** Handle negative and parenthetical deduction values correctly during calculations to ensure accurate totals for duplicate line items.
>
> - The tool should correctly interpret negative deduction values and deduction values shown in parentheses (which represent negatives).
> - These values should be applied correctly during calculations so that totals for duplicate line items are accurate.
>
> **If this fails:** Reject

Source: [`policy.md`, §4.8](../policy.md#48-negative--parenthetical-deductions)

### Source: 4.9 Sick adjustment YTD handling

> **Information:** Account for sick adjustments when validating YTD values, and only flag as suspicious if discrepancies remain after applying sick adjustment logic.
>
> - When validating YTD values, the tool should account for sick adjustments that legitimately change the expected YTD totals.
> - The paystub should only be flagged as suspicious if a discrepancy remains after the sick adjustment logic has been applied.
>
> **If this fails:** Reject

Source: [`policy.md`, §4.9](../policy.md#49-sick-adjustment-ytd-handling)

### Source: 4.10 Multi-page aggregation

> **Information:** Support multi-page paystub calculations by aggregating Gross Pay, YTD, and other fields across all pages, and executing validation rules at a combined paystub-level view.
>
> - The tool should aggregate Gross Pay, YTD, and other relevant fields across all pages of a multi-page paystub.
> - Validation rules should be executed against the combined, paystub-level totals rather than on individual pages in isolation.
>
> **If this fails:** Reject

Source: [`policy.md`, §4.10](../policy.md#410-multi-page-aggregation)

### Source: 4.11 EI annual limit check

> **Information:** YTD EI deductions should be within the annual limit if current EI deductions are 0.
>
> - Compare the EI values against the CRA EI annual limit data, and include the pay date in the result.
> - When Current EI is non-zero, skip the check and treat it as valid.
> - When both Current and YTD EI are 0 or blank, skip the check and treat it as invalid.
> - When Current EI is 0 or blank and YTD EI is not 0 or blank, treat it as valid if YTD EI ≤ the EI cap; otherwise treat it as invalid.
>
> **If this fails:** Reject

Source: [`policy.md`, §4.11](../policy.md#411-ei-annual-limit-check)

### Source: 4.12 CPP/CPP2/QPP annual limit check

> **Information:** YTD CPP/CPP2/QPP deductions should be within the annual limit if current CPP/CPP2/QPP deductions are 0.
>
> - Compare the CPP/QPP and CPP2/QPP2 values against the CRA CPP, QPP, CPP2, and QPP2 annual data, and include the pay date in the result.
> - If the document is not a Canadian paystub, skip the check and treat it as invalid, setting Current and YTD to blank.
> - Determine the employee's province from the address on the paystub: use QPP/QPP2 data for Quebec, otherwise use CPP/CPP2 data.
> - For pay dates before 2024-01-01, only check CPP/QPP (do not check CPP2/QPP2 or Government Pension):
>   - Valid when Current CPP/QPP is non-zero.
>   - Invalid when both Current and YTD CPP/QPP are 0 or blank.
>   - When Current is 0 or blank and YTD is not, valid if YTD CPP/QPP ≤ the CPP/QPP cap; otherwise invalid.
> - For pay dates on or after 2024-01-01, evaluate CPP/QPP and CPP2/QPP2, handling cases where they are listed separately, combined under "Government Pension", or combined under CPP/QPP:
>   - CPP/QPP is valid when Current is non-zero, invalid when both Current and YTD are 0 or blank, and otherwise valid only when YTD ≤ the CPP/QPP cap.
>   - CPP2/QPP2 is valid when Current is non-zero; when both Current and YTD are 0 or blank it is valid (marked "CPP2/QPP2 not required") if YTD Gross Pay ≤ the CPP/QPP pensionable cap, otherwise invalid; and when Current is 0 or blank with a YTD value it is valid only when YTD ≤ the CPP2/QPP2 cap.
>   - When the amounts are combined under Government Pension or under CPP/QPP, use a cap equal to the CPP/QPP cap plus the CPP2/QPP2 cap and validate the YTD value against that combined cap.
>
> **If this fails:** Reject

Source: [`policy.md`, §4.12](../policy.md#412-cppcpp2qpp-annual-limit-check)

### Source: 5.1 Deposit date business-day check

> **Information:** Validate paystub deposit dates to ensure they fall on business days, excluding statutory holidays.
>
> - The tool should validate the paystub deposit date to confirm it falls on a business day.
> - Weekends and statutory holidays should not be treated as valid business days.
>
> **If this fails:** Reject

Source: [`policy.md`, §5.1](../policy.md#51-deposit-date-business-day-check)

### Source: 6.1 Static net pay detection

> **Information:** Detect static net pay amounts with .00 decimal values and flag them as suspicious.
>
> - The tool should detect static net pay amounts that end in .00 decimal values across pay periods.
> - Such static, round net pay amounts should be flagged as suspicious.
>
> **If this fails:** Reject

Source: [`policy.md`, §6.1](../policy.md#61-static-net-pay-detection)

### Source: Decision Logic

> Decide the final result like this:
>
> 1. If **any enabled check that says "Reject" fails** → final result is **Reject**.
> 2. Otherwise, if **any enabled check that says "Suspicious" fails** → final result is **Suspicious**.
> 3. Otherwise → final result is **Clear**.

Source: [`policy.md`, Decision Logic](../policy.md#decision-logic)

## Findings

- The adapter accounts for all 28 legacy nodes. No node disappeared without a recorded removal reason.
- The 22 human-authored `static_prompt` values are preserved verbatim as overlay node guidance.
- Segment titles and source-node origins are preserved. Reordering inside segment 5 changes execution order without changing source provenance.
- Reclassifying extraction and comparison operations as `observe` and `decide` is generally more precise than the legacy graph's broad use of `Information Processing`.
- Moving multi-page aggregation, sick adjustments, and deduction-sign normalization earlier corrects dependency-order problems in the legacy graph.
- Government-paystub suppression is not executable in the current adapted topology. This is the only clear material execution defect.
- The policy contains an internal conflict between removing CPP2 validation in §2.3 and prescribing it in §4.12. The adapter reasonably gives the explicit removal directive precedence but incompletely handles the remaining QPP/QPP2 combined case.
- The policy contains severity ambiguities for sick-adjusted discrepancies and static round net pay: the narrative says Suspicious while the section's failure line says Reject.
- The final disposition node is correct only if the executor exposes all earlier enabled-check results and their policy severities.

## Required Corrections Before Execution Approval

1. Represent government-paystub suppression through deterministic routing or an explicit executor-supported check-enablement contract. Until the limited check sets are supplied, identified government documents should require review rather than continue through every standard check.
2. Revise the pension-limit node to exclude CPP2, retain CPP, QPP, and QPP2, implement combined QPP/QPP2 handling for Quebec, and require review for combined CPP/CPP2 values that cannot be evaluated without CPP2.
3. Rename the pension-limit node and title so they no longer claim that CPP2 is validated.
4. Define `formula_blank` as a neutral, non-failure outcome.
5. Route the undefined “existing validation behavior” in the pay-type rule to review.
6. Define the static-round-net-pay pattern as a Suspicious contribution while leaving detector execution failures to the node control policy.
