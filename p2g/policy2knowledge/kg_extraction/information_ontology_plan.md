# Plan: Information Ontology Layer

Status: proposed (2026-11-09). Not implemented in the pipeline. A manual conversion
workflow and validator exist as the agent skill
[information-to-ontology](legacy/information-to-ontology/SKILL.md).

## 1. Objective and scope

`information.json` records domain knowledge as flat, source-grounded text, for example
"Line attributes: line ID, phone number, status, …". This plan adds a typed **ontology
layer** (`ontology.json`) derived from it, so the domain model can be:

- validated deterministically,
- stored in a graph database (Neo4j) or exported to RDF/OWL,
- linked to the extracted rules, so we can ask "which rules depend on `Line.status`?".

`information.json` stays unchanged and remains the evidence source. Every ontology
element must cite the information item and the specific source line it came from.

Out of scope: instructions to the agent. Anything the agent must *do* stays a rule in
`atomic-rules.json`.

## 2. Background

### Ontology components

| Component | Meaning | Telecom example |
| --- | --- | --- |
| Concept (class) | A kind of thing | `Customer`, `Line`, `Bill` |
| Class hierarchy | "Is a kind of" between concepts | `Charge`, `Fee`, `Credit` are kinds of `BillLineItem` |
| Relationship (object property) | Link between things | `Customer —HAS_LINE→ Line` |
| Attribute (datatype property) | Plain value on a thing | `Line.data_usage` (decimal, GB) |
| Domain / range | Which concept a property belongs to and what values it takes | `Line.status`: domain `Line`, range `LineStatus` |
| Cardinality | How many values are allowed and whether any are required | A `Line` has exactly one `Plan` |
| Enumeration | Closed list of allowed values | `LineStatus` = {Active, Suspended, Pending Activation, Closed} |
| Axiom / constraint | Statement that is always true about the domain | A suspended line has an overdue bill or an expired contract |
| Individual / fact | Concrete thing or value | Current time is 2025-02-25 12:08 EST |
| Annotation | Label, definition, synonyms, source, version | `rdfs:label`, `skos:definition`, `prov:wasDerivedFrom` |

Formally, the **TBox** is the model (concepts, properties, axioms), the **ABox** is the
data (individuals), and the **RBox** holds properties of properties (inverse,
transitive). This plan builds the TBox plus a small number of facts.

### Rule vs. axiom

| | Rule | Axiom |
| --- | --- | --- |
| Voice | Prescriptive: "you must / should…" | Descriptive: "it is always the case that…" |
| Example | "Send the user a payment request for the overdue bill." | "A suspended line has an overdue bill or an expired contract." |
| Used for | Driving what the agent does | Checking data, inferring facts, explaining state |

In formal OWL almost everything is called an axiom. Here the word is used narrowly, for
constraints beyond concept and property declarations; the schema section is named
`constraints` to avoid confusion.

### The three ontology-learning tasks (LLMs4OL)

1. **Term typing.** Which type does a term belong to? For example, "router" →
   `DeviceType`. Pitfall: the same word in different contexts, such as "Suspended" in
   both `AccountStatus` and `LineStatus`.
2. **Taxonomy discovery.** Is one type a subtype of another? For example, `Charge` is a
   `BillLineItem`. Pitfall: confusing "is a kind of" with "belongs to"; a `Line` is not
   a kind of `Customer`.
3. **Non-taxonomic relation extraction.** What other relationship links two types? For
   example, `Line —ON_PLAN→ Plan`. Pitfalls: invented relationships, inconsistent names
   (`hasLine` vs `ownsLine`), wrong direction.

These tasks do not produce cardinality, datatypes, units, constraints or provenance;
this plan adds steps for those.

Applied to the current output:

- **Term typing:** mostly done; list items are typed by the heading they sit under.
- **Taxonomy:** mostly missing; the policy rarely states hierarchies, so they must be
  modelled deliberately.
- **Relationships:** partly implied by ID fields ("plan ID", "line IDs") and by
  `defines` relations such as `I_L0035_01 → I_L0020_01`.

### Recent approaches

From memory, covering work up to about early 2025; verify before citing.

| Approach | Year | Key idea |
| --- | --- | --- |
| LLMs4OL (Babaei Giglou et al., ISWC) | 2023 | Split ontology learning into the three tasks above |
| Text2KGBench (Mihindukulasooriya et al.) | 2023 | Benchmark for ontology-guided fact extraction from text |
| OntoChat (Zhang et al.) | 2024 | LLM chat to write requirements and competency questions |
| Saeedizade & Blomqvist (ESWC) | 2024 | LLMs draft OWL from user stories and competency questions, with human review |
| Kommineni et al. (arXiv) | 2024 | Competency questions → ontology → knowledge graph, human-checked at each step |
| EDC: Extract–Define–Canonicalize (Zhang & Soh, EMNLP) | 2024 | Extract freely, define each relation type, then merge synonyms |
| Microsoft GraphRAG | 2024 | Graph built from text without a fixed schema; weak on precise structure |
| Neo4j LLM Graph Builder / LangChain `LLMGraphTransformer` | 2024 | Extraction restricted to allowed node and relationship types |
| AutoSchemaKG (details uncertain) | 2025 | Infers the schema while building the graph |

Common themes: start from competency questions; mix fixed-schema and free extraction;
the model proposes and a person reviews; reuse existing ontologies and design
patterns; validate deterministically.

## 3. Mapping information items to ontology elements

| Information pattern | Example | Ontology element |
| --- | --- | --- |
| `definition` listing parts ("X contains a, b, c") | `I_L0020_01`, `I_L0044_01`, `I_L0080_01` | One concept plus one property per listed part |
| `constant` / `definition` listing allowed values | `I_L0035_01`, `I_L0058_01`, `I_L0081_01` | Enumeration |
| `definition` stating a constraint | `I_L0121_01` | Constraint |
| `context` with a concrete value | `I_L0003_01` | Fact |
| `context` refining a property | `I_L0131_01` (data limit is per month) | Annotation on `Plan.data_limit` |
| `context` that is only a heading | `I_L0115_01`, `I_L0135_01` | `unmapped`, with a reason |
| `defines` relation, information → information | `I_L0035_01 → I_L0020_01` | Property range binding: `Customer.account_status` → `AccountStatus` |

Modelling decisions:

1. **ID fields become relationships.** "line IDs", "plan ID", "device ID" and "customer
   ID" (on Bill) become `Customer.lines`, `Line.plan`, `Line.device`, `Bill.customer`.
   A concept's own ID stays an identifier attribute.
2. **Nested parts become concepts.** `Address`, `PaymentMethod`, `BillingPeriod`,
   `BillLineItem` (with subtypes `Charge`, `Fee`, `Credit`).
3. **Read `original_line`, not `text`.** The `text` field drops detail; for example,
   "address (street, city, state, zip code)" became "address".

## 4. Output contract (`ontology.json`, draft 0.1)

Neo4j property values must be primitives or lists of primitives, so the schema avoids
nested objects on anything that becomes a node or relationship property.

```json
{
  "schema_version": "0.1",
  "namespace": "telecom",
  "source": {
    "policy": "telecom_main.md",
    "information_schema_version": "2.1",
    "run_id": "telecom_main_L1-139_relations"
  },
  "competency_questions": [
    {"cq_id": "CQ_01", "text": "Which lines are suspended and why?"},
    {"cq_id": "CQ_02", "text": "Which rules depend on Bill.status?"}
  ],
  "concepts": [
    {
      "concept_id": "telecom:Line",
      "label": "Line",
      "definition": "A phone line on a customer account.",
      "synonyms": [],
      "subclass_of": null,
      "evidence": [{"information_id": "I_L0044_01", "lines": [44]}]
    },
    {
      "concept_id": "telecom:Charge",
      "label": "Charge",
      "subclass_of": "telecom:BillLineItem",
      "evidence": [{"information_id": "I_L0080_01", "lines": [87]}]
    }
  ],
  "properties": [
    {
      "property_id": "telecom:Line.status",
      "domain": "telecom:Line",
      "kind": "attribute",
      "range_kind": "enum",
      "range_ref": "telecom:LineStatus",
      "cardinality": "one",
      "required": true,
      "unit": null,
      "evidence": [{"information_id": "I_L0044_01", "lines": [47]}]
    },
    {
      "property_id": "telecom:Line.data_usage",
      "domain": "telecom:Line",
      "kind": "attribute",
      "range_kind": "datatype",
      "range_ref": "decimal",
      "unit": "GB",
      "cardinality": "one",
      "required": true,
      "evidence": [{"information_id": "I_L0044_01", "lines": [50]}]
    },
    {
      "property_id": "telecom:Customer.lines",
      "domain": "telecom:Customer",
      "kind": "relationship",
      "relationship_type": "HAS_LINE",
      "inverse_of": null,
      "range_kind": "concept",
      "range_ref": "telecom:Line",
      "cardinality": "many",
      "required": true,
      "evidence": [{"information_id": "I_L0020_01", "lines": [30]}]
    }
  ],
  "enumerations": [
    {
      "enum_id": "telecom:LineStatus",
      "closed": true,
      "values": [
        {"value_id": "telecom:LineStatus.Active", "label": "Active"},
        {"value_id": "telecom:LineStatus.Suspended", "label": "Suspended"},
        {"value_id": "telecom:LineStatus.PendingActivation", "label": "Pending Activation"},
        {"value_id": "telecom:LineStatus.Closed", "label": "Closed"}
      ],
      "evidence": [{"information_id": "I_L0058_01", "lines": [58]}]
    }
  ],
  "constraints": [
    {
      "constraint_id": "AX_L0121_01",
      "type": "permitted_reasons",
      "about": "telecom:LineStatus.Suspended",
      "reasons": [
        {
          "reason_id": "AX_L0121_01.R1",
          "text": "Customer has a bill with status Overdue",
          "uses": ["telecom:Customer.bills", "telecom:Bill.status"],
          "condition_ids": []
        },
        {
          "reason_id": "AX_L0121_01.R2",
          "text": "Line contract end date is in the past",
          "uses": ["telecom:Line.contract_end_date"],
          "condition_ids": []
        }
      ],
      "evidence": [{"information_id": "I_L0121_01", "lines": [121, 122, 123]}]
    }
  ],
  "facts": [
    {
      "fact_id": "F_L0003_01",
      "predicate": "current_time",
      "value": "2025-02-25T12:08:00-05:00",
      "datatype": "datetime",
      "evidence": [{"information_id": "I_L0003_01", "lines": [3]}]
    }
  ],
  "rule_references": [
    {"rule_id": "R_L0105_01", "refers_to": ["telecom:Bill.status", "telecom:BillStatus.Overdue"]}
  ],
  "unmapped": [
    {"information_id": "I_L0115_01", "reason": "heading only"},
    {"information_id": "I_L0135_01", "reason": "heading only"}
  ]
}
```

Field rules:

- `range_kind` is `datatype`, `enum` or `concept`; `range_ref` is the datatype name or
  the referenced ID. Datatypes: `string`, `integer`, `decimal`, `boolean`, `date`,
  `datetime`, `year_month`.
- `kind` is `attribute` or `relationship`. Relationships require `relationship_type`.
  Declare only one direction of each relationship pair and set `inverse_of` on the
  other, so `Customer.bills` and `Bill.customer` do not produce duplicate edges.
- `cardinality` is `one` or `many`.
- IDs are namespaced (`telecom:…`) so several policies can share one database.
- `evidence.lines` cites the specific line for the element, not the whole item.
- An `evidence` entry cites either `{"information_id": …, "lines": […]}` or
  `{"rule_id": …, "lines": […]}`. Use a rule when the extractor kept a statement only
  in `atomic-rules.json` (for example a threshold or a table row) and no information
  item carries the line. The lines must appear in that rule's `original_line`. Rule
  evidence never counts toward covering an information item; those still need an
  information citation or an `unmapped` reason. A rule cited as evidence may also
  appear in `rule_references`.
- Constraint reasons should link to `C_*` conditions in `conditions.json` where one
  exists.
- `rule_references` connects `atomic-rules.json` to the ontology.

## 5. Storage mappings

### Neo4j

Two complementary uses:

**A. The ontology as a graph** (the model itself):

```
(:Concept)-[:HAS_PROPERTY]->(:Property)
(:Concept)-[:SUBCLASS_OF]->(:Concept)
(:Property)-[:RANGE]->(:Concept | :Enumeration)
(:Enumeration)-[:HAS_VALUE]->(:EnumValue)
(:Constraint)-[:ABOUT]->(:EnumValue | :Property)
(:Constraint)-[:HAS_REASON]->(:Reason)-[:USES]->(:Property)
(:Rule)-[:REFERS_TO]->(:Property | :EnumValue)
(any element)-[:DERIVED_FROM {lines: [...]}]->(:Information)
```

**B. The ontology as the blueprint for customer data:**

- concept → node label (`:Customer`, `:Line`),
- attribute → node property,
- relationship → relationship type (`(:Customer)-[:HAS_LINE]->(:Line)`),
- identifiers → uniqueness constraints; required attributes → existence constraints
  (Enterprise Edition),
- enumerations and cardinality are not enforced by Neo4j and must be checked in
  application code.

A small deterministic loader turns `ontology.json` into Cypher `MERGE` statements.

### RDF / OWL

| `ontology.json` | Standard term |
| --- | --- |
| concept | `owl:Class` |
| `subclass_of` | `rdfs:subClassOf` |
| attribute | `owl:DatatypeProperty` |
| relationship | `owl:ObjectProperty` |
| enumeration | `skos:ConceptScheme` with `skos:Concept` values |
| evidence | `prov:wasDerivedFrom` |

The Neo4j plugin neosemantics (n10s) can import OWL/RDF, so one RDF export can serve
both targets.

## 6. Pipeline

1. **Competency questions.** Write the questions the ontology must answer.
2. **Reuse check.** Look for existing terms in FIBO, schema.org, PROV-O and SKOS.
3. **Model proposes** concepts, properties, enumerations, constraints, facts and rule
   references, each with evidence, reading `original_line`.
4. **Deterministic validation** (section 7). At most one repair round, matching the
   existing extraction pipeline.
5. **Human review** of hierarchy, relationship names and constraints.
6. **Export** to Neo4j and/or RDF.

## 7. Validation

Deterministic checks:

- All IDs are unique and namespaced.
- Every `domain`, `range_ref`, `subclass_of`, `inverse_of`, `about`, `uses` and
  `refers_to` resolves to an existing element.
- Relationships have a `relationship_type`; attributes do not.
- No cycles in `subclass_of`.
- Every evidence line appears in the cited information item's or rule's `original_line`.
- Every information item is either cited by at least one element or listed in
  `unmapped` with a reason.
- Every `rule_id` exists in `atomic-rules.json`; every `condition_id` exists in
  `conditions.json`.
- Every competency question can be answered by a query over the output.

What code cannot check: whether a hierarchy or relationship name is semantically
right, and whether a constraint is truly descriptive rather than an instruction. These
need human review; OntoClean and the OOPS! pitfall catalogue are useful checklists.

## 8. Problems found in the current output

From `result/telecom_main_L1-139_relations/`:

- `I_L0081_01` says "Five bill status types" but lists six. An issue already points at
  this item.
- `I_L0081_01` has ID line 81, but its text comes from line 90.
- `text` loses detail present in `original_line` (the address sub-fields).
- [src/models.py](src/models.py) declares schema 2.2; this result reports 2.1.

## 9. Open decisions

- Export target: JSON only, or also Neo4j Cypher and/or RDF/Turtle.
- Placement: a new step inside `p2g/rule_extraction` writing `ontology.json`, or a
  separate tool.
- Whether `rule_references` is produced in this step or by extending rule extraction.
- Whether to reuse FIBO terms for banking policies.

## 10. Reading list

From memory; verify titles and venues before citing.

**Start here**

- Noy & McGuinness (2001), *Ontology Development 101: A Guide to Creating Your First
  Ontology*, Stanford KSL.
- Hogan et al. (2021), *Knowledge Graphs*, ACM Computing Surveys 54(4).

**Foundations**

- Gruber (1993), *A Translation Approach to Portable Ontology Specifications*.
- Guarino (1998), *Formal Ontology and Information Systems*, FOIS.
- Studer, Benjamins & Fensel (1998), *Knowledge Engineering: Principles and Methods*.

**Methodology**

- Grüninger & Fox (1995), *Methodology for the Design and Evaluation of Ontologies*
  (competency questions).
- Uschold & Grüninger (1996), *Ontologies: Principles, Methods and Applications*.
- Fernández-López, Gómez-Pérez & Juristo (1997), *METHONTOLOGY*.
- Suárez-Figueroa, Gómez-Pérez & Fernández-López (2012), *The NeOn Methodology for
  Ontology Engineering*.
- Gangemi & Presutti (2009), *Ontology Design Patterns*.

**Quality**

- Guarino & Welty (2002), *Evaluating Ontological Decisions with OntoClean*.
- Poveda-Villalón et al. (2014), *OOPS! (OntOlogy Pitfall Scanner!)*.

**Ontology learning from text**

- Hearst (1992), *Automatic Acquisition of Hyponyms from Large Text Corpora*, COLING.
- Maedche & Staab (2001), *Ontology Learning for the Semantic Web*.
- Buitelaar, Cimiano & Magnini (eds., 2005), *Ontology Learning from Text*.

**LLM-based**

- Babaei Giglou, D'Souza & Auer (2023), *LLMs4OL*, ISWC.
- Saeedizade & Blomqvist (2024), *Navigating Ontology Development with Large Language
  Models*, ESWC.
- Kommineni et al. (2024), *From Human Experts to Machines: An LLM Supported Approach
  to Ontology and Knowledge Graph Construction*.
- Pan et al. (2024), *Unifying Large Language Models and Knowledge Graphs: A Roadmap*,
  IEEE TKDE.

**Standards**

- W3C PROV-O, OWL 2 Primer, SKOS Reference.
- FIBO (EDM Council).
