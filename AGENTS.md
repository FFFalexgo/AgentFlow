# AGENTS.md

General instructions for AI coding agents in this repository. Merge these with any task-specific instructions.

Main language: Python 3. Primary areas: AI-agent research, policy-to-skill translation, typed graphs, data schemas, automation, and occasional HTML research decks.

---

## 1. Core Behavior

Do not assume silently.

Before implementing non-trivial changes:

- State important assumptions.
- Ask for clarification when ambiguity would materially change the result.
- Surface tradeoffs when multiple reasonable approaches exist.
- Prefer the simplest correct solution.
- Push back when a requested design is unnecessarily complex, fragile, unsafe, or hard to maintain.

If something important is unclear, stop and ask instead of inventing requirements.

## 2. Simplicity First

Write the least amount of code that clearly solves the problem.

Prefer:

- Simple functions and classes.
- Clear names.
- Explicit logic and data flow.
- Minimal dependencies.
- Minimal configuration.
- One obvious source of truth.
- Code that is easy to delete, test, and modify.

Avoid:

- Adding any hash unless asked.
- Over-design because of rare edge cases.
- Over-engineering.
- Abstract base classes unless clearly needed.
- Deep inheritance hierarchies.
- Premature optimization.
- Generic frameworks for one-off problems.
- Unrequested plugins or extension systems.
- Pass-through layers and wrappers that only rename another API.
- Excessive error handling for impossible or irrelevant cases.
- Flexibility for hypothetical future requirements.
- Clever one-liners that hide behavior.
- Do not introduce an abstraction for a single current use.
- Do not add provider, factory, wrapper, adapter, context, configuration, or dependency-injection types unless the task explicitly requires multiple current implementations.
- Do not add constructor parameters solely to make testing easier.
- Do not wrap a single standard-library call in a function unless the wrapper enforces meaningful domain behavior used in multiple places.
- Do not create a dataclass that only groups objects already owned by another object.

If the task can be solved clearly in 50 lines, do not write 200.

Before finalizing, ask:

> Can this be simpler?

If yes, simplify it.

Before each planning or coding operation, refresh yourself with the simplicity rules.

## 3. OOP Where It Helps

Use object-oriented design only when it improves clarity, state management, extensibility required by the current task, or testability.

Classes are appropriate for:

- Models with meaningful state.
- Services with clear responsibilities.
- Pipelines and data processors.
- Experiment runners.
- Training or evaluation workflows.
- Reusable abstractions with more than one real implementation or use.

Do not force OOP when a simple function is clearer.

Use OOP to clarify the code, not to decorate it.

## 4. Python Policy

- Use Python 3 only and follow the version declared by the project.
- Use the project virtual-environment interpreter at `.\.venv\Scripts\python.exe`.
- Use modern syntax and built-in generics such as `list[str]`, `dict[str, int]`, and `X | None`.
- Do not add `from __future__ import annotations` unless a concrete compatibility need requires it.
- Follow PEP 8 for Python code style and PEP 257 for docstring conventions.
- Use clear names, explicit returns, and small focused functions.
- Type public functions, methods, and meaningful module boundaries.
- Document public APIs and non-obvious helpers; keep simple docstrings to one line.
- For complex functions, explain behavior and side effects; include Google-style `Args`, `Returns`, and `Raises` where useful.
- Keep docstrings synchronized with implementation. Use inline comments to explain reasoning and constraints rather than restating the code.
- Prefer the standard library and existing dependencies before adding third-party packages.
- Do not install this project in editable mode (`pip install -e`). Install declared dependencies normally unless the user explicitly requests an editable install.
- Use Pydantic models, dataclasses, enums, protocols, or typed mappings when data crosses a package, provider, API, model, or persistence boundary.
- Avoid classes that only group stateless functions.
- Catch exceptions only to add context, translate boundary failures, retry safely, or clean up.
- Never hide failures with broad exception handling.
- Use `async` only for genuinely asynchronous I/O.
- Keep imports free of network calls, large data loads, and client initialization.

## 5. AI and Research Code

When writing AI engineering, evaluation, or data-processing code:

- Start with a clear research question or hypothesis.
- Keep experiments reproducible.
- Set random seeds when relevant.
- Separate data loading, preprocessing, execution, evaluation, and presentation.
- Avoid evaluation leakage and keep development examples separate from held-out evaluation data.
- Prefer a clear baseline before a complex agent or model workflow.
- Use deterministic code for parsing, validation, routing, and graph traversal.
- Use model judgment only where semantic interpretation is required.
- Define structured model outputs with Pydantic or JSON schemas and validate every response.
- Record consequential prompt, model, schema, parameter, dataset, and source versions.
- Log important quality, failure, latency, and cost metrics when relevant.
- Keep execution and evaluation logic clearly separated.
- Save generated results intentionally and with enough provenance to reproduce them.
- Avoid hidden global state.
- Do not hardcode local machine paths.
- Do not silently download large models or datasets.
- Do not fabricate results, benchmarks, metrics, citations, or datasets.
- Distinguish observation, interpretation, and recommendation.
- Report failed runs, uncertainty, conflicting evidence, and limitations.

## 6. Schemas, Data, and Typed Graphs

- Treat schemas as executable contracts.
- Keep schema definitions, examples, validators, and documentation synchronized.
- Prefer explicit, versioned schemas with stable identifiers and well-defined optional fields.
- Avoid untyped metadata bags at important boundaries.
- Validate data at ingestion and before persistence or publication.
- Preserve source fidelity, provenance, locators, versions, access times, transformations, and uncertainty when relevant.
- Never invent missing values or silently coerce ambiguous values.
- Make cleaning, normalization, deduplication, conflict resolution, and fallback rules explicit.
- Keep source data unchanged when practical and make derived data reproducible.
- Use stable node and edge identifiers.
- Validate node and edge types, endpoint existence, uniqueness, required attributes, reachability, and dependency input/output compatibility.
- Test acyclicity whenever the output contract requires a DAG.
- Model genuine iteration explicitly instead of disguising it as an invalid DAG.
- Make every material extracted node, edge, rule, or claim traceable to source evidence.
- Keep source text separate from interpretation.
- Preserve existing reviewed data or provide an explicit, tested migration path.

## 7. HTML Decks and Web Interfaces

When building HTML decks or small web interfaces:

- Keep the architecture simple.
- Separate presentation, domain logic, and data access.
- Keep data transformation outside presentation templates.
- Avoid unnecessary frameworks and state-management libraries.
- Prefer readable APIs over clever abstractions.
- Validate inputs and handle errors clearly.
- Generate tables and charts from validated data instead of copying numbers manually.
- Make one main claim per slide or section.
- Keep source notes, assumptions, versions, and uncertainty near the claims they support.
- Use semantic HTML, restrained CSS, minimal JavaScript, responsive layouts, readable typography, sufficient contrast, keyboard access, and meaningful alt text.
- Use local or pinned assets and avoid unnecessary runtime dependencies.
- Escape generated content.
- Do not expose secrets, credentials, tokens, private endpoints, private paths, or raw provider responses.
- Verify the result at relevant viewport sizes and in the intended export or print format.

## 8. Testing

Add or update tests for meaningful behavior changes.

Prefer simple, focused tests.

For Python:

- Use `pytest` when it is already configured, otherwise use the project’s existing test framework.
- Test public behavior rather than implementation details.
- Include relevant edge cases and failure states.
- Keep fixtures small.
- Keep unit tests deterministic and offline.
- Use stubs or fakes for providers and external services.
- Do not introduce or expand production injection boundaries solely to make tests easier; test through existing boundaries instead.
- Mark live-provider, model, integration, and expensive tests separately.
- Avoid slow tests unless they are explicitly needed.

Before completing a task, inspect the repository and run only the relevant checks that actually exist. Do not invent commands or add tools solely to validate a small change.

## 9. Surgical Changes

Touch only what is necessary.

When editing existing code:

- Do not rewrite unrelated code.
- Do not refactor unless requested or clearly required for the change.
- Match the existing style.
- Preserve public APIs unless the user requested a breaking change.
- Do not rename files, classes, or functions without a concrete need.
- Remove dead code introduced or made obsolete by the requested change.
- Mention unrelated issues instead of fixing them silently.
- Preserve user-authored work and unrelated local changes.

Every changed line should be explainable by the user’s request.

## 10. Security and Secrets

Never commit secrets.

Do not hardcode:

- API keys.
- Passwords.
- Tokens.
- Private endpoints.
- Cloud credentials.
- Database credentials.

Use environment variables or the project’s existing secret-management approach.

Do not print secrets in logs, prompts, errors, screenshots, decks, or generated output.

Do not add sample secrets that look real.

Validate and bound external inputs, filenames, paths, URLs, queries, payload sizes, and generated text.

Do not execute generated code or model-suggested commands without an explicit task requirement and an appropriate sandbox.

Preview the exact scope before expensive, durable, destructive, or externally visible actions.

## 11. Documentation

Update documentation when behavior, commands, configuration, schemas, or public APIs change.

Keep durable documentation under `docs/`.

Prefer concise documentation.

Good documentation explains:

- What the code does.
- How to run it.
- Important assumptions.
- Inputs and outputs.
- Known limitations.
