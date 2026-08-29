# AgentFlow current status

## Purpose and audience

This is a manager-facing storyboard for an HTML presentation about AgentFlow. The audience already understands the initiative at a high level, so the presentation focuses on the production problem, what the team has built, measured performance, cost, limitations, and the path forward.

Paper title: **STAGE: Stateful Translation to Agentic Graph Execution with Policy-Scoped Context and Deterministic Control**

Recommended length: 12 to 15 minutes, followed by discussion.

---

## Slide 1 — AgentFlow current status

### Headline

**AgentFlow: controlled execution for banking policies**

### Subtitle

Current status, measured results, cost, and production roadmap

### Status

- **arXiv:** [arXiv:2608.22538](https://arxiv.org/abs/2608.22538)
- **Workshop submission:** 2nd Workshop on Agentic AI Benchmark and Application for Enterprise Tasks, or AABA4ET
- **Workshop date:** December 11 or 12, 2026
- **Workshop location:** Sydney, Australia
- **NeurIPS 2026:** Sydney, Australia, with satellite meetings in Atlanta, USA, and Paris, France

### Visual direction

Use a restrained title layout with two status markers: **arXiv published** and **workshop submitted**. Highlight **AgentFlow** in cyan and size the headline to resolve into two rows.

---

## Slide 2 — The production problem

### Headline

**Long banking policies make reliable agent execution difficult**

### Four production problems

1. **Context pressure:** Policy text competes with case history, evidence, conversation, and tool results for limited model attention.
2. **Path drift:** Required steps can be skipped, repeated, misordered, or routed to the wrong outcome.
3. **Hidden compliance risk:** A plausible final answer can conceal a path that did not follow the required procedure.
4. **Weak diagnosis:** When reasoning and control share one trajectory, failures are difficult to locate, audit, and correct.

### Manual fallback

Pure human review and repeated developer handoffs make policy implementation slow and inefficient.

---

## Slide 3 — How AgentFlow works

### Headline

**AgentFlow separates local judgment from procedural control**

| Job | Best owner |
| --- | --- |
| Understand the user's request, interpret evidence, and make a local judgment | LLM |
| Remember, order, and enforce every required policy step | Deterministic code |

### AgentFlow principle

> **The LLM owns local meaning; code owns deterministic procedures.**

### Proof points

- Up to **+58.1 percentage points** in accuracy on Smart Dispute.
- Up to **+65.7 percentage points** in repeated success on Smart Dispute.
- Evaluated across **four workflows**, with the largest gains on the deepest banking workflow.

---

## Slide 4 — From policy document to governed execution

### Headline

**AgentFlow turns policy text into a reviewed graph, then executes it within approved boundaries**

### Custom animation

Create an original native HTML and CSS animation for the presentation's dark background. Do not use or trace the paper figure.

### Animation sequence

1. **Policy document:** A long policy enters from the left. Relevant passages illuminate in warm amber while the remaining text recedes.
2. **Semantic units:** Highlighted passages detach into compact source-linked units. Each unit retains a visible locator back to the policy.
3. **Execution nodes:** Related units combine into bounded action and decision nodes. Node type, permitted tools, expected output, and evidence requirements appear progressively.
4. **Reviewed graph:** Nodes connect into the approved procedure. Valid paths glow in blue; retries, escalation, and terminal states use distinct but restrained accents.
5. **Governed execution:** A single case moves through the graph. The active node receives local policy context, the LLM returns a typed judgment, and deterministic code advances only through an approved transition.
6. **Review record:** The executed path remains illuminated and resolves into a versioned evidence and audit record.

### Dark-background visual system

- Use deep charcoal or midnight navy as the canvas, with subtle texture rather than a flat black field.
- Use amber for authoritative policy text, blue for deterministic graph control, and cyan for the active execution path.
- Represent LLM judgment with a soft violet pulse contained inside the active node; it should never visually control the connecting edges.
- Keep motion left to right and continuous so the audience sees one artifact transform into the next.
- Avoid UI cards, dense labels, and a literal recreation of the paper figure.

### What the platform produces

- A source-linked representation of the policy.
- Bounded semantic action and decision nodes.
- An executable graph with explicit state and permitted transitions.
- Test and review views for the development team and policy owners.
- A versioned artifact that can be approved and deployed.
- Current input: Markdown policies. Next input: PDF policies with page-level source references.

### Ownership boundary

| Development team | Policy and business owners |
| --- | --- |
| Provide tools to generate, visualize, test, validate, review, version, and execute policy graphs | Own the authoritative policy, approve the graph, decide acceptable policy interpretation, and authorize production use |

### Key message

The development team enables controlled translation and execution. It does not own the policy or approve the business procedure represented by the graph.

---

## Slide 5 — Inside one AgentFlow execution

### Headline

**A case advances one node at a time, with every result validated and recorded**

### Illustrative paystub graph

1. **Observe: Fetch paystub.** A fresh bounded agent locates the submitted document and returns a summary with evidence references.
2. **Decide: Required fields present?** A new agent checks only the required name, employer, pay period, pay, and business-number fields. Missing information routes to human review.
3. **Decide: Identity and employer valid?** A new agent compares the extracted values with only the rules scoped to this node, such as the applicant-name match, nine-digit business-number format, approved-employer reference, and masked SIN format. A failed check routes to human review.
4. **Process: Record verification.** A final agent consolidates the evidence into the terminal verification summary.

### Animation sequence

- Animate the approved path from top to bottom.
- At each node, show a fresh local agent becoming active while all other nodes recede.
- Replace the right-hand local-context panel with the current node's instruction, permitted inputs, bounded result contract, and example typed result.
- After each successful node, validate the typed result, atomically append finalized history, illuminate the deterministic transition, and activate the next node.
- Reveal only cross-node runtime values in `memory.md`, such as the document ID, employee name, employer business number, and pay-period end date.
- Reveal node outcomes, evidence, attempts, routes, and status in `node-history.json`, not in working memory.
- Keep raw SQLite checkpoints visually distinct from finalized history. Finalized history reconstructs the schedule; raw checkpoints detect interrupted attempts.

### Production message

Each agent works only inside one node. Code validates the result, selects the declared route, saves the record, and can safely resume the execution. The complete path remains available for audit and human review.

---

## Slide 6 — Benchmark portfolio and complexity

### Headline

**We tested AgentFlow from simple public workflows to a deep banking policy**

| Benchmark | Type | Policy complexity |
| --- | --- | --- |
| SOP-Bench Referral Abuse | Public | 6 sequential stages |
| τ²-bench Retail | Public | 5 nodes and 1 decision |
| τ²-bench Telecom | Public | 13 nodes and 2 decisions across 3 stages |
| Smart Dispute | Banking | 26 nodes, 9 decisions, and up to 15 steps |

### Graph gallery

#### Referral Abuse

![SOP-Bench Referral Abuse graph](assets/sop-bench-referral-abuse.png)

#### Retail

![Tau-bench Retail graph](assets/tau-bench-retail.png)

#### Telecom

![Tau-bench Telecom graph](assets/tau-bench-telecom.png)

#### Smart Dispute

![Smart Dispute graph](assets/smart_dispute.png)

---

## Slide 7 — Overall performance

### Headline

**AgentFlow improves both accuracy and repeated success, with the largest gains on deeper workflows**

**Pass¹:** Average task-success rate across individual runs.

**Pass³:** The same case succeeds in all three runs.

Each cell shows baseline → AgentFlow and the improvement in percentage points.

| Benchmark | Model | Accuracy, Pass¹ | Repeated success, Pass³ |
| --- | --- | ---: | ---: |
| Referral Abuse | GPT-5.6 Luna | 94.3% → 97.8% **(+3.5)** | 88.0% → 95.5% **(+7.5)** |
| Referral Abuse | Claude Haiku 4.5 | 90.7% → 96.0% **(+5.3)** | 79.0% → 88.5% **(+9.5)** |
| Referral Abuse | Claude Sonnet 5 | 99.7% → 99.5% **(-0.2)** | 99.0% → 99.0% **(0.0)** |
| Referral Abuse | DeepSeek V4 Flash | 98.2% → 99.0% **(+0.8)** | 95.5% → 97.0% **(+1.5)** |
| Retail | GPT-5.6 Luna | 55.8% → 68.3% **(+12.5)** | 37.5% → 60.0% **(+22.5)** |
| Retail | Claude Haiku 4.5 | 51.3% → 57.5% **(+6.3)** | 27.5% → 45.0% **(+17.5)** |
| Retail | Claude Sonnet 5 | 62.5% → 67.5% **(+5.0)** | 47.5% → 62.5% **(+15.0)** |
| Retail | DeepSeek V4 Flash | 37.5% → 52.5% **(+15.0)** | 10.0% → 35.0% **(+25.0)** |
| Telecom | GPT-5.6 Luna | 45.8% → 92.5% **(+46.7)** | 32.5% → 87.5% **(+55.0)** |
| Telecom | Claude Haiku 4.5 | 50.0% → 71.7% **(+21.7)** | 25.0% → 50.0% **(+25.0)** |
| Telecom | Claude Sonnet 5 | 80.0% → 91.7% **(+11.7)** | 70.0% → 80.0% **(+10.0)** |
| Telecom | DeepSeek V4 Flash | 70.0% → 81.7% **(+11.7)** | 45.0% → 52.5% **(+7.5)** |
| Smart Dispute | Claude Haiku 4.5 | 12.4% → 70.5% **(+58.1)** | 11.4% → 68.6% **(+57.2)** |
| Smart Dispute | Claude Sonnet 5 | 39.0% → 88.6% **(+49.6)** | 14.3% → 80.0% **(+65.7)** |

### Model coverage

The evaluation includes proprietary models and DeepSeek V4 Flash as an open-source model.

---

## Slide 8 — Performance as complexity grows

### Headline

**The value of AgentFlow increases as policies become deeper and more conditional**

### Workflow-level pattern

| Complexity | Workflow | Largest accuracy gain | Largest repeated-success gain |
| --- | --- | ---: | ---: |
| 6 sequential stages | Referral Abuse | +5.3 points | +9.5 points |
| 5 nodes, 1 decision | Retail | +15.0 points | +25.0 points |
| 13 nodes, 2 decisions | Telecom | +46.7 points | +55.0 points |
| 26 nodes, 9 decisions, up to 15 steps | Smart Dispute | +58.1 points | +65.7 points |

### Chain-length analysis

![Smart Dispute performance and error composition by execution-chain length](assets/smart_dispute_chain_length.png)

### Findings

- AgentFlow improves accuracy for both models at every chain-length group.
- Gains peak on medium chains at **+73.3 points** for Haiku and **+66.7 points** for Sonnet.
- Gains remain large on long chains at **+43.3 points** for Haiku and **+46.7 points** for Sonnet.
- On long chains, AgentFlow limits skipped or misordered policy steps to **6.7%** for Haiku and **3.3%** for Sonnet.

### Key message

Monolithic agents perform well on simple policies, but AgentFlow creates the largest advantage on long banking workflows where procedural control matters most.

---

## Slide 9 — Token and dollar cost

### Headline

**AgentFlow trades additional orchestration for higher reliability; cost depends strongly on the model and workflow**

### Representative end-to-end results

Dollar figures are estimated per case from the manuscript's average input and output tokens and public API list prices on August 28, 2026. They exclude cache discounts, tool charges, infrastructure, taxes, and negotiated enterprise pricing.

### Calculation

**Estimated cost per case = average input tokens × input rate + average output tokens × output rate.**

Example for the Telecom GPT-5.6 Luna baseline: 253.15K input tokens × $0.20 per million + 2.40K output tokens × $1.20 per million = **$0.0535**.

| Workflow and model | Total tokens per case, baseline → AgentFlow | Estimated dollars per case, baseline → AgentFlow | Accuracy, baseline → AgentFlow |
| --- | ---: | ---: | ---: |
| Telecom, GPT-5.6 Luna | 255.55K → 215.04K | **$0.0535 → $0.0486** | 45.8% → 92.5% |
| Telecom, Claude Haiku 4.5 | 257.67K → 1,183.89K | **$0.2692 → $1.2260** | 50.0% → 71.7% |
| Smart Dispute, Claude Haiku 4.5 | 72.34K → 82.58K | **$0.0868 → $0.0973** | 12.4% → 70.5% |
| Smart Dispute, Claude Sonnet 5 | 155.04K → 101.42K | **$0.3246 → $0.2400** | 39.0% → 88.6% |

### Right block: Telecom cost across models

| Model | Baseline cost per case | AgentFlow cost per case |
| --- | ---: | ---: |
| GPT-5.6 Luna | $0.0535 | $0.0486 |
| Claude Haiku 4.5 | $0.2692 | $1.2260 |
| Claude Sonnet 5 | $0.5847 | $0.8097 |
| DeepSeek V4 Flash | $0.0448–$0.0897 | $0.3027–$0.6054 |

Use one shared cost scale across both columns. DeepSeek is shown as an off-peak to peak range; the other models use one public list rate.

### Interpretation

- AgentFlow can reduce both tokens and dollars when localized context offsets orchestration, as seen with Telecom on Luna and Smart Dispute on Sonnet.
- Some model-workflow combinations cost materially more because multiple nodes, retries, structured outputs, evidence, and audit artifacts add work.
- The production metric should be **cost per successful case**, not token price alone.
- The next optimization target is fewer retries, more reliable structured output, better tool selection, and cache-aware policy context.

### Sources

- [GPT-5.6 Luna pricing](https://developers.openai.com/api/docs/models/gpt-5.6-luna)
- [Claude model pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- [DeepSeek V4 Flash pricing](https://api-docs.deepseek.com/quick_start/pricing/)

---

## Slide 10 — Current limitations and next improvements

### Headline

**AgentFlow controls the procedure; the next phase improves graph assurance and node execution**

| Current limitation | Next improvement |
| --- | --- |
| A generated graph can encode an incorrect interpretation | Strengthen source coverage, graph tests, policy-owner review, approval, and version control |
| A valid path can still contain an incorrect local judgment | Add node-level evaluation, confidence thresholds, and human escalation |
| Long chains still experience execution and terminal errors | Improve structured outputs, evidence retrieval, tool selection, retries, and terminal checks |
| Some configurations use materially more tokens | Optimize context reuse, caching, retry behavior, and model selection by node |
| Graph-authoring and maintenance effort are not yet measured | Track time to first graph, review effort, policy-change effort, and regression effort |
| End-to-end latency is not yet measured | Add P50 and P95 latency, node timing, retry count, tool calls, and human-review time |

### Key message

AgentFlow makes failures visible and local. Production readiness now depends on measuring and improving each visible failure point.

---

## Slide 11 — Vision

### Headline

**Policy becomes an executable, versioned, and governable enterprise asset**

### Near-term direction

1. Support Markdown and PDF policies with precise source references.
2. Provide graph generation, visualization, testing, review, versioning, and execution tools.
3. Add policy-change comparison, graph impact analysis, regression tests, and approval workflows.
4. Measure accuracy, repeated success, cost, latency, retries, tool calls, and human-review rate.
5. Package approved policies as versioned AgentFlow artifacts that can move through development, validation, and production.

### Target operating model

- Policy owners retain ownership and approval of the policy and graph.
- The development team provides the controlled platform and technical assurance tools.
- Every node remains linked to its source policy text.
- Every execution produces a reviewable path and evidence record.
- A policy change produces an explicit graph impact report before deployment.
- Teams can improve one failing node without rewriting the full workflow.
- Model choice can vary by node based on risk, difficulty, cost, and latency.

### Closing line

> **AgentFlow places probabilistic reasoning inside deterministic, policy-approved boundaries.**

---

## Appendix A — Full end-to-end token and cost table

Dollar estimates use the rate-card assumptions from Slide 9. DeepSeek values use the current off-peak price first and the peak price second. Values are estimates per attempted case, not recorded internal billing.

| Workflow | Model | Total tokens, baseline → AgentFlow | Estimated dollars, baseline → AgentFlow |
| --- | --- | ---: | ---: |
| Referral Abuse | GPT-5.6 Luna | 36.07K → 154.91K | $0.0079 → $0.0337 |
| Referral Abuse | Claude Haiku 4.5 | 11.47K → 97.91K | $0.0179 → $0.1619 |
| Referral Abuse | Claude Sonnet 5 | 15.85K → 74.22K | $0.0459 → $0.1784 |
| Referral Abuse | DeepSeek V4 Flash | 16.83K → 108.65K | $0.0049–$0.0098 → $0.0289–$0.0577 |
| Retail | GPT-5.6 Luna | 87.75K → 209.91K | $0.0197 → $0.0496 |
| Retail | Claude Haiku 4.5 | 132.62K → 314.73K | $0.1402 → $0.3290 |
| Retail | Claude Sonnet 5 | 148.38K → 219.89K | $0.3094 → $0.4655 |
| Retail | DeepSeek V4 Flash | 129.80K → 413.18K | $0.0297–$0.0594 → $0.0936–$0.1872 |
| Telecom | GPT-5.6 Luna | 255.55K → 215.04K | $0.0535 → $0.0486 |
| Telecom | Claude Haiku 4.5 | 257.67K → 1,183.89K | $0.2692 → $1.2260 |
| Telecom | Claude Sonnet 5 | 284.94K → 382.78K | $0.5847 → $0.8097 |
| Telecom | DeepSeek V4 Flash | 197.23K → 1,354.92K | $0.0448–$0.0897 → $0.3027–$0.6054 |
| Smart Dispute | Claude Haiku 4.5 | 72.34K → 82.58K | $0.0868 → $0.0973 |
| Smart Dispute | Claude Sonnet 5 | 155.04K → 101.42K | $0.3246 → $0.2400 |

---

## Appendix B — Visual asset inventory

| Asset | Use | Path |
| --- | --- | --- |
| Referral Abuse graph | Benchmark complexity | `docs/decks/agentflow/assets/sop-bench-referral-abuse.png` |
| Retail graph | Benchmark complexity | `docs/decks/agentflow/assets/tau-bench-retail.png` |
| Telecom graph | Benchmark complexity | `docs/decks/agentflow/assets/tau-bench-telecom.png` |
| Smart Dispute graph | Benchmark complexity | `docs/decks/agentflow/assets/smart_dispute.png` |
| Smart Dispute chain-length results | Performance versus complexity | `docs/decks/agentflow/assets/smart_dispute_chain_length.png` |

---

## Appendix C — Source and implementation notes

- Use `docs/manuscript/acl_latex.tex` as the source of truth for numerical results.
- Use **AgentFlow** for the internal project and presentation. Use **STAGE** only when referring to the paper title or external publication.
- Use **accuracy** as the main label for Pass¹ and define it as one-run task success.
- Use **repeated success** as the main label for Pass³ and define it as success in all three runs.
- Keep the ownership boundary visible: the development team provides the tools; policy and business owners own and approve the policy and graph.
- Do not claim that AgentFlow always reduces tokens or cost.
- Dollar figures are rate-card estimates. Confirm the evaluation provider, model version, caching, region, and enterprise rate before presenting them as actual spend.
- Keep the cost table paired with performance so additional cost is evaluated against improved completion.
- Build Slide 4 as an original dark-background animation showing policy segmentation, semantic units, node formation, graph assembly, governed execution, and the final review record. Do not use or trace the paper figure.
- The official workshop abbreviation is AABA4ET.
