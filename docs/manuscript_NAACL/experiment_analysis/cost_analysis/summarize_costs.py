"""Rebuild the inference-cost record from saved experiment usage without API calls."""

import csv
import json
import re
import statistics
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[4]
RECORDS = ROOT / "docs/manuscript_NAACL/partial_data"
NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
MODELS = {
    "gpt-5.6-luna": "GPT-5.6 Luna",
    "claude-haiku-4.5": "Claude Haiku 4.5",
    "amazon-nova-2-lite": "Amazon Nova 2 Lite",
    "google-gemma 4-26B A4B": "Gemma 4 26B A4B",
    "claude-sonnet-5": "Claude Sonnet 5",
}
BENCHMARKS = {
    "referral_abuse_detection_v2": "Referral Abuse",
    "tau2-benchmark retail": "Retail",
    "tau2-benchmark telecom": "Telecom",
    "smart-dispute": "Smart Dispute",
    "paystub": "Paystub Fraud Detection",
}
FOLDERS = {"sop_bench": "Referral Abuse", "tau2_retail": "Retail", "tau2_telecom": "Telecom", "smart_dispute": "Smart Dispute"}
METHODS = {"baseline": "Baseline", "agentflow": "STAGE", "agentflow_full_policy": "Full-policy", "agentflow_llm_routing": "LLM-routing"}
RATES = {
    "GPT-5.6 Luna": (0.20, 1.20, 0.02, 0.25),
    "Claude Haiku 4.5": (1.00, 5.00, 0.10, 1.25),
    "Amazon Nova 2 Lite": (0.30, 2.50, 0.075, 0.00),
    "Claude Sonnet 5": (2.00, 10.00, 0.20, 2.50),
}
DISPUTE_NAMES = {"GPT-5.6 Luna": "GPT-5.6 Luna", "Haiku 4.5": "Claude Haiku 4.5", "Nova 2 Lite": "Amazon Nova 2 Lite", "Sonnet 5": "Claude Sonnet 5"}


def read_sheet(number: int) -> list[dict[str, str]]:
    """Read populated workbook rows without changing cached values or formatting."""
    with zipfile.ZipFile(RECORDS / "agentflow-v2.xlsx") as archive:
        strings = ET.fromstring(archive.read("xl/sharedStrings.xml"))
        shared = ["".join(item.itertext()) for item in strings]
        sheet = ET.fromstring(archive.read(f"xl/worksheets/sheet{number}.xml"))
    rows = []
    for row in sheet.findall(".//s:sheetData/s:row", NS):
        values = {}
        for cell in row.findall("s:c", NS):
            value = cell.find("s:v", NS)
            if value is not None:
                text = value.text
                values[re.sub(r"\d", "", cell.attrib["r"])] = shared[int(text)] if cell.get("t") == "s" else text
        if values.get("B") in MODELS:
            rows.append(values | {"row": row.attrib["r"]})
    return rows


def price_usage(model: str, incoming: float, outgoing: float, read: float, write: float) -> float:
    """Price disjoint token buckets using the saved USD-per-million rates."""
    ordinary = incoming - read - write
    assert ordinary >= -0.001, (model, incoming, read, write)
    rates = RATES[model]
    return (ordinary * rates[0] + outgoing * rates[1] + read * rates[2] + write * rates[3]) / 1_000_000


def duration(start: str, end: str) -> float:
    """Return elapsed seconds between recorded ISO timestamps."""
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


def main() -> None:
    """Calculate all workbook and ablation runs and write the Markdown record."""
    report = (RECORDS / "smart-dispute-results_2026-10-26.md").read_text(encoding="utf-8")
    calibration = {}
    for heading, body in re.findall(r"^## ([^\n]+)\n(.*?)(?=^## |\Z)", report, re.M | re.S):
        name = heading.replace(" with AgentFlow", "").replace(" baseline", "")
        if name not in DISPUTE_NAMES:
            continue
        model = DISPUTE_NAMES[name]
        method = "Baseline" if heading.endswith("baseline") else "STAGE"
        for line in body.splitlines():
            if not re.match(r"\| [123] \|", line):
                continue
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            run = int(cells[0])
            count = 49 if (model, method, run) == ("Amazon Nova 2 Lite", "Baseline", 3) else 50
            calibration[model, method, run] = (count, *[float(cell) * 1000 for cell in cells[-4:]])
    assert len(calibration) == 24
    ratios = {}
    for model in RATES:
        for method in ("Baseline", "STAGE"):
            rows = [calibration[model, method, run] for run in (1, 2, 3)]
            total_input = sum(row[0] * row[1] for row in rows)
            ratios[model, method] = (sum(row[0] * row[3] for row in rows) / total_input, sum(row[0] * row[4] for row in rows) / total_input)

    timing = defaultdict(list)
    with (ROOT / "docs/manuscript_NAACL/experiment_analysis/dependency_coverage/data/case_run_results.csv").open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["duration_seconds"]:
                key = (DISPUTE_NAMES[row["model"]], row["method"], int(row["run_index"]))
                timing[key].append(float(row["duration_seconds"]))

    runs = {}
    for row in read_sheet(1):
        model = MODELS[row["B"]]
        if model == "Gemma 4 26B A4B":
            continue
        benchmark = BENCHMARKS[row["A"]]
        method = "Baseline" if row["C"] == "Baseline" else "STAGE"
        for run, out_col, in_col in ((1, "K", "O"), (2, "L", "P"), (3, "M", "Q")):
            incoming, outgoing = float(row[in_col]) * 1000, float(row[out_col]) * 1000
            selected = int(row["D"])
            count = selected
            read_ratio, write_ratio = ratios[model, method]
            read, write = incoming * read_ratio, incoming * write_ratio
            basis = "Imputed cache"
            if benchmark == "Smart Dispute":
                count, saved_in, saved_out, read, write = calibration[model, method, run]
                assert abs(incoming - saved_in) < 0.001 and abs(outgoing - saved_out) < 0.001
                basis = "Recorded cache"
            cost = price_usage(model, incoming, outgoing, read, write)
            seconds = timing.get((model, method, run), []) if benchmark == "Smart Dispute" else []
            runs[benchmark, model, method, run] = {
                "selected": selected, "covered": count, "input": incoming * count, "output": outgoing * count,
                "read": read * count, "write": write * count, "cost": cost * count, "cost_case": cost,
                "basis": basis, "provider": "AWS rate estimate", "seconds": statistics.mean(seconds) if seconds else None,
                "timed": len(seconds) or None, "source": f"agentflow-v2.xlsx (Full Data row {row['row']}, {in_col}/{out_col})",
            }

    for category in ("gemma4 runs", "ablation"):
        for path in sorted((RECORDS / category).glob("*/*/summary.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            metrics = data["metrics"]
            usage = metrics["recorded_usage_by_role"]["agent"]
            settings = json.loads(path.with_name("run_settings.json").read_text(encoding="utf-8"))
            progress = json.loads(path.with_name("progress.json").read_text(encoding="utf-8"))
            model = "Gemma 4 26B A4B" if category == "gemma4 runs" else ("Claude Haiku 4.5" if "haiku" in data["model"] else "GPT-5.6 Luna")
            count = metrics["selected_cases"]
            incoming, outgoing = usage["input_tokens"], usage["output_tokens"]
            read = usage.get("cached_input_tokens")
            assert read is not None and 0 <= read <= incoming
            if "cost" in usage:
                cost, basis = usage["cost"], "Recorded charge"
            else:
                cost, basis = price_usage(model, incoming, outgoing, read, 0), "API-equivalent"
            case_seconds = []
            for job in progress["jobs"]:
                attempts = job["attempts"]
                if attempts and all(a.get("started_at") and a.get("finished_at") for a in attempts):
                    case_seconds.append(sum(duration(a["started_at"], a["finished_at"]) for a in attempts))
            key = (FOLDERS[data["benchmark"]], model, METHODS[data["arm"]], data["run"])
            runs[key] = {
                "selected": count, "covered": count, "input": incoming, "output": outgoing, "read": read, "write": None,
                "cost": cost, "cost_case": cost / count, "basis": basis, "provider": settings["provider"],
                "seconds": statistics.mean(case_seconds) if case_seconds else None, "timed": len(case_seconds) or None,
                "span": duration(progress["started_at"], progress["finished_at"]) / 60,
                "attempts": metrics["recorded_attempts"], "requests": usage["requests"],
                "missing": usage.get("requests_without_usage", usage["requests"] - usage["requests_with_usage"]),
                "request_errors": usage["error_requests"], "execution_failures": metrics["execution_failures"],
                "reasoning": usage.get("reasoning_tokens"), "workers": settings["workers"],
                "source": path.relative_to(RECORDS).as_posix(),
            }
    assert len(runs) == 162
    order = lambda key: (list(BENCHMARKS.values()).index(key[0]), list(MODELS.values()).index(key[1]), list(METHODS.values()).index(key[2]), key[3])
    runs = dict(sorted(runs.items(), key=lambda item: order(item[0])))
    groups = defaultdict(list)
    for key, value in runs.items():
        assert value["cost"] >= 0 and value["input"] >= value["read"]
        groups[key[:3]].append(value)
    assert len(groups) == 54 and all(len(values) == 3 for values in groups.values())

    lines = [
        "**Inference costs and available run statistics**", "",
        "Updated 2026-10-30 from the corrected Paystub workbook, Smart Dispute cache report, and relocated compact Gemma and ablation records. This covers 162 runs in 54 configurations. Sonnet 5 workbook results and LLM-routing ablations are retained here even where they were absent from the old manuscript token table. Costs are USD and include agent inference only.", "",
        "**Pricing and calculation basis**", "",
        "AWS estimates use the Global cross-Region Standard rates documented on 2026-10-20 in [the Smart Dispute report](smart-dispute-results_2026-10-26.md). These historical rates are preserved rather than replaced with today's lowest advertised provider price. Rates below are USD per million tokens.", "",
        "| Model | Ordinary input | Output | Cache read | Cache write |", "|---|---:|---:|---:|---:|",
    ]
    for model, rates in RATES.items():
        lines.append(f"| {model} | " + " | ".join(f"{value:g}" for value in rates) + " |")
    lines += ["", "Sources: [AWS Bedrock pricing](https://aws.amazon.com/bedrock/pricing/), [AWS prompt caching](https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.html), [OpenRouter Gemma 4 pricing](https://openrouter.ai/google/gemma-4-26b-a4b-it), [OpenRouter usage accounting](https://openrouter.ai/docs/cookbook/administration/usage-accounting), and [OpenAI Luna pricing](https://openai.com/index/advancing-the-price-performance-frontier-with-gpt-5-6/).", "",
        "Recorded OpenRouter agent charges are used directly for Gemma and Haiku ablations. Gemma baseline runs used Google Vertex Global and STAGE runs used Cloudflare. Their recorded charges preserve the actual routing prices. Luna ablations ran through Codex and have no monetary charge field, so their cost is an API-equivalent estimate using $0.20 input, $1.20 output, and $0.02 cached input per million tokens. No separate cache-write fee is imputed to these Codex records.", "",
        "For other runs, ordinary input, output, cache read, and cache write are priced separately. Cache tokens are subsets of input and are not counted twice. Smart Dispute supplies recorded cache buckets. For missing cache data, its pooled cache-read and cache-write shares are transferred to the same model and method. Nova cache-write tokens use the documented zero rate. Mean cost per case is the equally weighted mean of the three run-specific per-case costs.", "",
        "Workbook totals are reconstructed from rounded per-case input/output means multiplied by the selected case count. The known exception is Smart Dispute Nova baseline run 3, where only 49 final case records exist. Smart Dispute costs describe selected final attempts and exclude superseded attempts. Compact Gemma totals include retained scheduled retries, while compact ablation totals exclude archived or replaced outcomes. Missing request usage remains unmeasured and is not extrapolated. These are costs of the available records, not a complete account invoice. Simulator, judge, preflight, taxes, and infrastructure charges are excluded.", "",
        "**Smart Dispute cache shares used for estimation**", "", "Shares pool recorded tokens across the three runs, weighted by available case counts. They are assumptions for other workflows, not observed cache-hit rates for those workflows.", "",
        "| Model | Method | Cache read / input | Cache write / input |", "|---|---|---:|---:|",
    ]
    for (model, method), (read, write) in ratios.items():
        lines.append(f"| {model} | {method} | {read:.4%} | {write:.4%} |")
    lines += ["", "**Three-run summary**", "", "| Benchmark | Model | Method | Mean USD/case | SD across runs | Total recorded/estimated USD |", "|---|---|---|---:|---:|---:|"]
    for key, values in groups.items():
        costs = [value["cost_case"] for value in values]
        lines.append("| " + " | ".join(key) + f" | {statistics.mean(costs):.6f} | {statistics.stdev(costs):.6f} | {sum(value['cost'] for value in values):.6f} |")
    lines += ["", "**Per-run usage and cost**", "", "All token columns below are run totals in thousands, not per-case means. N is the number of cases represented by the token totals. A dash means the field is unavailable or not separately reported. Recorded charge means a provider cost field. Recorded cache and imputed cache are usage-based AWS estimates. API-equivalent is an estimate for Codex usage, not a subscription charge."]
    for benchmark in BENCHMARKS.values():
        lines += ["", f"**{benchmark}**", "", "| Model | Method | Run | N | Input K | Output K | Cache read K | Cache write K | USD total | USD/case | Basis |", "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
        for (bench, model, method, run), value in runs.items():
            if bench != benchmark:
                continue
            tokens = " | ".join("—" if value[field] is None else f"{value[field] / 1000:.3f}" for field in ("input", "output", "read", "write"))
            lines.append(f"| {model} | {method} | {run} | {value['covered']} | {tokens} | {value['cost']:.6f} | {value['cost_case']:.6f} | {value['basis']} |")
    lines += ["", "**Available timing and request statistics**", "", "Mean seconds/case for Smart Dispute controls comes from selected-final-result durations in [case_run_results.csv](../experiment_analysis/dependency_coverage/data/case_run_results.csv). For compact runs it sums recorded attempt durations within each case, then averages across cases. Span is the first-to-last recorded run timestamp and can include idle gaps or continuations. It is not normalized for concurrency. Unknown timings are left unavailable rather than inferred from token counts. Sonnet's original report gives only aggregate mean seconds/case here, 179.52 for STAGE and 72.53 for baseline.", "", "| Benchmark | Model | Method | Run | Mean s/case | Timed cases | Span min | Workers | Attempts | Requests | Missing usage | Request errors | Execution failures | Reasoning tokens K |", "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for key, value in runs.items():
        if value["seconds"] is None and "requests" not in value:
            continue
        cells = []
        for field in ("seconds", "timed", "span", "workers", "attempts", "requests", "missing", "request_errors", "execution_failures", "reasoning"):
            number = value.get(field)
            cells.append("—" if number is None else (f"{number / 1000:.3f}" if field == "reasoning" else f"{number:.2f}" if field in ("seconds", "span") else str(number)))
        lines.append("| " + " | ".join(map(str, key)) + " | " + " | ".join(cells) + " |")
    lines += ["", "**Source map and reproduction**", "", "The main workbook's Full Data sheet supplies baseline and STAGE aggregates. Its ablation sheet contains inconsistent duplicate control token cells, so those duplicates are not used. All ablation usage comes from the compact JSON summaries. Source data is unchanged. Reasoning tokens, where reported above, are already included in output tokens.", "", "| Benchmark | Model | Method | Run | Usage source |", "|---|---|---|---:|---|"]
    for key, value in runs.items():
        source = value["source"]
        link = f"[{source}]({source.replace(' ', '%20')})" if source.endswith(".json") else f"[Workbook](agentflow-v2.xlsx), {source.split('(', 1)[1].rstrip(')')}"
        lines.append("| " + " | ".join(map(str, key)) + f" | {link} |")
    lines += ["", "Reproduce from the repository root with `.\\.venv\\Scripts\\python.exe docs/manuscript_NAACL/experiment_analysis/cost_analysis/summarize_costs.py`. The script reads saved files only and does not call providers or modify the manuscript or workbook.", ""]
    output = RECORDS / "inference-costs_2026-10-29.md"
    output.write_text("\n".join(lines), encoding="utf-8")
    for (benchmark, model, method), values in groups.items():
        if model != "Claude Sonnet 5":
            print(benchmark, model, method, f"{statistics.mean(v['cost_case'] for v in values):.6f}", sep=" | ")
    print(f"Wrote {output.relative_to(ROOT)} with {len(runs)} runs.")


if __name__ == "__main__":
    main()
