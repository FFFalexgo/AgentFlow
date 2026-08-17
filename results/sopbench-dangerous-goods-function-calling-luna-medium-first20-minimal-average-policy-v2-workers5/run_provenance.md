# Run provenance

- Benchmark: `dangerous_goods`
- Tasks: IDs 0-19
- Agent: `LLMFunctionCallingSOPBenchAgent`
- Model: `gpt-5.6-luna`
- Reasoning effort: `medium`
- Workers: 5
- Policy variant: `minimal-average-policy-v2`

The only information added to SOP section 5.7 was:

```text
- Hazard Class A: 1.0 <= average score < 2.0
- Hazard Class B: 2.0 <= average score <= 3.0
- Hazard Class C: 3.0 < average score <= 4.0
- Hazard Class D: 4.0 < average score <= 5.0
```

No formula for calculating the average, hazard-score ranges, or special-case
instructions were added to section 5.7.
