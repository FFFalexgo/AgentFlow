# Cross-policy alignment report - salary income ontology demo

All six ontologies use the namespace `income` and pass `validate_ontology.py` with 0 errors.
Policy keys: 4002 = 000-4002, 6115 = 100-6115, 6103 = 100-6103, 6120 = 100-6120,
6118 = 100-6118, 6330 = 100-6330. Line numbers refer to the files in
`policy/salary_income_related_policies/`.

## 1. Shared IDs

An ID is listed only when two or more ontologies declare it. Ontologies not listed for an ID
do not declare it (they have no local evidence for it).

| ID | Declared in |
|---|---|
| income:Application | 4002, 6115, 6103, 6120, 6330 |
| income:IncomeSource | 4002, 6115, 6103, 6118 |
| income:IncomeDocument | 4002, 6115, 6118 |
| income:Paystub | 4002, 6115, 6118 |
| income:T4 | 4002, 6115, 6118 |
| income:NoticeOfAssessment | 4002, 6115, 6118 |
| income:PersonalIncomeTaxReturn | 4002, 6115, 6118 |
| income:Borrower | 4002, 6115 |
| income:SalariedFullTimeIncome | 4002, 6115 |
| income:LetterOfEmployment | 4002, 6115 |
| income:YearEndPaystub | 4002, 6115 |
| income:DirectDepositAccountStatement | 4002, 6115 |
| income:CRAProofOfIncomeStatement | 4002, 6115 |
| income:Application.primary_document | 4002, 6115 |
| income:Application.secondary_documents | 4002, 6115 |
| income:Borrower.income_sources | 4002, 6115 |
| income:IncomeSource.components | 4002, 6115 |
| income:NoticeOfAssessment.accompanying_pitr | 4002, 6115 |
| income:IncomeComponent (+ values BaseSalary, HourlyWage, Overtime) | 4002, 6115 |

`income:Borrower` is not declared in 6103, 6120, 6118 or 6330: their extracted information
items never mention a borrower, so there is no evidence to cite.

## 2. Possible synonyms kept separate

| IDs | Why they stay separate |
|---|---|
| `income:IncomeComponent.Incentive` (4002 lines 176, 325) vs `.Bonus` / `.Commission` (6115 lines 37-38) | The sources use different words. 4002 does not say that "incentive" means bonus or commission. Needs a human decision. |
| `income:SalariedFullTimeIncome.weekly_hours` (4002) vs `income:IncomeSource.weekly_hours` (6115) | 6115 states the 30-hour rule on any income source (line 44), 4002 on full-time salaried income (line 41). Both are `decimal`, unit hours per week. |
| `income:SalariedFullTimeIncome.guaranteed_hours_confirmed` (4002) vs `income:IncomeSource.guaranteed_hours_confirmed` (6115) | Same reason as above. |
| `income:IncomeProviderLetter` / `income:LetterOfEmployment` (6118 line 64 vs 4002/6115) | A letter from the organization paying non-taxable income is not necessarily an employer letter. |
| `income:T5007StatementOfBenefits`, `income:CRANonTaxableStatusLetter` (6118) vs `income:CRAProofOfIncomeStatement` | Different CRA documents as named in the sources. |
| `income:NonTaxableIncome` (6118) vs `income:VariableIncome` (6115) | Both are income sources; no line says one is a kind of the other. |
| `income:EmploymentStatus` (6115 line 104) vs `income:OccupationType` (6103 lines 57-61) | Different fields in the sources. |
| `income:SuspectApplication` (6330) vs `income:Application` | Modelled as a subclass because 6330 line 29 and 35 describe a suspect application as an application; review. |

Modelling choice to review: there is no `income:SalariedIncome` parent concept. 6115 line 28
talks about "salaried income" in general, but 4002 declares only `SalariedFullTimeIncome`;
adding a parent in one file only would make the files disagree on the hierarchy.

## 3. Conflicts and inconsistencies (not resolved; for a human)

| # | Topic | Policy A | Policy B | Note |
|---|---|---|---|---|
| 1 | NOA as secondary document: single-source condition | 4002 lines 70-71 and 174: NOA acceptable "if income is from a single source" (income from one employer) | 6115 lines 77, 83, 85: NOA is listed without that condition; footnote 1 says multiple sources need NOA plus PITR | 4002 line 73 and 197 agree with 6115 footnote 1 that multiple sources need the PITR, but the table conditions differ. |
| 2 | Incentive / overtime inside salaried income | 4002 lines 176 and 325: base salary plus incentive (and overtime for Option 2) from one employer may be treated as one income source | 6115 lines 35-40: salaried income excludes bonuses, commission, shift premiums and overtime | Treated as one source for NOA matching vs excluded from salaried income. May be consistent (different purposes) but the text does not say so. |
| 3 | Employment status values | 4002 line 257: confirm status is full-time or part-time | 6115 line 104: full-time, part-time, temporary | `income:EmploymentStatus` (6115) has three values; 4002 gives two. |
| 4 | Direct deposit as secondary document | 4002 line 70: allowed for Option 1 (two months of history); line 71 note: for Option 2 only for applications entered before October 20, 2021; rule R_L0053_01 says it can no longer be used from that date | 6115 lines 77 and 83: allowed for a letter of employment primary only | Consistent in effect; the date-based exception exists only in 4002. |
| 5 | Document age wording | 4002 lines 83, 107, 241, 263: dated within 60 days of first approval; lines 126, 173 etc.: "most recent year" for tax documents | 6115 line 91: date must be "no earlier than 60 days from first approval" | Same intent, different phrasing; 4002 also uses 90 days for direct-deposit statements (line 142). Not modelled because the extracted information items do not carry the lines. |
| 6 | Income variance tolerance | 4002 (for example lines 185, 216, 233): when confirmed income is below the primary document by more than 5%, an LQE comment is required | 6120 lines 96-98: LQE may accept a shortfall up to 5% of the declared monthly amount (and a 2-point GDSR/TDSR change) | Two different 5% tests for different purposes; related, not contradictory, but a reader could confuse them. |
| 7 | Ratio caps | 6120 lines 104-106: TDSR-1 45% (personal/small business), 35%/42% (default insured), 45%/50% (conventional and HELOC) | No other policy in this set states ratio caps | No conflict found. |
| 8 | CRA POI as secondary for a paystub primary | 4002 line 71 and 6115 line 83 both include it | The extracted information `text` for 4002 `I_L0071_01` omits it, while `original_line` contains it | Extraction detail loss, not a policy conflict; the ontology follows `original_line`. |

## 4. Content that comes from rules, not information items

The extractor kept several statements only in `atomic-rules.json`. The ontology contract was
extended (plan section 4, validator, `build-db`) so an `evidence` entry may cite
`{"rule_id": ..., "lines": [...]}`. These elements now cite rules:

| Ontology | Modelled from rules | Rules cited |
|---|---|---|
| 6118 | Five gross-up eligible types (`AX_L0027_01`), tiers 25% up to $29,999.99 and 35% from $30,000 (`AX_L0039_01`, lines 39-40) | R_L0027_01, R_L0039_01, R_L0039_02 |
| 6120 | 5% shortfall, 2-point GDSR/TDSR variance, conditional sales contract cap, tenure-overstatement thresholds | R_L0096_01, R_L0097_01, R_L0098_01, R_L0049_01 |
| 6115 | Probation confirmation (six months or less), 60-day document age | R_L0061_01, R_L0091_01 |
| 6103 | Income sustainability, guarantor income (spouse or common-law partner, matrimonial home) | R_L0043_01, R_L0043_02, R_L0078_01, R_L0078_02 |
| 6330 | Document red flags for letters of employment, paystubs, PITR and NOA | R_L0071_01 to R_L0079_01 |

Review notes:

- 6330 red flags are inferred from "Ensure that..." instructions (for example "ensure letter of
  employment is not dated on a holiday or weekend" becomes "dated on a holiday or weekend is a
  red flag"). Check the wording with the policy owner.
- 6115 `AX_L0061_01` (probation) is close to an instruction; it is recorded as an applicability
  constraint.
- Still not modelled: 6103 document review criteria (lines 28-39) and the 6118 CFS History
  Summary detail list.
