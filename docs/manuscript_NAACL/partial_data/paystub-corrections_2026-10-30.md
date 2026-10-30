**Paystub data audit and manuscript corrections**

Audited the updated [workbook](agentflow-v2.xlsx), Full Data rows 40--47, against the previously committed workbook and the manuscript. The workbook was reread after the author corrected J41 to 68.6%. The source workbook was not edited by this audit.

**What was wrong**

The manuscript and inference-cost report still used the previous GPT-5.6 Luna/STAGE Paystub measurements. The updated workbook changes the three success rates from 45.10%, 39.22%, and 47.06% to 78.43%, 78.43%, and 82.35%, respectively. It also replaces that configuration's input and output token means. The previous results should therefore no longer appear in the paper.

The first version of the updated workbook retained 35.29% in J41. That would mean only 18 cases passed all three runs, which is inconsistent with 40, 40, and 42 successes over the same 51 cases: the intersection must contain at least 40 + 40 + 42 - 2 * 51 = 20 cases. The author subsequently changed J41 to 68.6%, consistent with 35/51 cases. This passes the aggregate consistency check. It is not an independent recomputation of the intersection from case-level outcomes.

Three manuscript entries were rounded from already rounded percentages. The corrected entries below use the unique integer success counts consistent with the workbook's reported rates and 51-case denominator, then round once for display. Differences are also calculated before display rounding.

**Corrections applied to the paper**

| Entry | Previous | Corrected | Basis |
|---|---:|---:|---|
| Luna/STAGE mean Pass1 | 43.8% | 79.7% | (40 + 40 + 42) / 153 |
| Luna Pass1 gain | 15.0 pp | 51.0 pp | (122 - 44) / 153 |
| Luna/STAGE Pass3 | 35.3% | 68.6% | Updated J41, consistent with 35/51 |
| Luna Pass3 gain | 13.7 pp | 47.1 pp | (35 - 11) / 51 |
| Luna/STAGE estimated USD/case | 0.0602 | 0.0415 | Recomputed from K41:M41 and O41:Q41 |
| Haiku/STAGE mean Pass1 | 90.9% | 90.8% | (47 + 45 + 47) / 153 |
| Haiku baseline Pass3 | 17.7% | 17.6% | 9/51 |
| Nova/STAGE Pass3 | 62.8% | 62.7% | 32/51 |
| Paystub Pass3 gain range in prose | 13.7--64.7 pp | 35.3--64.7 pp | Nova 35.3, Luna 47.1, Haiku 64.7 |

The Luna Pass3 gain was updated in both the success table and the inference-cost table. The overall abstract range of 7.5--66.0 pp and the direction of improvement across all 18 manuscript comparisons remain unchanged.

**Token usage and cost**

| Luna/STAGE quantity | Previous | Updated |
|---|---:|---:|
| Run 1 input K tokens/case | 395.63 | 269.78 |
| Run 2 input K tokens/case | 417.77 | 258.73 |
| Run 3 input K tokens/case | 440.47 | 270.60 |
| Run 1 output K tokens/case | 11.09 | 10.21 |
| Run 2 output K tokens/case | 11.51 | 9.74 |
| Run 3 output K tokens/case | 12.28 | 10.10 |
| Mean estimated USD/case | 0.060204 | 0.041497 |
| Three-run estimated USD total | 9.211192 | 6.349042 |

Historical pricing and the existing model/method-specific cache-share assumptions were preserved. These remain estimated agent inference costs, not measured provider invoices. The regenerated [cost report](inference-costs_2026-10-29.md) also reflects the workbook's small precision changes for Sonnet baseline tokens: 0.117233 to 0.117240 USD/case. Sonnet is not included in the manuscript's comparison table. No other configuration's cost summary changed.

**Reproduction and checks**

The [cost script](../experiment_analysis/cost_analysis/summarize_costs.py) now reads the relocated partial_data folder, the gemma4 runs folder, and the relocated dependency_coverage timing CSV. Its generated source links and reproduction command were updated. The script successfully regenerated all 162 runs and 54 configurations without provider calls.

All eight Paystub rows have unique model/method keys, valid run success counts, consistent mean success and token summaries, and feasible all-three-pass counts. No cached Excel error cells were found in either worksheet. Compared with the previously committed workbook, all 29 changed populated cells are in Paystub rows 40--47; the ablation worksheet is unchanged. Local links in the regenerated cost report resolve.

The supplied Paystub evidence is aggregate workbook data. No case-level Paystub trajectories were present in partial_data, so this audit verifies aggregation, arithmetic, consistency, manuscript transcription, and the established cost calculation, rather than independently re-scoring individual cases.
