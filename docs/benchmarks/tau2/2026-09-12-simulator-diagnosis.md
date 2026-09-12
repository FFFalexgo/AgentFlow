# Telecom failures and retail simulator comparison

## Evidence and comparison

This diagnosis compares the 40-task-per-domain [earlier Luna-simulator run](../../../benchmark/results/tau2_test/eval_20260912_154012_0001/summary.json) with the [Sonnet-simulator rerun](../../../benchmark/results/tau2_test/eval_20260912_170816_0001/summary.json). Agent and judge used OpenRouter Luna in both. The simulator changed to Sonnet 5 while the customer-call limit increased from 20 to 40 and the node step limit increased from 50 to 80. The simultaneous changes and unseeded model sampling prevent attributing the aggregate score difference to the simulator alone.

Retail fell from 32/40 to 27/40: seven formerly passing cases failed (32, 33, 39, 49, 60, 74, 100), while two formerly failing cases passed (56, 62). All 13 retail zeros in the rerun had completed agent execution and complete native scoring. None had a node error or reached a conversation limit. They used between two and eight customer calls. Eleven had no identical repeated domain call. Only 38 and 100 repeated reads, all `get_order_details`; none repeated a mutation. There is no evidence that a runaway tool loop caused this retail score drop.

## Telecom: distinct failure mechanisms

**267 is an unresolved payment handoff, not a loop.** The agent correctly identified an unseated SIM and an overdue-bill suspension. The simulator reseated the SIM. The agent sent a payment request, and the simulator checked it and verbally accepted, then asked how to pay. The agent read the still-unpaid bill and escalated on the assumption that payment could not be completed with its tools. The simulator had `make_payment`, but the agent never instructed the customer to complete payment. The carrier line was not resumed, so the connectivity assertions correctly failed. The duplicated phone lookup is a read across graph nodes; no repeated write caused this zero.

The minimal behavioral correction would be to distinguish acceptance from completed payment: direct the customer to pay the request, verify the bill is paid, then resume the line and retest service. This report does not change the graph or scoring to force that outcome.

**333 was an agent structured-output failure.** In the failed whole-case attempt, all three `route_request` node attempts ended with JSON in ordinary assistant text, including repeated JSON objects and stray characters. None ended by calling the node's structured-result tool. The builder uses `ToolStrategy(node.result_model)`, while `runtime.py` requires the returned `structured_response` field. The absent field therefore produced `invalid_output: 'structured_response'`. Repeated customer lookup occurred because the node retried; there was no runaway domain-tool loop. A subsequent whole-case attempt passed in the original batch, so another blind retry is not evidence of a fix. A suitable follow-up is a targeted result-tool reminder/format recovery, rather than another budget increase or silently parsing arbitrary chat text as a valid result. Executor code is unchanged by this diagnosis.

Across the rerun there were eleven invalid-output node errors, all in telecom. Ten ended with JSON text and no final tool invocation; one ended with empty text. These were agent output-format failures, not retail judge errors or simulator database corruption.

**251 did hit the 80-step limit.** Saved checkpoints show 26 tool calls in the first troubleshooting attempt. Two final speed reports remained at 27.50 Mbps after changing the network preference. The next node attempt checked the still-connected VPN, disconnected it, and obtained 275 Mbps. The extra speed test was unproductive repetition, but there was no duplicated data refuel. Its internal retry recovered. A higher limit does not address this remaining diagnostic sequencing issue.

## Retail: why the exact scores fell

The simulator receives the complete scenario, including conditional instructions, through `dataset._instructions_text` and `UserSimulator`. The inspected failures are not caused by dropping a scenario field at that boundary. Simulation fidelity and exact-reference reward are separate questions.

| Newly failing case | Observed difference | Interpretation |
|---|---|---|
| 32 | Agent transferred immediately after the missing-tablet refund request. The remaining cancellations and return were never discussed. | Early agent escalation ended a multi-part scenario before the simulator could reveal later requests. The earlier Luna conversation reached those requests. |
| 33 | Agent transferred because partial cancellation was unsupported, without first explaining that limit to the customer. | The fallback request to update the profile address never surfaced. This is an interaction/agent escalation issue. |
| 39 | Sonnet invented that the new street address was in an unpacked box and agreed to call back. The scenario says the address is in the recent order and can be mentioned to the agent. | Concrete simulator drift: it omitted the supplied route to the address and invented a different reason it was unavailable. The profile stayed unchanged. |
| 49 | Sonnet omitted the requirement to choose the cheapest remaining earbud in the order and approved a different IPX4 variant. | Concrete simulator failure to maintain a required preference; the database correctly differs from the reference. |
| 60 | Agent offered one blue IPX4 option below the original price; Sonnet approved it. The reference expects the non-waterproof option. | The scenario says to prefer no water resistance **if and only if several options are offered**. That condition did not occur. The earlier Luna simulator volunteered the conditional preference in its opening, producing a higher score while violating that disclosure condition. Sonnet's zero here is not sufficient evidence of worse simulation. |
| 74 | Correct laptop variant and cancellation, but the agent chose the original PayPal method without asking which payment method to use. | Scenario says to request the credit card **if asked**. The reference unconditionally expects the credit-card mutation. This combines an agent assumption with a conditional-dialogue/reference mismatch; the simulator was not asked to make that choice. |
| 100 | Agent offered bamboo and plastic skateboard variants. Sonnet selected cheaper plastic; the reference fixes bamboo. Other requested actions completed. | The scenario specifies length and design but not material. The additional customer choice changes exact state. This is underspecified preference handling with an over-specific reference, not a missing tool result. |

The other six retail zeros also have distinguishable causes:

| Case | Cause |
|---|---|
| 27 | The agent promised both a return and an exchange on one order, performed the return first, then hit `Non-delivered order cannot be exchanged`. The customer preferred exchange if both were impossible. This is a real mutation-order/planning mistake. |
| 36 | The agent escalated on unsupported split payment before discussing the scenario's cheaper-variant/cancellation alternatives. The initial email lookup error was recovered by name and ZIP; it was not the terminal cause. |
| 38 | The order was canceled, but the simulator chose `ordered by mistake` when asked for a reason; the reference expects `no longer needed`. An exact database field mismatch yields zero despite successful cancellation. |
| 45 | Agent offered one bagged canister vacuum, which the simulator accepted. The scenario permits a bagless preference only if several options are offered, while the reference fixes a different variant/price. Similar conditional-reference issue to case 60. |
| 64 | Agent offered two available 4K waterproof cameras within the original price; the customer chose silver, while the reference chooses black. Both satisfy the stated resolution/waterproof/price requirements. The source reference also contains an invalid exchange call on a pending order, followed by a valid modification; the existing scorer records and continues after that reference error. |
| 77 | The agent transferred on the request to place a new order, without giving the customer an opportunity to request the scenario's exchange fallback. |

The six recorded domain errors across both domains were ordinary returned tool errors: the exchange error in 27; failed email/name lookups in 36, 38, 55, and 68; and an invalid data-usage lookup in telecom 322. All had paired error results. The lookup errors were recovered. Retail 55 and 68 and telecom 322 ultimately passed. Retail NL scoring failed valid checks in 36, 45, and 60; there were no judge invocation/schema failures in the completed batch.

## What to change next

1. For telecom payment, make the distinction between accepting a request and executing payment explicit in customer-facing instructions, and verify payment before escalating.
2. Review retail escalation behavior so the agent explains unsupported operations and allows customer alternatives before transferring. Do not reveal private fallback goals to the agent.
3. Audit simulator fidelity independently of reward, particularly invented facts and lost mandatory preferences. Do not force the simulator to volunteer conditional preferences merely to match gold actions.
4. Flag scenario/reference ambiguities for benchmark review. Preserve the current upstream scoring and original results; accepting alternative states would be a separately defined metric.
5. Address the agent's structured-result-tool compliance separately from budget tuning. Further executor changes require separate agreement.

## Diagnostic reruns

The new `benchmark.experiments` CLI runs one fresh telecom 267 case and retail 39/49/60 with each simulator. Retail keeps the same Luna agent/judge, graphs, reasoning, and 40/80 limits. Retries are disabled. These selected, unseeded diagnostic samples cannot estimate full-split performance or establish a model-level causal effect. Results are kept under `benchmark/results/tau2_diagnosis/cli_20260912/`, separate from both 80-case batches.

Initial sandbox attempts were stopped after a public OpenRouter connectivity check returned Windows socket permission error 10013. They produced no task scores. Network-enabled retries use separate output directories.

| Diagnostic case | Sonnet simulator reward / action | Luna simulator reward / action |
|---|---|---|
| Telecom 267 | 1 / 1 | Not rerun |
| Retail 39 | 0 / 0 | 1 / 1 |
| Retail 49 | 1 / 0 | 1 / 0 |
| Retail 60 | 0 / 0 | 1 / 1 |

All seven diagnostic executions completed with complete scoring and no node errors. The 60 native domain calls have 60 matching results, with no duplicate call identities or unpaired results. Retail 49's action score is zero despite full reward because the full reference action list includes calls the agent did not make; ACTION is not in this case's active reward basis. Reward aggregation remains unchanged.

Telecom 267's simulator executed `make_payment` this time after the agent asked it to check and accept the payment request. The agent verified the paid bill, resumed service, and rebooted the phone. This confirms that payment execution and synchronization are available and working; it does not establish that the earlier handoff problem was fixed by a code change. No graph, executor, prompt, or scorer change was made for the diagnostic retry.

Retail 39 reproduced the same Sonnet drift: it invented an unpacked-address problem instead of directing the agent to the recent order. Luna supplied the recent-order instruction, later caught an agent-written suite-number error, and obtained the correct final address. Both simulators passed 49 this time: Sonnet supplied the cheapest-variant preference after the agent listed the three ordered earbuds. This illustrates dialogue sensitivity and sampling variation; 49 is not a deterministic failure for Sonnet.

On 60, Luna again volunteered the conditional non-waterproof preference in the opening, before the agent offered any alternatives, and received the reference variant. Sonnet accepted the one available cheaper blue option offered and received a zero. This controlled-settings sample reproduces a reward difference without establishing worse simulator fidelity for Sonnet. A blanket simulator switch based on reward alone would conceal that distinction.

Saved outcomes: [telecom retry](../../../benchmark/results/tau2_diagnosis/cli_20260912/telecom_network/summary.json), [Sonnet retail diagnostics](../../../benchmark/results/tau2_diagnosis/cli_20260912/retail_sonnet_network/summary.json), and [Luna retail diagnostics](../../../benchmark/results/tau2_diagnosis/cli_20260912/retail_luna_network/summary.json). Each directory contains resolved run settings, first-attempt and terminal summaries, progress, and per-case result/workspace references. These outcomes do not replace or modify the original full-run scores.
