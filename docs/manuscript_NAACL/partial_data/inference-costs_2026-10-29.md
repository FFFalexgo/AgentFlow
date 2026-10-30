**Inference costs and available run statistics**

Updated 2026-10-30 from the corrected Paystub workbook, Smart Dispute cache report, and relocated compact Gemma and ablation records. This covers 162 runs in 54 configurations. Sonnet 5 workbook results and LLM-routing ablations are retained here even where they were absent from the old manuscript token table. Costs are USD and include agent inference only.

**Pricing and calculation basis**

AWS estimates use the Global cross-Region Standard rates documented on 2026-10-20 in [the Smart Dispute report](smart-dispute-results_2026-10-26.md). These historical rates are preserved rather than replaced with today's lowest advertised provider price. Rates below are USD per million tokens.

| Model | Ordinary input | Output | Cache read | Cache write |
|---|---:|---:|---:|---:|
| GPT-5.6 Luna | 0.2 | 1.2 | 0.02 | 0.25 |
| Claude Haiku 4.5 | 1 | 5 | 0.1 | 1.25 |
| Amazon Nova 2 Lite | 0.3 | 2.5 | 0.075 | 0 |
| Claude Sonnet 5 | 2 | 10 | 0.2 | 2.5 |

Sources: [AWS Bedrock pricing](https://aws.amazon.com/bedrock/pricing/), [AWS prompt caching](https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.html), [OpenRouter Gemma 4 pricing](https://openrouter.ai/google/gemma-4-26b-a4b-it), [OpenRouter usage accounting](https://openrouter.ai/docs/cookbook/administration/usage-accounting), and [OpenAI Luna pricing](https://openai.com/index/advancing-the-price-performance-frontier-with-gpt-5-6/).

Recorded OpenRouter agent charges are used directly for Gemma and Haiku ablations. Gemma baseline runs used Google Vertex Global and STAGE runs used Cloudflare. Their recorded charges preserve the actual routing prices. Luna ablations ran through Codex and have no monetary charge field, so their cost is an API-equivalent estimate using $0.20 input, $1.20 output, and $0.02 cached input per million tokens. No separate cache-write fee is imputed to these Codex records.

For other runs, ordinary input, output, cache read, and cache write are priced separately. Cache tokens are subsets of input and are not counted twice. Smart Dispute supplies recorded cache buckets. For missing cache data, its pooled cache-read and cache-write shares are transferred to the same model and method. Nova cache-write tokens use the documented zero rate. Mean cost per case is the equally weighted mean of the three run-specific per-case costs.

Workbook totals are reconstructed from rounded per-case input/output means multiplied by the selected case count. The known exception is Smart Dispute Nova baseline run 3, where only 49 final case records exist. Smart Dispute costs describe selected final attempts and exclude superseded attempts. Compact Gemma totals include retained scheduled retries, while compact ablation totals exclude archived or replaced outcomes. Missing request usage remains unmeasured and is not extrapolated. These are costs of the available records, not a complete account invoice. Simulator, judge, preflight, taxes, and infrastructure charges are excluded.

**Smart Dispute cache shares used for estimation**

Shares pool recorded tokens across the three runs, weighted by available case counts. They are assumptions for other workflows, not observed cache-hit rates for those workflows.

| Model | Method | Cache read / input | Cache write / input |
|---|---|---:|---:|
| GPT-5.6 Luna | Baseline | 98.3005% | 1.6880% |
| GPT-5.6 Luna | STAGE | 59.7817% | 36.5380% |
| Claude Haiku 4.5 | Baseline | 97.8301% | 0.0000% |
| Claude Haiku 4.5 | STAGE | 56.4097% | 40.9787% |
| Amazon Nova 2 Lite | Baseline | 87.9014% | 3.1173% |
| Amazon Nova 2 Lite | STAGE | 36.8138% | 55.9716% |
| Claude Sonnet 5 | Baseline | 97.7227% | 0.0000% |
| Claude Sonnet 5 | STAGE | 67.5403% | 30.8788% |

**Three-run summary**

| Benchmark | Model | Method | Mean USD/case | SD across runs | Total recorded/estimated USD |
|---|---|---|---:|---:|---:|
| Referral Abuse | GPT-5.6 Luna | Baseline | 0.001666 | 0.000013 | 0.999608 |
| Referral Abuse | GPT-5.6 Luna | STAGE | 0.020085 | 0.000719 | 12.050749 |
| Referral Abuse | Claude Haiku 4.5 | Baseline | 0.009211 | 0.000082 | 5.526657 |
| Referral Abuse | Claude Haiku 4.5 | STAGE | 0.128654 | 0.001372 | 77.192438 |
| Referral Abuse | Amazon Nova 2 Lite | Baseline | 0.019047 | 0.000124 | 11.428272 |
| Referral Abuse | Amazon Nova 2 Lite | STAGE | 0.053115 | 0.000795 | 31.868845 |
| Referral Abuse | Gemma 4 26B A4B | Baseline | 0.007413 | 0.000113 | 4.448023 |
| Referral Abuse | Gemma 4 26B A4B | STAGE | 0.009933 | 0.000059 | 5.959833 |
| Referral Abuse | Claude Sonnet 5 | Baseline | 0.021157 | 0.000425 | 12.694456 |
| Referral Abuse | Claude Sonnet 5 | STAGE | 0.103554 | 0.002579 | 62.132565 |
| Retail | GPT-5.6 Luna | Baseline | 0.004583 | 0.000170 | 0.549968 |
| Retail | GPT-5.6 Luna | STAGE | 0.020159 | 0.000635 | 2.419134 |
| Retail | Claude Haiku 4.5 | Baseline | 0.025108 | 0.000386 | 3.012935 |
| Retail | Claude Haiku 4.5 | STAGE | 0.131976 | 0.002676 | 15.837102 |
| Retail | Amazon Nova 2 Lite | Baseline | 0.023234 | 0.001257 | 2.788035 |
| Retail | Amazon Nova 2 Lite | STAGE | 0.023809 | 0.000548 | 2.857030 |
| Retail | Gemma 4 26B A4B | Baseline | 0.017302 | 0.001547 | 2.076191 |
| Retail | Gemma 4 26B A4B | STAGE | 0.013350 | 0.000429 | 1.602013 |
| Retail | Claude Sonnet 5 | Baseline | 0.051178 | 0.007516 | 6.141319 |
| Retail | Claude Sonnet 5 | STAGE | 0.273355 | 0.007158 | 32.802572 |
| Telecom | GPT-5.6 Luna | Baseline | 0.008935 | 0.001206 | 1.072202 |
| Telecom | GPT-5.6 Luna | STAGE | 0.021326 | 0.000287 | 2.559092 |
| Telecom | GPT-5.6 Luna | Full-policy | 0.122959 | 0.000821 | 14.755106 |
| Telecom | GPT-5.6 Luna | LLM-routing | 0.052817 | 0.002118 | 6.338095 |
| Telecom | Claude Haiku 4.5 | Baseline | 0.044921 | 0.000625 | 5.390486 |
| Telecom | Claude Haiku 4.5 | STAGE | 0.318490 | 0.014086 | 38.218795 |
| Telecom | Claude Haiku 4.5 | Full-policy | 0.427672 | 0.011776 | 51.320667 |
| Telecom | Claude Haiku 4.5 | LLM-routing | 0.192961 | 0.031567 | 23.155287 |
| Telecom | Amazon Nova 2 Lite | Baseline | 0.032734 | 0.004232 | 3.928140 |
| Telecom | Amazon Nova 2 Lite | STAGE | 0.065999 | 0.004117 | 7.919922 |
| Telecom | Gemma 4 26B A4B | Baseline | 0.022761 | 0.001168 | 2.731348 |
| Telecom | Gemma 4 26B A4B | STAGE | 0.022909 | 0.001587 | 2.749110 |
| Telecom | Claude Sonnet 5 | Baseline | 0.086756 | 0.001558 | 10.410698 |
| Telecom | Claude Sonnet 5 | STAGE | 0.604621 | 0.018834 | 72.554486 |
| Smart Dispute | GPT-5.6 Luna | Baseline | 0.006700 | 0.000449 | 1.004935 |
| Smart Dispute | GPT-5.6 Luna | STAGE | 0.027192 | 0.000213 | 4.078775 |
| Smart Dispute | GPT-5.6 Luna | Full-policy | 0.120824 | 0.009427 | 18.123572 |
| Smart Dispute | GPT-5.6 Luna | LLM-routing | 0.083257 | 0.002702 | 12.488620 |
| Smart Dispute | Claude Haiku 4.5 | Baseline | 0.036219 | 0.001089 | 5.432800 |
| Smart Dispute | Claude Haiku 4.5 | STAGE | 0.209000 | 0.001911 | 31.349950 |
| Smart Dispute | Claude Haiku 4.5 | Full-policy | 0.632909 | 0.025135 | 94.936374 |
| Smart Dispute | Claude Haiku 4.5 | LLM-routing | 0.398425 | 0.024266 | 59.763711 |
| Smart Dispute | Amazon Nova 2 Lite | Baseline | 0.070314 | 0.005420 | 10.478288 |
| Smart Dispute | Amazon Nova 2 Lite | STAGE | 0.056366 | 0.001182 | 8.454875 |
| Smart Dispute | Claude Sonnet 5 | Baseline | 0.097371 | 0.010799 | 14.605700 |
| Smart Dispute | Claude Sonnet 5 | STAGE | 0.418593 | 0.004911 | 62.789000 |
| Paystub Fraud Detection | GPT-5.6 Luna | Baseline | 0.009413 | 0.000580 | 1.440261 |
| Paystub Fraud Detection | GPT-5.6 Luna | STAGE | 0.041497 | 0.001020 | 6.349042 |
| Paystub Fraud Detection | Claude Haiku 4.5 | Baseline | 0.049306 | 0.003692 | 7.543803 |
| Paystub Fraud Detection | Claude Haiku 4.5 | STAGE | 0.378075 | 0.003650 | 57.845403 |
| Paystub Fraud Detection | Amazon Nova 2 Lite | Baseline | 0.017158 | 0.002712 | 2.625240 |
| Paystub Fraud Detection | Amazon Nova 2 Lite | STAGE | 0.125143 | 0.000829 | 19.146864 |
| Paystub Fraud Detection | Claude Sonnet 5 | Baseline | 0.117240 | 0.000341 | 17.937753 |
| Paystub Fraud Detection | Claude Sonnet 5 | STAGE | 0.550859 | 0.002217 | 84.281353 |

**Per-run usage and cost**

All token columns below are run totals in thousands, not per-case means. N is the number of cases represented by the token totals. A dash means the field is unavailable or not separately reported. Recorded charge means a provider cost field. Recorded cache and imputed cache are usage-based AWS estimates. API-equivalent is an estimate for Codex usage, not a subscription charge.

**Referral Abuse**

| Model | Method | Run | N | Input K | Output K | Cache read K | Cache write K | USD total | USD/case | Basis |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| GPT-5.6 Luna | Baseline | 1 | 200 | 7086.000 | 138.000 | 6965.571 | 119.614 | 0.334978 | 0.001675 | Imputed cache |
| GPT-5.6 Luna | Baseline | 2 | 200 | 7164.000 | 136.000 | 7042.245 | 120.931 | 0.334442 | 0.001672 | Imputed cache |
| GPT-5.6 Luna | Baseline | 3 | 200 | 6986.000 | 136.000 | 6867.270 | 117.926 | 0.330188 | 0.001651 | Imputed cache |
| GPT-5.6 Luna | STAGE | 1 | 200 | 30586.000 | 552.000 | 18284.843 | 11175.518 | 4.047104 | 0.020236 | Imputed cache |
| GPT-5.6 Luna | STAGE | 2 | 200 | 31302.000 | 566.000 | 18712.880 | 11437.130 | 4.143138 | 0.020716 | Imputed cache |
| GPT-5.6 Luna | STAGE | 3 | 200 | 29442.000 | 502.000 | 17600.940 | 10757.523 | 3.860507 | 0.019303 | Imputed cache |
| Claude Haiku 4.5 | Baseline | 1 | 200 | 1992.000 | 324.000 | 1948.775 | 0.000 | 1.858102 | 0.009291 | Imputed cache |
| Claude Haiku 4.5 | Baseline | 2 | 200 | 1970.000 | 318.000 | 1927.253 | 0.000 | 1.825473 | 0.009127 | Imputed cache |
| Claude Haiku 4.5 | Baseline | 3 | 200 | 1950.000 | 322.000 | 1907.687 | 0.000 | 1.843082 | 0.009215 | Imputed cache |
| Claude Haiku 4.5 | STAGE | 1 | 200 | 16480.000 | 3168.000 | 9296.316 | 6753.293 | 25.641639 | 0.128208 | Imputed cache |
| Claude Haiku 4.5 | STAGE | 2 | 200 | 16464.000 | 3144.000 | 9287.290 | 6746.737 | 25.512123 | 0.127561 | Imputed cache |
| Claude Haiku 4.5 | STAGE | 3 | 200 | 16206.000 | 3280.000 | 9141.753 | 6641.012 | 26.038675 | 0.130193 | Imputed cache |
| Amazon Nova 2 Lite | Baseline | 1 | 200 | 12652.000 | 1064.000 | 11121.290 | 394.396 | 3.834991 | 0.019175 | Imputed cache |
| Amazon Nova 2 Lite | Baseline | 2 | 200 | 12496.000 | 1050.000 | 10984.163 | 389.533 | 3.785503 | 0.018928 | Imputed cache |
| Amazon Nova 2 Lite | Baseline | 3 | 200 | 12682.000 | 1052.000 | 11147.660 | 395.331 | 3.807777 | 0.019039 | Imputed cache |
| Amazon Nova 2 Lite | STAGE | 1 | 200 | 29936.000 | 3596.000 | 11020.576 | 16755.647 | 10.464477 | 0.052322 | Imputed cache |
| Amazon Nova 2 Lite | STAGE | 2 | 200 | 30506.000 | 3712.000 | 11230.414 | 17074.684 | 10.782551 | 0.053913 | Imputed cache |
| Amazon Nova 2 Lite | STAGE | 3 | 200 | 29882.000 | 3660.000 | 11000.696 | 16725.422 | 10.621817 | 0.053109 | Imputed cache |
| Gemma 4 26B A4B | Baseline | 1 | 200 | 6036.156 | 997.887 | 3777.561 | — | 1.500077 | 0.007500 | Recorded charge |
| Gemma 4 26B A4B | Baseline | 2 | 200 | 5766.578 | 986.977 | 3044.819 | — | 1.457173 | 0.007286 | Recorded charge |
| Gemma 4 26B A4B | Baseline | 3 | 200 | 5894.015 | 1011.119 | 3660.633 | — | 1.490774 | 0.007454 | Recorded charge |
| Gemma 4 26B A4B | STAGE | 1 | 200 | 16705.913 | 2347.897 | 7856.192 | — | 1.982151 | 0.009911 | Recorded charge |
| Gemma 4 26B A4B | STAGE | 2 | 200 | 16484.552 | 2336.838 | 7438.080 | — | 1.977602 | 0.009888 | Recorded charge |
| Gemma 4 26B A4B | STAGE | 3 | 200 | 16585.872 | 2321.158 | 7097.088 | — | 2.000080 | 0.010000 | Recorded charge |
| Claude Sonnet 5 | Baseline | 1 | 200 | 2800.000 | 350.000 | 2736.234 | 0.000 | 4.174778 | 0.020874 | Imputed cache |
| Claude Sonnet 5 | Baseline | 2 | 200 | 2782.000 | 352.000 | 2718.644 | 0.000 | 4.190440 | 0.020952 | Imputed cache |
| Claude Sonnet 5 | Baseline | 3 | 200 | 2860.000 | 364.000 | 2794.868 | 0.000 | 4.329238 | 0.021646 | Imputed cache |
| Claude Sonnet 5 | STAGE | 1 | 200 | 14836.000 | 738.000 | 10020.276 | 4581.185 | 21.306096 | 0.106530 | Imputed cache |
| Claude Sonnet 5 | STAGE | 2 | 200 | 13718.000 | 752.000 | 9265.176 | 4235.960 | 20.396664 | 0.101983 | Imputed cache |
| Claude Sonnet 5 | STAGE | 3 | 200 | 13732.000 | 754.000 | 9274.631 | 4240.283 | 20.429805 | 0.102149 | Imputed cache |

**Retail**

| Model | Method | Run | N | Input K | Output K | Cache read K | Cache write K | USD total | USD/case | Basis |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| GPT-5.6 Luna | Baseline | 1 | 40 | 3418.000 | 91.200 | 3359.910 | 57.697 | 0.191141 | 0.004779 | Imputed cache |
| GPT-5.6 Luna | Baseline | 2 | 40 | 3306.000 | 84.000 | 3249.813 | 55.806 | 0.179824 | 0.004496 | Imputed cache |
| GPT-5.6 Luna | Baseline | 3 | 40 | 3552.800 | 78.400 | 3492.419 | 59.972 | 0.179003 | 0.004475 | Imputed cache |
| GPT-5.6 Luna | STAGE | 1 | 40 | 6179.200 | 92.800 | 3694.033 | 2257.757 | 0.795162 | 0.019879 | Imputed cache |
| GPT-5.6 Luna | STAGE | 2 | 40 | 6132.000 | 91.600 | 3665.816 | 2240.511 | 0.788499 | 0.019712 | Imputed cache |
| GPT-5.6 Luna | STAGE | 3 | 40 | 6534.800 | 93.600 | 3906.617 | 2387.686 | 0.835473 | 0.020887 | Imputed cache |
| Claude Haiku 4.5 | Baseline | 1 | 40 | 5141.600 | 74.800 | 5030.032 | 0.000 | 0.988571 | 0.024714 | Imputed cache |
| Claude Haiku 4.5 | Baseline | 2 | 40 | 5262.000 | 75.200 | 5147.819 | 0.000 | 1.004963 | 0.025124 | Imputed cache |
| Claude Haiku 4.5 | Baseline | 3 | 40 | 5282.400 | 77.600 | 5167.777 | 0.000 | 1.019401 | 0.025485 | Imputed cache |
| Claude Haiku 4.5 | STAGE | 1 | 40 | 7761.200 | 118.000 | 4378.068 | 3180.441 | 5.206049 | 0.130151 | Imputed cache |
| Claude Haiku 4.5 | STAGE | 2 | 40 | 8046.800 | 123.200 | 4539.174 | 3297.476 | 5.401912 | 0.135048 | Imputed cache |
| Claude Haiku 4.5 | STAGE | 3 | 40 | 7766.400 | 122.000 | 4381.002 | 3182.571 | 5.229142 | 0.130729 | Imputed cache |
| Amazon Nova 2 Lite | Baseline | 1 | 40 | 6172.000 | 156.000 | 5425.277 | 192.397 | 0.963194 | 0.024080 | Imputed cache |
| Amazon Nova 2 Lite | Baseline | 2 | 40 | 5616.000 | 140.000 | 4936.545 | 175.065 | 0.871558 | 0.021789 | Imputed cache |
| Amazon Nova 2 Lite | Baseline | 3 | 40 | 6496.000 | 140.000 | 5710.077 | 202.497 | 0.953283 | 0.023832 | Imputed cache |
| Amazon Nova 2 Lite | STAGE | 1 | 40 | 6826.400 | 239.200 | 2513.056 | 3820.843 | 0.934230 | 0.023356 | Imputed cache |
| Amazon Nova 2 Lite | STAGE | 2 | 40 | 7180.800 | 249.200 | 2643.524 | 4019.206 | 0.976685 | 0.024417 | Imputed cache |
| Amazon Nova 2 Lite | STAGE | 3 | 40 | 6925.600 | 242.000 | 2549.576 | 3876.366 | 0.946116 | 0.023653 | Imputed cache |
| Gemma 4 26B A4B | Baseline | 1 | 40 | 4030.560 | 188.124 | 2749.422 | — | 0.717458 | 0.017936 | Recorded charge |
| Gemma 4 26B A4B | Baseline | 2 | 40 | 3521.293 | 155.580 | 2256.002 | — | 0.621542 | 0.015539 | Recorded charge |
| Gemma 4 26B A4B | Baseline | 3 | 40 | 4169.603 | 186.250 | 2026.015 | — | 0.737190 | 0.018430 | Recorded charge |
| Gemma 4 26B A4B | STAGE | 1 | 40 | 6236.277 | 167.453 | 2476.096 | — | 0.550059 | 0.013751 | Recorded charge |
| Gemma 4 26B A4B | STAGE | 2 | 40 | 5974.533 | 154.898 | 2560.384 | — | 0.515904 | 0.012898 | Recorded charge |
| Gemma 4 26B A4B | STAGE | 3 | 40 | 6241.226 | 179.164 | 2836.416 | — | 0.536051 | 0.013401 | Recorded charge |
| Claude Sonnet 5 | Baseline | 1 | 40 | 6437.200 | 66.000 | 6290.603 | 0.000 | 2.211315 | 0.055283 | Imputed cache |
| Claude Sonnet 5 | Baseline | 2 | 40 | 4714.400 | 56.400 | 4607.037 | 0.000 | 1.700134 | 0.042503 | Imputed cache |
| Claude Sonnet 5 | Baseline | 3 | 40 | 6464.400 | 67.200 | 6317.183 | 0.000 | 2.229870 | 0.055747 | Imputed cache |
| Claude Sonnet 5 | STAGE | 1 | 40 | 9801.600 | 140.800 | 6620.028 | 3026.621 | 10.608460 | 0.265211 | Imputed cache |
| Claude Sonnet 5 | STAGE | 2 | 40 | 10336.000 | 144.400 | 6980.963 | 3191.637 | 11.146085 | 0.278652 | Imputed cache |
| Claude Sonnet 5 | STAGE | 3 | 40 | 10180.400 | 149.200 | 6875.871 | 3143.590 | 11.048028 | 0.276201 | Imputed cache |

**Telecom**

| Model | Method | Run | N | Input K | Output K | Cache read K | Cache write K | USD total | USD/case | Basis |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| GPT-5.6 Luna | Baseline | 1 | 40 | 10540.800 | 101.200 | 10361.655 | 177.932 | 0.373399 | 0.009335 | Imputed cache |
| GPT-5.6 Luna | Baseline | 2 | 40 | 11048.800 | 109.600 | 10861.021 | 186.508 | 0.395622 | 0.009891 | Imputed cache |
| GPT-5.6 Luna | Baseline | 3 | 40 | 8788.000 | 77.600 | 8638.644 | 148.344 | 0.303181 | 0.007580 | Imputed cache |
| GPT-5.6 Luna | STAGE | 1 | 40 | 6365.600 | 134.800 | 3805.466 | 2325.864 | 0.866189 | 0.021655 | Imputed cache |
| GPT-5.6 Luna | STAGE | 2 | 40 | 6216.800 | 133.200 | 3716.511 | 2271.495 | 0.847803 | 0.021195 | Imputed cache |
| GPT-5.6 Luna | STAGE | 3 | 40 | 6218.400 | 130.800 | 3717.468 | 2272.080 | 0.845100 | 0.021127 | Imputed cache |
| GPT-5.6 Luna | Full-policy | 1 | 40 | 29792.980 | 157.179 | 6616.704 | — | 4.956204 | 0.123905 | API-equivalent |
| GPT-5.6 Luna | Full-policy | 2 | 40 | 29273.809 | 151.795 | 6329.856 | — | 4.897542 | 0.122439 | API-equivalent |
| GPT-5.6 Luna | Full-policy | 3 | 40 | 29500.871 | 150.733 | 6553.856 | — | 4.901360 | 0.122534 | API-equivalent |
| GPT-5.6 Luna | LLM-routing | 1 | 40 | 15932.753 | 120.201 | 6819.072 | — | 2.103359 | 0.052584 | API-equivalent |
| GPT-5.6 Luna | LLM-routing | 2 | 40 | 15313.385 | 113.207 | 6475.008 | — | 2.033024 | 0.050826 | API-equivalent |
| GPT-5.6 Luna | LLM-routing | 3 | 40 | 16471.987 | 121.122 | 6877.952 | — | 2.201712 | 0.055043 | API-equivalent |
| Claude Haiku 4.5 | Baseline | 1 | 40 | 10452.400 | 115.200 | 10225.592 | 0.000 | 1.825367 | 0.045634 | Imputed cache |
| Claude Haiku 4.5 | Baseline | 2 | 40 | 10042.800 | 117.200 | 9824.880 | 0.000 | 1.786408 | 0.044660 | Imputed cache |
| Claude Haiku 4.5 | Baseline | 3 | 40 | 10078.800 | 114.800 | 9860.099 | 0.000 | 1.778711 | 0.044468 | Imputed cache |
| Claude Haiku 4.5 | STAGE | 1 | 40 | 17752.000 | 334.800 | 10013.847 | 7274.543 | 12.232174 | 0.305804 | Imputed cache |
| Claude Haiku 4.5 | STAGE | 2 | 40 | 18388.400 | 340.800 | 10372.838 | 7535.331 | 12.640679 | 0.316017 | Imputed cache |
| Claude Haiku 4.5 | STAGE | 3 | 40 | 19429.600 | 358.000 | 10960.176 | 7962.002 | 13.345942 | 0.333649 | Imputed cache |
| Claude Haiku 4.5 | Full-policy | 1 | 40 | 16324.478 | 151.071 | 0.000 | — | 17.079833 | 0.426996 | Recorded charge |
| Claude Haiku 4.5 | Full-policy | 2 | 40 | 16524.444 | 213.288 | 0.000 | — | 17.590884 | 0.439772 | Recorded charge |
| Claude Haiku 4.5 | Full-policy | 3 | 40 | 15903.360 | 149.318 | 0.000 | — | 16.649950 | 0.416249 | Recorded charge |
| Claude Haiku 4.5 | LLM-routing | 1 | 40 | 5839.515 | 91.609 | 0.000 | — | 6.297560 | 0.157439 | Recorded charge |
| Claude Haiku 4.5 | LLM-routing | 2 | 40 | 8129.651 | 116.477 | 0.000 | — | 8.712036 | 0.217801 | Recorded charge |
| Claude Haiku 4.5 | LLM-routing | 3 | 40 | 7617.521 | 105.634 | 0.000 | — | 8.145691 | 0.203642 | Recorded charge |
| Amazon Nova 2 Lite | Baseline | 1 | 40 | 7948.000 | 296.000 | 6986.406 | 247.760 | 1.478131 | 0.036953 | Imputed cache |
| Amazon Nova 2 Lite | Baseline | 2 | 40 | 6456.000 | 216.000 | 5674.917 | 201.250 | 1.139569 | 0.028489 | Imputed cache |
| Amazon Nova 2 Lite | Baseline | 3 | 40 | 7596.000 | 242.000 | 6676.993 | 236.787 | 1.310440 | 0.032761 | Imputed cache |
| Amazon Nova 2 Lite | STAGE | 1 | 40 | 14472.400 | 694.800 | 5327.839 | 8100.428 | 2.449828 | 0.061246 | Imputed cache |
| Amazon Nova 2 Lite | STAGE | 2 | 40 | 15172.000 | 794.000 | 5585.388 | 8492.005 | 2.732286 | 0.068307 | Imputed cache |
| Amazon Nova 2 Lite | STAGE | 3 | 40 | 16644.400 | 767.200 | 6127.434 | 9316.131 | 2.737808 | 0.068445 | Imputed cache |
| Gemma 4 26B A4B | Baseline | 1 | 40 | 5015.719 | 337.703 | 2981.153 | — | 0.954980 | 0.023874 | Recorded charge |
| Gemma 4 26B A4B | Baseline | 2 | 40 | 4842.185 | 313.770 | 3398.863 | — | 0.914590 | 0.022865 | Recorded charge |
| Gemma 4 26B A4B | Baseline | 3 | 40 | 4598.441 | 286.687 | 3605.152 | — | 0.861778 | 0.021544 | Recorded charge |
| Gemma 4 26B A4B | STAGE | 1 | 40 | 9137.090 | 513.861 | 4364.352 | — | 0.849650 | 0.021241 | Recorded charge |
| Gemma 4 26B A4B | STAGE | 2 | 40 | 10331.339 | 585.640 | 4656.384 | — | 0.976007 | 0.024400 | Recorded charge |
| Gemma 4 26B A4B | STAGE | 3 | 40 | 10008.764 | 562.629 | 4924.224 | — | 0.923454 | 0.023086 | Recorded charge |
| Claude Sonnet 5 | Baseline | 1 | 40 | 11101.600 | 73.600 | 10848.778 | 0.000 | 3.411399 | 0.085285 | Imputed cache |
| Claude Sonnet 5 | Baseline | 2 | 40 | 11318.800 | 73.600 | 11061.032 | 0.000 | 3.463743 | 0.086594 | Imputed cache |
| Claude Sonnet 5 | Baseline | 3 | 40 | 11550.400 | 75.200 | 11287.358 | 0.000 | 3.535556 | 0.088389 | Imputed cache |
| Claude Sonnet 5 | STAGE | 1 | 40 | 20734.800 | 446.800 | 14004.342 | 6402.667 | 23.931118 | 0.598278 | Imputed cache |
| Claude Sonnet 5 | STAGE | 2 | 40 | 21746.000 | 462.000 | 14687.309 | 6714.914 | 25.032300 | 0.625807 | Imputed cache |
| Claude Sonnet 5 | STAGE | 3 | 40 | 20585.600 | 426.800 | 13903.572 | 6356.596 | 23.591068 | 0.589777 | Imputed cache |

**Smart Dispute**

| Model | Method | Run | N | Input K | Output K | Cache read K | Cache write K | USD total | USD/case | Basis |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| GPT-5.6 Luna | Baseline | 1 | 50 | 9862.000 | 74.500 | 9543.000 | 318.000 | 0.359960 | 0.007199 | Recorded cache |
| GPT-5.6 Luna | Baseline | 2 | 50 | 10114.000 | 76.500 | 10016.500 | 96.000 | 0.316430 | 0.006329 | Recorded cache |
| GPT-5.6 Luna | Baseline | 3 | 50 | 10444.000 | 80.500 | 10343.500 | 99.500 | 0.328545 | 0.006571 | Recorded cache |
| GPT-5.6 Luna | STAGE | 1 | 50 | 9445.000 | 269.000 | 5695.500 | 3405.000 | 1.356860 | 0.027137 | Recorded cache |
| GPT-5.6 Luna | STAGE | 2 | 50 | 9244.000 | 262.000 | 5468.500 | 3434.500 | 1.350595 | 0.027012 | Recorded cache |
| GPT-5.6 Luna | STAGE | 3 | 50 | 9488.500 | 269.500 | 5681.000 | 3456.000 | 1.371320 | 0.027426 | Recorded cache |
| GPT-5.6 Luna | Full-policy | 1 | 50 | 28967.234 | 223.922 | 3139.456 | — | 5.497051 | 0.109941 | API-equivalent |
| GPT-5.6 Luna | Full-policy | 2 | 50 | 33593.104 | 265.518 | 4083.200 | — | 6.302266 | 0.126045 | API-equivalent |
| GPT-5.6 Luna | Full-policy | 3 | 50 | 33579.213 | 266.112 | 3949.568 | — | 6.324255 | 0.126485 | API-equivalent |
| GPT-5.6 Luna | LLM-routing | 1 | 50 | 27994.877 | 176.719 | 8779.776 | — | 4.230679 | 0.084614 | API-equivalent |
| GPT-5.6 Luna | LLM-routing | 2 | 50 | 26845.359 | 172.716 | 8716.800 | — | 4.007307 | 0.080146 | API-equivalent |
| GPT-5.6 Luna | LLM-routing | 3 | 50 | 28392.452 | 174.280 | 9094.400 | — | 4.250634 | 0.085013 | API-equivalent |
| Claude Haiku 4.5 | Baseline | 1 | 50 | 10060.500 | 106.500 | 9691.500 | 0.000 | 1.870650 | 0.037413 | Recorded cache |
| Claude Haiku 4.5 | Baseline | 2 | 50 | 10782.000 | 114.000 | 10615.500 | 0.000 | 1.798050 | 0.035961 | Recorded cache |
| Claude Haiku 4.5 | Baseline | 3 | 50 | 10679.500 | 112.500 | 10531.000 | 0.000 | 1.764100 | 0.035282 | Recorded cache |
| Claude Haiku 4.5 | STAGE | 1 | 50 | 12592.500 | 579.500 | 7092.000 | 5161.000 | 10.397450 | 0.207949 | Recorded cache |
| Claude Haiku 4.5 | STAGE | 2 | 50 | 12774.000 | 587.500 | 7184.000 | 5257.500 | 10.560275 | 0.211205 | Recorded cache |
| Claude Haiku 4.5 | STAGE | 3 | 50 | 12560.500 | 591.500 | 7118.500 | 5123.500 | 10.392225 | 0.207844 | Recorded cache |
| Claude Haiku 4.5 | Full-policy | 1 | 50 | 30987.221 | 358.877 | 0.000 | — | 32.781606 | 0.655632 | Recorded charge |
| Claude Haiku 4.5 | Full-policy | 2 | 50 | 30145.183 | 342.818 | 0.000 | — | 31.859273 | 0.637185 | Recorded charge |
| Claude Haiku 4.5 | Full-policy | 3 | 50 | 28680.160 | 323.067 | 0.000 | — | 30.295495 | 0.605910 | Recorded charge |
| Claude Haiku 4.5 | LLM-routing | 1 | 50 | 17792.153 | 196.653 | 0.000 | — | 18.775418 | 0.375508 | Recorded charge |
| Claude Haiku 4.5 | LLM-routing | 2 | 50 | 18789.282 | 203.935 | 0.000 | — | 19.795978 | 0.395920 | Recorded charge |
| Claude Haiku 4.5 | LLM-routing | 3 | 50 | 20140.350 | 210.393 | 0.000 | — | 21.192315 | 0.423846 | Recorded charge |
| Amazon Nova 2 Lite | Baseline | 1 | 50 | 16363.500 | 915.500 | 14380.500 | 484.500 | 3.816837 | 0.076337 | Recorded cache |
| Amazon Nova 2 Lite | Baseline | 2 | 50 | 14503.000 | 787.000 | 12829.500 | 467.500 | 3.291513 | 0.065830 | Recorded cache |
| Amazon Nova 2 Lite | Baseline | 3 | 49 | 14920.500 | 787.920 | 13037.430 | 475.300 | 3.369938 | 0.068774 | Recorded cache |
| Amazon Nova 2 Lite | STAGE | 1 | 50 | 11090.000 | 899.000 | 4103.000 | 6132.000 | 2.811725 | 0.056234 | Recorded cache |
| Amazon Nova 2 Lite | STAGE | 2 | 50 | 11209.500 | 896.000 | 4130.000 | 6369.500 | 2.762750 | 0.055255 | Recorded cache |
| Amazon Nova 2 Lite | STAGE | 3 | 50 | 11527.500 | 920.500 | 4220.000 | 6432.000 | 2.880400 | 0.057608 | Recorded cache |
| Claude Sonnet 5 | Baseline | 1 | 50 | 14540.000 | 140.500 | 13885.000 | 0.000 | 5.492000 | 0.109840 | Recorded cache |
| Claude Sonnet 5 | Baseline | 2 | 50 | 14618.000 | 133.000 | 14447.000 | 0.000 | 4.561400 | 0.091228 | Recorded cache |
| Claude Sonnet 5 | Baseline | 3 | 50 | 14643.000 | 131.500 | 14471.500 | 0.000 | 4.552300 | 0.091046 | Recorded cache |
| Claude Sonnet 5 | STAGE | 1 | 50 | 16013.500 | 603.000 | 10790.000 | 4961.500 | 21.115750 | 0.422315 | Recorded cache |
| Claude Sonnet 5 | STAGE | 2 | 50 | 15851.000 | 603.000 | 10659.500 | 4954.000 | 21.021900 | 0.420438 | Recorded cache |
| Claude Sonnet 5 | STAGE | 3 | 50 | 15925.500 | 587.000 | 10828.000 | 4841.500 | 20.651350 | 0.413027 | Recorded cache |

**Paystub Fraud Detection**

| Model | Method | Run | N | Input K | Output K | Cache read K | Cache write K | USD total | USD/case | Basis |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| GPT-5.6 Luna | Baseline | 1 | 51 | 1865.580 | 358.020 | 1833.874 | 31.492 | 0.474217 | 0.009298 | Imputed cache |
| GPT-5.6 Luna | Baseline | 2 | 51 | 1865.580 | 389.640 | 1833.874 | 31.492 | 0.512161 | 0.010042 | Imputed cache |
| GPT-5.6 Luna | Baseline | 3 | 51 | 1782.960 | 342.720 | 1752.658 | 30.097 | 0.453882 | 0.008900 | Imputed cache |
| GPT-5.6 Luna | STAGE | 1 | 51 | 13758.780 | 520.710 | 8225.238 | 5027.186 | 2.147424 | 0.042106 | Imputed cache |
| GPT-5.6 Luna | STAGE | 2 | 51 | 13195.230 | 496.740 | 7888.338 | 4821.276 | 2.056297 | 0.040320 | Imputed cache |
| GPT-5.6 Luna | STAGE | 3 | 51 | 13800.600 | 515.100 | 8250.239 | 5042.466 | 2.145320 | 0.042065 | Imputed cache |
| Claude Haiku 4.5 | Baseline | 1 | 51 | 5647.740 | 378.930 | 5525.189 | 0.000 | 2.569720 | 0.050387 | Imputed cache |
| Claude Haiku 4.5 | Baseline | 2 | 51 | 7034.430 | 365.670 | 6881.789 | 0.000 | 2.669170 | 0.052337 | Imputed cache |
| Claude Haiku 4.5 | Baseline | 3 | 51 | 5203.020 | 336.600 | 5090.119 | 0.000 | 2.304913 | 0.045194 | Imputed cache |
| Claude Haiku 4.5 | STAGE | 1 | 51 | 17959.140 | 1680.960 | 10130.694 | 7359.426 | 19.086172 | 0.374239 | Imputed cache |
| Claude Haiku 4.5 | STAGE | 2 | 51 | 18151.410 | 1701.360 | 10239.153 | 7438.216 | 19.302527 | 0.378481 | Imputed cache |
| Claude Haiku 4.5 | STAGE | 3 | 51 | 18607.860 | 1677.900 | 10496.635 | 7625.263 | 19.456705 | 0.381504 | Imputed cache |
| Amazon Nova 2 Lite | Baseline | 1 | 51 | 2495.940 | 315.180 | 2193.967 | 77.805 | 1.019748 | 0.019995 | Imputed cache |
| Amazon Nova 2 Lite | Baseline | 2 | 51 | 2231.760 | 261.630 | 1961.749 | 69.570 | 0.861339 | 0.016889 | Imputed cache |
| Amazon Nova 2 Lite | Baseline | 3 | 51 | 2136.900 | 218.280 | 1878.366 | 66.613 | 0.744154 | 0.014591 | Imputed cache |
| Amazon Nova 2 Lite | STAGE | 1 | 51 | 15429.030 | 2253.690 | 5680.010 | 8635.869 | 6.394171 | 0.125376 | Imputed cache |
| Amazon Nova 2 Lite | STAGE | 2 | 51 | 15692.190 | 2257.770 | 5776.890 | 8783.164 | 6.417333 | 0.125830 | Imputed cache |
| Amazon Nova 2 Lite | STAGE | 3 | 51 | 15917.610 | 2220.540 | 5859.875 | 8909.335 | 6.335361 | 0.124223 | Imputed cache |
| Claude Sonnet 5 | Baseline | 1 | 51 | 3445.560 | 515.814 | 3367.093 | 0.000 | 5.988493 | 0.117421 | Imputed cache |
| Claude Sonnet 5 | Baseline | 2 | 51 | 3418.224 | 516.630 | 3340.379 | 0.000 | 5.990065 | 0.117452 | Imputed cache |
| Claude Sonnet 5 | Baseline | 3 | 51 | 3395.937 | 514.080 | 3318.600 | 0.000 | 5.959194 | 0.116847 | Imputed cache |
| Claude Sonnet 5 | STAGE | 1 | 51 | 19599.810 | 970.020 | 13237.767 | 6052.195 | 28.097938 | 0.550940 | Imputed cache |
| Claude Sonnet 5 | STAGE | 2 | 51 | 19581.450 | 959.820 | 13225.366 | 6046.526 | 27.978704 | 0.548602 | Imputed cache |
| Claude Sonnet 5 | STAGE | 3 | 51 | 19729.860 | 968.490 | 13325.603 | 6092.353 | 28.204711 | 0.553034 | Imputed cache |

**Available timing and request statistics**

Mean seconds/case for Smart Dispute controls comes from selected-final-result durations in [case_run_results.csv](../experiment_analysis/dependency_coverage/data/case_run_results.csv). For compact runs it sums recorded attempt durations within each case, then averages across cases. Span is the first-to-last recorded run timestamp and can include idle gaps or continuations. It is not normalized for concurrency. Unknown timings are left unavailable rather than inferred from token counts. Sonnet's original report gives only aggregate mean seconds/case here, 179.52 for STAGE and 72.53 for baseline.

| Benchmark | Model | Method | Run | Mean s/case | Timed cases | Span min | Workers | Attempts | Requests | Missing usage | Request errors | Execution failures | Reasoning tokens K |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Referral Abuse | Gemma 4 26B A4B | Baseline | 1 | 94.11 | 200 | 82.67 | 4 | 200 | 1077 | 84 | 87 | 0 | 747.550 |
| Referral Abuse | Gemma 4 26B A4B | Baseline | 2 | 98.89 | 200 | 83.06 | 4 | 200 | 1017 | 68 | 68 | 0 | 741.477 |
| Referral Abuse | Gemma 4 26B A4B | Baseline | 3 | 85.31 | 200 | 71.95 | 4 | 200 | 1049 | 79 | 79 | 0 | 760.185 |
| Referral Abuse | Gemma 4 26B A4B | STAGE | 1 | 251.07 | 200 | 228.74 | 4 | 201 | 3256 | 15 | 15 | 2 | 1751.017 |
| Referral Abuse | Gemma 4 26B A4B | STAGE | 2 | 237.87 | 200 | 199.65 | 4 | 200 | 3200 | 7 | 8 | 0 | 1740.912 |
| Referral Abuse | Gemma 4 26B A4B | STAGE | 3 | 246.74 | 200 | 206.17 | 4 | 202 | 3261 | 46 | 48 | 2 | 1730.804 |
| Retail | Gemma 4 26B A4B | Baseline | 1 | 136.66 | 40 | 24.64 | 4 | 40 | 524 | 32 | 32 | 2 | 124.158 |
| Retail | Gemma 4 26B A4B | Baseline | 2 | 153.82 | 40 | 585.78 | 4 | 40 | 483 | 44 | 44 | 5 | 105.554 |
| Retail | Gemma 4 26B A4B | Baseline | 3 | 131.89 | 40 | 24.67 | 4 | 40 | 513 | 8 | 8 | 0 | 122.826 |
| Retail | Gemma 4 26B A4B | STAGE | 1 | 137.76 | 40 | 24.80 | 4 | 42 | 603 | 2 | 2 | 0 | 101.831 |
| Retail | Gemma 4 26B A4B | STAGE | 2 | 121.55 | 40 | 21.58 | 4 | 40 | 580 | 2 | 2 | 0 | 93.757 |
| Retail | Gemma 4 26B A4B | STAGE | 3 | 118.07 | 40 | 21.74 | 4 | 41 | 603 | 1 | 1 | 0 | 112.875 |
| Telecom | GPT-5.6 Luna | Full-policy | 1 | 198.22 | 40 | 62.53 | 4 | 40 | 946 | 0 | 0 | 1 | — |
| Telecom | GPT-5.6 Luna | Full-policy | 2 | 193.06 | 40 | 60.84 | 4 | 40 | 929 | 0 | 0 | 2 | — |
| Telecom | GPT-5.6 Luna | Full-policy | 3 | 188.17 | 40 | 78.44 | 3 | 40 | 940 | 0 | 0 | 3 | — |
| Telecom | GPT-5.6 Luna | LLM-routing | 1 | 171.60 | 40 | 61.87 | 4 | 40 | 797 | 0 | 0 | 7 | — |
| Telecom | GPT-5.6 Luna | LLM-routing | 2 | 165.46 | 40 | 60.51 | 4 | 40 | 770 | 1 | 1 | 7 | — |
| Telecom | GPT-5.6 Luna | LLM-routing | 3 | 162.55 | 40 | 79.21 | 3 | 40 | 819 | 0 | 0 | 7 | — |
| Telecom | Claude Haiku 4.5 | Full-policy | 1 | 162.60 | 40 | 49.08 | 4 | 40 | 880 | 0 | 0 | 13 | 0.000 |
| Telecom | Claude Haiku 4.5 | Full-policy | 2 | 169.35 | 40 | 55.28 | 4 | 40 | 891 | 0 | 0 | 12 | 0.000 |
| Telecom | Claude Haiku 4.5 | Full-policy | 3 | 156.08 | 40 | 131.38 | 4 | 40 | 855 | 0 | 0 | 11 | 0.000 |
| Telecom | Claude Haiku 4.5 | LLM-routing | 1 | 122.21 | 40 | 47.29 | 4 | 40 | 738 | 0 | 0 | 6 | 0.000 |
| Telecom | Claude Haiku 4.5 | LLM-routing | 2 | 152.67 | 40 | 55.84 | 4 | 40 | 886 | 0 | 0 | 4 | 0.000 |
| Telecom | Claude Haiku 4.5 | LLM-routing | 3 | 141.75 | 40 | 130.34 | 4 | 40 | 877 | 0 | 0 | 8 | 0.000 |
| Telecom | Gemma 4 26B A4B | Baseline | 1 | 223.49 | 40 | 39.06 | 4 | 41 | 596 | 55 | 55 | 12 | 275.345 |
| Telecom | Gemma 4 26B A4B | Baseline | 2 | 194.66 | 40 | 33.30 | 4 | 40 | 570 | 43 | 43 | 14 | 257.046 |
| Telecom | Gemma 4 26B A4B | Baseline | 3 | 159.12 | 40 | 31.65 | 4 | 40 | 533 | 30 | 30 | 12 | 234.124 |
| Telecom | Gemma 4 26B A4B | STAGE | 1 | 358.83 | 40 | 61.34 | 4 | 43 | 1192 | 5 | 5 | 0 | 400.099 |
| Telecom | Gemma 4 26B A4B | STAGE | 2 | 384.15 | 40 | 66.40 | 4 | 46 | 1314 | 7 | 7 | 1 | 456.711 |
| Telecom | Gemma 4 26B A4B | STAGE | 3 | 353.05 | 40 | 60.30 | 4 | 43 | 1257 | 2 | 2 | 2 | 440.092 |
| Smart Dispute | GPT-5.6 Luna | Baseline | 1 | 48.45 | 50 | — | — | — | — | — | — | — | — |
| Smart Dispute | GPT-5.6 Luna | Baseline | 2 | 49.36 | 50 | — | — | — | — | — | — | — | — |
| Smart Dispute | GPT-5.6 Luna | Baseline | 3 | 44.89 | 50 | — | — | — | — | — | — | — | — |
| Smart Dispute | GPT-5.6 Luna | STAGE | 1 | 92.46 | 50 | — | — | — | — | — | — | — | — |
| Smart Dispute | GPT-5.6 Luna | STAGE | 2 | 88.51 | 50 | — | — | — | — | — | — | — | — |
| Smart Dispute | GPT-5.6 Luna | STAGE | 3 | 90.55 | 50 | — | — | — | — | — | — | — | — |
| Smart Dispute | GPT-5.6 Luna | Full-policy | 1 | 101.38 | 50 | 41.48 | 4 | 50 | 940 | 8 | 8 | 8 | — |
| Smart Dispute | GPT-5.6 Luna | Full-policy | 2 | 118.08 | 50 | 44.99 | 4 | 50 | 1080 | 3 | 3 | 3 | — |
| Smart Dispute | GPT-5.6 Luna | Full-policy | 3 | 121.16 | 50 | 61.30 | 3 | 50 | 1081 | 5 | 5 | 7 | — |
| Smart Dispute | GPT-5.6 Luna | LLM-routing | 1 | 95.10 | 50 | 41.64 | 4 | 50 | 1026 | 0 | 0 | 1 | — |
| Smart Dispute | GPT-5.6 Luna | LLM-routing | 2 | 93.54 | 50 | 44.33 | 4 | 50 | 996 | 0 | 0 | 3 | — |
| Smart Dispute | GPT-5.6 Luna | LLM-routing | 3 | 97.06 | 50 | 61.70 | 3 | 50 | 1036 | 0 | 0 | 2 | — |
| Smart Dispute | Claude Haiku 4.5 | Baseline | 1 | 50.64 | 50 | — | — | — | — | — | — | — | — |
| Smart Dispute | Claude Haiku 4.5 | Baseline | 2 | 52.65 | 50 | — | — | — | — | — | — | — | — |
| Smart Dispute | Claude Haiku 4.5 | Baseline | 3 | 50.90 | 50 | — | — | — | — | — | — | — | — |
| Smart Dispute | Claude Haiku 4.5 | STAGE | 1 | 157.55 | 50 | — | — | — | — | — | — | — | — |
| Smart Dispute | Claude Haiku 4.5 | STAGE | 2 | 157.47 | 50 | — | — | — | — | — | — | — | — |
| Smart Dispute | Claude Haiku 4.5 | STAGE | 3 | 175.78 | 50 | — | — | — | — | — | — | — | — |
| Smart Dispute | Claude Haiku 4.5 | Full-policy | 1 | 162.79 | 50 | 58.25 | 4 | 50 | 1460 | 0 | 0 | 1 | 0.000 |
| Smart Dispute | Claude Haiku 4.5 | Full-policy | 2 | 178.91 | 50 | 65.34 | 4 | 50 | 1425 | 0 | 0 | 3 | 0.000 |
| Smart Dispute | Claude Haiku 4.5 | Full-policy | 3 | 150.93 | 50 | 126.42 | 4 | 50 | 1360 | 0 | 0 | 1 | 0.000 |
| Smart Dispute | Claude Haiku 4.5 | LLM-routing | 1 | 108.76 | 50 | 55.71 | 4 | 50 | 1005 | 0 | 0 | 18 | 0.000 |
| Smart Dispute | Claude Haiku 4.5 | LLM-routing | 2 | 126.74 | 50 | 63.12 | 4 | 50 | 1036 | 0 | 1 | 19 | 0.000 |
| Smart Dispute | Claude Haiku 4.5 | LLM-routing | 3 | 124.20 | 50 | 142.82 | 4 | 50 | 1103 | 0 | 0 | 10 | 0.000 |
| Smart Dispute | Amazon Nova 2 Lite | Baseline | 1 | 179.64 | 50 | — | — | — | — | — | — | — | — |
| Smart Dispute | Amazon Nova 2 Lite | Baseline | 2 | 145.57 | 50 | — | — | — | — | — | — | — | — |
| Smart Dispute | Amazon Nova 2 Lite | Baseline | 3 | 157.04 | 49 | — | — | — | — | — | — | — | — |
| Smart Dispute | Amazon Nova 2 Lite | STAGE | 1 | 162.74 | 50 | — | — | — | — | — | — | — | — |
| Smart Dispute | Amazon Nova 2 Lite | STAGE | 2 | 162.35 | 50 | — | — | — | — | — | — | — | — |
| Smart Dispute | Amazon Nova 2 Lite | STAGE | 3 | 164.49 | 50 | — | — | — | — | — | — | — | — |

**Source map and reproduction**

The main workbook's Full Data sheet supplies baseline and STAGE aggregates. Its ablation sheet contains inconsistent duplicate control token cells, so those duplicates are not used. All ablation usage comes from the compact JSON summaries. Source data is unchanged. Reasoning tokens, where reported above, are already included in output tokens.

| Benchmark | Model | Method | Run | Usage source |
|---|---|---|---:|---|
| Referral Abuse | GPT-5.6 Luna | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 2, O/K |
| Referral Abuse | GPT-5.6 Luna | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 2, P/L |
| Referral Abuse | GPT-5.6 Luna | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 2, Q/M |
| Referral Abuse | GPT-5.6 Luna | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 3, O/K |
| Referral Abuse | GPT-5.6 Luna | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 3, P/L |
| Referral Abuse | GPT-5.6 Luna | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 3, Q/M |
| Referral Abuse | Claude Haiku 4.5 | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 4, O/K |
| Referral Abuse | Claude Haiku 4.5 | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 4, P/L |
| Referral Abuse | Claude Haiku 4.5 | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 4, Q/M |
| Referral Abuse | Claude Haiku 4.5 | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 5, O/K |
| Referral Abuse | Claude Haiku 4.5 | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 5, P/L |
| Referral Abuse | Claude Haiku 4.5 | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 5, Q/M |
| Referral Abuse | Amazon Nova 2 Lite | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 8, O/K |
| Referral Abuse | Amazon Nova 2 Lite | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 8, P/L |
| Referral Abuse | Amazon Nova 2 Lite | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 8, Q/M |
| Referral Abuse | Amazon Nova 2 Lite | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 9, O/K |
| Referral Abuse | Amazon Nova 2 Lite | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 9, P/L |
| Referral Abuse | Amazon Nova 2 Lite | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 9, Q/M |
| Referral Abuse | Gemma 4 26B A4B | Baseline | 1 | [gemma4 runs/sop_bench/baseline_gemma4_26b_a4b_run1/summary.json](gemma4%20runs/sop_bench/baseline_gemma4_26b_a4b_run1/summary.json) |
| Referral Abuse | Gemma 4 26B A4B | Baseline | 2 | [gemma4 runs/sop_bench/baseline_gemma4_26b_a4b_run2/summary.json](gemma4%20runs/sop_bench/baseline_gemma4_26b_a4b_run2/summary.json) |
| Referral Abuse | Gemma 4 26B A4B | Baseline | 3 | [gemma4 runs/sop_bench/baseline_gemma4_26b_a4b_run3/summary.json](gemma4%20runs/sop_bench/baseline_gemma4_26b_a4b_run3/summary.json) |
| Referral Abuse | Gemma 4 26B A4B | STAGE | 1 | [gemma4 runs/sop_bench/agentflow_gemma4_26b_a4b_run1/summary.json](gemma4%20runs/sop_bench/agentflow_gemma4_26b_a4b_run1/summary.json) |
| Referral Abuse | Gemma 4 26B A4B | STAGE | 2 | [gemma4 runs/sop_bench/agentflow_gemma4_26b_a4b_run2/summary.json](gemma4%20runs/sop_bench/agentflow_gemma4_26b_a4b_run2/summary.json) |
| Referral Abuse | Gemma 4 26B A4B | STAGE | 3 | [gemma4 runs/sop_bench/agentflow_gemma4_26b_a4b_run3/summary.json](gemma4%20runs/sop_bench/agentflow_gemma4_26b_a4b_run3/summary.json) |
| Referral Abuse | Claude Sonnet 5 | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 6, O/K |
| Referral Abuse | Claude Sonnet 5 | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 6, P/L |
| Referral Abuse | Claude Sonnet 5 | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 6, Q/M |
| Referral Abuse | Claude Sonnet 5 | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 7, O/K |
| Referral Abuse | Claude Sonnet 5 | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 7, P/L |
| Referral Abuse | Claude Sonnet 5 | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 7, Q/M |
| Retail | GPT-5.6 Luna | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 22, O/K |
| Retail | GPT-5.6 Luna | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 22, P/L |
| Retail | GPT-5.6 Luna | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 22, Q/M |
| Retail | GPT-5.6 Luna | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 23, O/K |
| Retail | GPT-5.6 Luna | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 23, P/L |
| Retail | GPT-5.6 Luna | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 23, Q/M |
| Retail | Claude Haiku 4.5 | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 24, O/K |
| Retail | Claude Haiku 4.5 | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 24, P/L |
| Retail | Claude Haiku 4.5 | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 24, Q/M |
| Retail | Claude Haiku 4.5 | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 25, O/K |
| Retail | Claude Haiku 4.5 | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 25, P/L |
| Retail | Claude Haiku 4.5 | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 25, Q/M |
| Retail | Amazon Nova 2 Lite | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 28, O/K |
| Retail | Amazon Nova 2 Lite | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 28, P/L |
| Retail | Amazon Nova 2 Lite | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 28, Q/M |
| Retail | Amazon Nova 2 Lite | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 29, O/K |
| Retail | Amazon Nova 2 Lite | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 29, P/L |
| Retail | Amazon Nova 2 Lite | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 29, Q/M |
| Retail | Gemma 4 26B A4B | Baseline | 1 | [gemma4 runs/tau2_retail/baseline_gemma4_26b_a4b_run1/summary.json](gemma4%20runs/tau2_retail/baseline_gemma4_26b_a4b_run1/summary.json) |
| Retail | Gemma 4 26B A4B | Baseline | 2 | [gemma4 runs/tau2_retail/baseline_gemma4_26b_a4b_run2/summary.json](gemma4%20runs/tau2_retail/baseline_gemma4_26b_a4b_run2/summary.json) |
| Retail | Gemma 4 26B A4B | Baseline | 3 | [gemma4 runs/tau2_retail/baseline_gemma4_26b_a4b_run3/summary.json](gemma4%20runs/tau2_retail/baseline_gemma4_26b_a4b_run3/summary.json) |
| Retail | Gemma 4 26B A4B | STAGE | 1 | [gemma4 runs/tau2_retail/agentflow_gemma4_26b_a4b_run1/summary.json](gemma4%20runs/tau2_retail/agentflow_gemma4_26b_a4b_run1/summary.json) |
| Retail | Gemma 4 26B A4B | STAGE | 2 | [gemma4 runs/tau2_retail/agentflow_gemma4_26b_a4b_run2/summary.json](gemma4%20runs/tau2_retail/agentflow_gemma4_26b_a4b_run2/summary.json) |
| Retail | Gemma 4 26B A4B | STAGE | 3 | [gemma4 runs/tau2_retail/agentflow_gemma4_26b_a4b_run3/summary.json](gemma4%20runs/tau2_retail/agentflow_gemma4_26b_a4b_run3/summary.json) |
| Retail | Claude Sonnet 5 | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 26, O/K |
| Retail | Claude Sonnet 5 | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 26, P/L |
| Retail | Claude Sonnet 5 | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 26, Q/M |
| Retail | Claude Sonnet 5 | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 27, O/K |
| Retail | Claude Sonnet 5 | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 27, P/L |
| Retail | Claude Sonnet 5 | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 27, Q/M |
| Telecom | GPT-5.6 Luna | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 12, O/K |
| Telecom | GPT-5.6 Luna | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 12, P/L |
| Telecom | GPT-5.6 Luna | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 12, Q/M |
| Telecom | GPT-5.6 Luna | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 13, O/K |
| Telecom | GPT-5.6 Luna | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 13, P/L |
| Telecom | GPT-5.6 Luna | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 13, Q/M |
| Telecom | GPT-5.6 Luna | Full-policy | 1 | [ablation/tau2_telecom/agentflow_full_policy_luna5_6_run1/summary.json](ablation/tau2_telecom/agentflow_full_policy_luna5_6_run1/summary.json) |
| Telecom | GPT-5.6 Luna | Full-policy | 2 | [ablation/tau2_telecom/agentflow_full_policy_luna5_6_run2/summary.json](ablation/tau2_telecom/agentflow_full_policy_luna5_6_run2/summary.json) |
| Telecom | GPT-5.6 Luna | Full-policy | 3 | [ablation/tau2_telecom/agentflow_full_policy_luna5_6_run3/summary.json](ablation/tau2_telecom/agentflow_full_policy_luna5_6_run3/summary.json) |
| Telecom | GPT-5.6 Luna | LLM-routing | 1 | [ablation/tau2_telecom/agentflow_llm_routing_luna5_6_run1/summary.json](ablation/tau2_telecom/agentflow_llm_routing_luna5_6_run1/summary.json) |
| Telecom | GPT-5.6 Luna | LLM-routing | 2 | [ablation/tau2_telecom/agentflow_llm_routing_luna5_6_run2/summary.json](ablation/tau2_telecom/agentflow_llm_routing_luna5_6_run2/summary.json) |
| Telecom | GPT-5.6 Luna | LLM-routing | 3 | [ablation/tau2_telecom/agentflow_llm_routing_luna5_6_run3/summary.json](ablation/tau2_telecom/agentflow_llm_routing_luna5_6_run3/summary.json) |
| Telecom | Claude Haiku 4.5 | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 14, O/K |
| Telecom | Claude Haiku 4.5 | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 14, P/L |
| Telecom | Claude Haiku 4.5 | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 14, Q/M |
| Telecom | Claude Haiku 4.5 | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 15, O/K |
| Telecom | Claude Haiku 4.5 | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 15, P/L |
| Telecom | Claude Haiku 4.5 | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 15, Q/M |
| Telecom | Claude Haiku 4.5 | Full-policy | 1 | [ablation/tau2_telecom/agentflow_full_policy_haiku4_5_run1/summary.json](ablation/tau2_telecom/agentflow_full_policy_haiku4_5_run1/summary.json) |
| Telecom | Claude Haiku 4.5 | Full-policy | 2 | [ablation/tau2_telecom/agentflow_full_policy_haiku4_5_run2/summary.json](ablation/tau2_telecom/agentflow_full_policy_haiku4_5_run2/summary.json) |
| Telecom | Claude Haiku 4.5 | Full-policy | 3 | [ablation/tau2_telecom/agentflow_full_policy_haiku4_5_run3/summary.json](ablation/tau2_telecom/agentflow_full_policy_haiku4_5_run3/summary.json) |
| Telecom | Claude Haiku 4.5 | LLM-routing | 1 | [ablation/tau2_telecom/agentflow_llm_routing_haiku4_5_run1/summary.json](ablation/tau2_telecom/agentflow_llm_routing_haiku4_5_run1/summary.json) |
| Telecom | Claude Haiku 4.5 | LLM-routing | 2 | [ablation/tau2_telecom/agentflow_llm_routing_haiku4_5_run2/summary.json](ablation/tau2_telecom/agentflow_llm_routing_haiku4_5_run2/summary.json) |
| Telecom | Claude Haiku 4.5 | LLM-routing | 3 | [ablation/tau2_telecom/agentflow_llm_routing_haiku4_5_run3/summary.json](ablation/tau2_telecom/agentflow_llm_routing_haiku4_5_run3/summary.json) |
| Telecom | Amazon Nova 2 Lite | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 18, O/K |
| Telecom | Amazon Nova 2 Lite | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 18, P/L |
| Telecom | Amazon Nova 2 Lite | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 18, Q/M |
| Telecom | Amazon Nova 2 Lite | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 19, O/K |
| Telecom | Amazon Nova 2 Lite | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 19, P/L |
| Telecom | Amazon Nova 2 Lite | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 19, Q/M |
| Telecom | Gemma 4 26B A4B | Baseline | 1 | [gemma4 runs/tau2_telecom/baseline_gemma4_26b_a4b_run1/summary.json](gemma4%20runs/tau2_telecom/baseline_gemma4_26b_a4b_run1/summary.json) |
| Telecom | Gemma 4 26B A4B | Baseline | 2 | [gemma4 runs/tau2_telecom/baseline_gemma4_26b_a4b_run2/summary.json](gemma4%20runs/tau2_telecom/baseline_gemma4_26b_a4b_run2/summary.json) |
| Telecom | Gemma 4 26B A4B | Baseline | 3 | [gemma4 runs/tau2_telecom/baseline_gemma4_26b_a4b_run3/summary.json](gemma4%20runs/tau2_telecom/baseline_gemma4_26b_a4b_run3/summary.json) |
| Telecom | Gemma 4 26B A4B | STAGE | 1 | [gemma4 runs/tau2_telecom/agentflow_gemma4_26b_a4b_run1/summary.json](gemma4%20runs/tau2_telecom/agentflow_gemma4_26b_a4b_run1/summary.json) |
| Telecom | Gemma 4 26B A4B | STAGE | 2 | [gemma4 runs/tau2_telecom/agentflow_gemma4_26b_a4b_run2/summary.json](gemma4%20runs/tau2_telecom/agentflow_gemma4_26b_a4b_run2/summary.json) |
| Telecom | Gemma 4 26B A4B | STAGE | 3 | [gemma4 runs/tau2_telecom/agentflow_gemma4_26b_a4b_run3/summary.json](gemma4%20runs/tau2_telecom/agentflow_gemma4_26b_a4b_run3/summary.json) |
| Telecom | Claude Sonnet 5 | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 16, O/K |
| Telecom | Claude Sonnet 5 | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 16, P/L |
| Telecom | Claude Sonnet 5 | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 16, Q/M |
| Telecom | Claude Sonnet 5 | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 17, O/K |
| Telecom | Claude Sonnet 5 | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 17, P/L |
| Telecom | Claude Sonnet 5 | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 17, Q/M |
| Smart Dispute | GPT-5.6 Luna | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 32, O/K |
| Smart Dispute | GPT-5.6 Luna | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 32, P/L |
| Smart Dispute | GPT-5.6 Luna | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 32, Q/M |
| Smart Dispute | GPT-5.6 Luna | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 33, O/K |
| Smart Dispute | GPT-5.6 Luna | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 33, P/L |
| Smart Dispute | GPT-5.6 Luna | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 33, Q/M |
| Smart Dispute | GPT-5.6 Luna | Full-policy | 1 | [ablation/smart_dispute/agentflow_full_policy_luna5_6_run1/summary.json](ablation/smart_dispute/agentflow_full_policy_luna5_6_run1/summary.json) |
| Smart Dispute | GPT-5.6 Luna | Full-policy | 2 | [ablation/smart_dispute/agentflow_full_policy_luna5_6_run2/summary.json](ablation/smart_dispute/agentflow_full_policy_luna5_6_run2/summary.json) |
| Smart Dispute | GPT-5.6 Luna | Full-policy | 3 | [ablation/smart_dispute/agentflow_full_policy_luna5_6_run3/summary.json](ablation/smart_dispute/agentflow_full_policy_luna5_6_run3/summary.json) |
| Smart Dispute | GPT-5.6 Luna | LLM-routing | 1 | [ablation/smart_dispute/agentflow_llm_routing_luna5_6_run1/summary.json](ablation/smart_dispute/agentflow_llm_routing_luna5_6_run1/summary.json) |
| Smart Dispute | GPT-5.6 Luna | LLM-routing | 2 | [ablation/smart_dispute/agentflow_llm_routing_luna5_6_run2/summary.json](ablation/smart_dispute/agentflow_llm_routing_luna5_6_run2/summary.json) |
| Smart Dispute | GPT-5.6 Luna | LLM-routing | 3 | [ablation/smart_dispute/agentflow_llm_routing_luna5_6_run3/summary.json](ablation/smart_dispute/agentflow_llm_routing_luna5_6_run3/summary.json) |
| Smart Dispute | Claude Haiku 4.5 | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 34, O/K |
| Smart Dispute | Claude Haiku 4.5 | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 34, P/L |
| Smart Dispute | Claude Haiku 4.5 | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 34, Q/M |
| Smart Dispute | Claude Haiku 4.5 | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 35, O/K |
| Smart Dispute | Claude Haiku 4.5 | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 35, P/L |
| Smart Dispute | Claude Haiku 4.5 | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 35, Q/M |
| Smart Dispute | Claude Haiku 4.5 | Full-policy | 1 | [ablation/smart_dispute/agentflow_full_policy_haiku4_5_run1/summary.json](ablation/smart_dispute/agentflow_full_policy_haiku4_5_run1/summary.json) |
| Smart Dispute | Claude Haiku 4.5 | Full-policy | 2 | [ablation/smart_dispute/agentflow_full_policy_haiku4_5_run2/summary.json](ablation/smart_dispute/agentflow_full_policy_haiku4_5_run2/summary.json) |
| Smart Dispute | Claude Haiku 4.5 | Full-policy | 3 | [ablation/smart_dispute/agentflow_full_policy_haiku4_5_run3/summary.json](ablation/smart_dispute/agentflow_full_policy_haiku4_5_run3/summary.json) |
| Smart Dispute | Claude Haiku 4.5 | LLM-routing | 1 | [ablation/smart_dispute/agentflow_llm_routing_haiku4_5_run1/summary.json](ablation/smart_dispute/agentflow_llm_routing_haiku4_5_run1/summary.json) |
| Smart Dispute | Claude Haiku 4.5 | LLM-routing | 2 | [ablation/smart_dispute/agentflow_llm_routing_haiku4_5_run2/summary.json](ablation/smart_dispute/agentflow_llm_routing_haiku4_5_run2/summary.json) |
| Smart Dispute | Claude Haiku 4.5 | LLM-routing | 3 | [ablation/smart_dispute/agentflow_llm_routing_haiku4_5_run3/summary.json](ablation/smart_dispute/agentflow_llm_routing_haiku4_5_run3/summary.json) |
| Smart Dispute | Amazon Nova 2 Lite | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 38, O/K |
| Smart Dispute | Amazon Nova 2 Lite | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 38, P/L |
| Smart Dispute | Amazon Nova 2 Lite | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 38, Q/M |
| Smart Dispute | Amazon Nova 2 Lite | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 39, O/K |
| Smart Dispute | Amazon Nova 2 Lite | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 39, P/L |
| Smart Dispute | Amazon Nova 2 Lite | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 39, Q/M |
| Smart Dispute | Claude Sonnet 5 | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 36, O/K |
| Smart Dispute | Claude Sonnet 5 | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 36, P/L |
| Smart Dispute | Claude Sonnet 5 | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 36, Q/M |
| Smart Dispute | Claude Sonnet 5 | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 37, O/K |
| Smart Dispute | Claude Sonnet 5 | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 37, P/L |
| Smart Dispute | Claude Sonnet 5 | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 37, Q/M |
| Paystub Fraud Detection | GPT-5.6 Luna | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 40, O/K |
| Paystub Fraud Detection | GPT-5.6 Luna | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 40, P/L |
| Paystub Fraud Detection | GPT-5.6 Luna | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 40, Q/M |
| Paystub Fraud Detection | GPT-5.6 Luna | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 41, O/K |
| Paystub Fraud Detection | GPT-5.6 Luna | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 41, P/L |
| Paystub Fraud Detection | GPT-5.6 Luna | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 41, Q/M |
| Paystub Fraud Detection | Claude Haiku 4.5 | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 42, O/K |
| Paystub Fraud Detection | Claude Haiku 4.5 | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 42, P/L |
| Paystub Fraud Detection | Claude Haiku 4.5 | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 42, Q/M |
| Paystub Fraud Detection | Claude Haiku 4.5 | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 43, O/K |
| Paystub Fraud Detection | Claude Haiku 4.5 | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 43, P/L |
| Paystub Fraud Detection | Claude Haiku 4.5 | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 43, Q/M |
| Paystub Fraud Detection | Amazon Nova 2 Lite | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 46, O/K |
| Paystub Fraud Detection | Amazon Nova 2 Lite | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 46, P/L |
| Paystub Fraud Detection | Amazon Nova 2 Lite | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 46, Q/M |
| Paystub Fraud Detection | Amazon Nova 2 Lite | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 47, O/K |
| Paystub Fraud Detection | Amazon Nova 2 Lite | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 47, P/L |
| Paystub Fraud Detection | Amazon Nova 2 Lite | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 47, Q/M |
| Paystub Fraud Detection | Claude Sonnet 5 | Baseline | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 44, O/K |
| Paystub Fraud Detection | Claude Sonnet 5 | Baseline | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 44, P/L |
| Paystub Fraud Detection | Claude Sonnet 5 | Baseline | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 44, Q/M |
| Paystub Fraud Detection | Claude Sonnet 5 | STAGE | 1 | [Workbook](agentflow-v2.xlsx), Full Data row 45, O/K |
| Paystub Fraud Detection | Claude Sonnet 5 | STAGE | 2 | [Workbook](agentflow-v2.xlsx), Full Data row 45, P/L |
| Paystub Fraud Detection | Claude Sonnet 5 | STAGE | 3 | [Workbook](agentflow-v2.xlsx), Full Data row 45, Q/M |

Reproduce from the repository root with `.\.venv\Scripts\python.exe docs/manuscript_NAACL/experiment_analysis/cost_analysis/summarize_costs.py`. The script reads saved files only and does not call providers or modify the manuscript or workbook.
