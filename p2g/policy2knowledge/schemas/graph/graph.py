"""LadybugDB graph schema: node and relationship tables with their properties and endpoints.

Static declarations only; connecting, loading and querying live in graph_db.
"""

NODE_TABLES = [
    "CREATE NODE TABLE Run(run_id STRING PRIMARY KEY, schema_version STRING, policy STRING, "
    "policy_sha256 STRING, model STRING, code_version STRING, ontology_namespace STRING)",
    "CREATE NODE TABLE Rule(rule_id STRING PRIMARY KEY, actor STRING, modality STRING, action STRING, "
    "condition_json STRING, branch STRING, source_lines INT64[], source_text STRING)",
    "CREATE NODE TABLE Condition(condition_id STRING PRIMARY KEY, subject STRING, operator STRING, value_json STRING, "
    "typed_value_json STRING, quantifier STRING, period STRING)",
    "CREATE NODE TABLE Information(information_id STRING PRIMARY KEY, kind STRING, text STRING, "
    "source_lines INT64[], source_text STRING, unmapped_reason STRING)",
    "CREATE NODE TABLE Issue(issue_id STRING PRIMARY KEY, kind STRING, description STRING, "
    "source_lines INT64[], source_text STRING)",
    "CREATE NODE TABLE ParallelGroup(relation_id STRING PRIMARY KEY, source_lines INT64[], source_text STRING)",
    "CREATE NODE TABLE Concept(concept_id STRING PRIMARY KEY, label STRING, definition STRING, synonyms STRING[])",
    "CREATE NODE TABLE Property(property_id STRING PRIMARY KEY, label STRING, kind STRING, range_kind STRING, "
    "range_ref STRING, cardinality STRING, required BOOLEAN, unit STRING, definition STRING, relationship_type STRING)",
    "CREATE NODE TABLE Enumeration(enum_id STRING PRIMARY KEY, closed BOOLEAN)",
    "CREATE NODE TABLE EnumValue(value_id STRING PRIMARY KEY, label STRING)",
    "CREATE NODE TABLE Constraint(constraint_id STRING PRIMARY KEY, type STRING)",
    "CREATE NODE TABLE Reason(reason_id STRING PRIMARY KEY, text STRING)",
    "CREATE NODE TABLE Fact(fact_id STRING PRIMARY KEY, predicate STRING, value STRING, datatype STRING)",
    "CREATE NODE TABLE CompetencyQuestion(cq_id STRING PRIMARY KEY, text STRING)",
    "CREATE NODE TABLE Entity(entity_id STRING PRIMARY KEY, label STRING, kind STRING, type_hint STRING, "
    "aliases STRING[])",
    "CREATE NODE TABLE Event(event_id STRING PRIMARY KEY, predicate STRING, source_text STRING, negated BOOLEAN, "
    "temporal STRING)",
    "CREATE NODE TABLE Claim(claim_id STRING PRIMARY KEY, claim_type STRING, predicate STRING, "
    "source_predicate STRING, condition_status STRING, condition_json STRING, period STRING)",
    "CREATE NODE TABLE Calculation(calculation_id STRING PRIMARY KEY, outcome STRING, expression_json STRING, "
    "unit STRING, rounding STRING, period STRING, condition_json STRING)",
    "CREATE NODE TABLE SemanticBundle(bundle_id STRING PRIMARY KEY, kind STRING, operator STRING, count INT64, "
    "label STRING)",
    "CREATE NODE TABLE Scope(scope_id STRING PRIMARY KEY, kind STRING, label STRING, value STRING)",
    "CREATE NODE TABLE Literal(literal_id STRING PRIMARY KEY, kind STRING, value_json STRING, unit STRING)",
    "CREATE NODE TABLE Evidence(evidence_id STRING PRIMARY KEY, line INT64, mention STRING, span_start INT64, "
    "span_end INT64, unresolved BOOLEAN, heading STRING, table_row INT64, table_column INT64, list_item INT64, "
    "unit_id STRING)",
]

REL_TABLES = [
    "CREATE REL TABLE USES_CONDITION(FROM Rule TO Condition)",
    "CREATE REL TABLE PRECEDES(FROM Rule TO Rule, relation_id STRING, type STRING, via_condition STRING, "
    "branch STRING, source_lines INT64[])",
    "CREATE REL TABLE IN_GROUP(FROM Rule TO ParallelGroup)",
    "CREATE REL TABLE INFORMS(FROM Information TO Rule, FROM Information TO Information, relation_id STRING, "
    "type STRING, source_lines INT64[])",
    "CREATE REL TABLE CONCERNS(FROM Issue TO Rule, FROM Issue TO Information, FROM Issue TO Issue, "
    "FROM Issue TO Claim, FROM Issue TO Calculation, FROM Issue TO SemanticBundle, FROM Issue TO Entity, "
    "FROM Issue TO Scope)",
    "CREATE REL TABLE HAS_EVENT(FROM Rule TO Event)",
    "CREATE REL TABLE HAS_PARTICIPANT(FROM Event TO Entity, FROM Event TO Literal, role STRING, attribute STRING, "
    "qualifiers STRING[])",
    "CREATE REL TABLE HAS_SUBJECT(FROM Claim TO Entity, FROM Claim TO Literal, attribute STRING)",
    "CREATE REL TABLE HAS_OBJECT(FROM Claim TO Entity, FROM Claim TO Literal, attribute STRING)",
    "CREATE REL TABLE HAS_OUTPUT(FROM Calculation TO Entity, attribute STRING)",
    "CREATE REL TABLE HAS_INPUT(FROM Calculation TO Entity, attribute STRING)",
    "CREATE REL TABLE HAS_CLAIM(FROM Information TO Claim)",
    "CREATE REL TABLE HAS_CALCULATION(FROM Information TO Calculation)",
    "CREATE REL TABLE HAS_CONDITION(FROM Claim TO Condition, FROM Calculation TO Condition, "
    "FROM SemanticBundle TO Condition)",
    "CREATE REL TABLE CONDITION_REFERS(FROM Condition TO Entity, FROM Condition TO Literal, side STRING, "
    "attribute STRING)",
    "CREATE REL TABLE HAS_ALTERNATIVE(FROM SemanticBundle TO Rule, FROM SemanticBundle TO Claim, "
    "FROM SemanticBundle TO SemanticBundle, position INT64)",
    "CREATE REL TABLE HAS_EXCEPTION(FROM SemanticBundle TO Rule, FROM SemanticBundle TO Claim, "
    "FROM SemanticBundle TO SemanticBundle, position INT64)",
    "CREATE REL TABLE HAS_MEMBER(FROM SemanticBundle TO Rule, FROM SemanticBundle TO Claim, "
    "FROM SemanticBundle TO SemanticBundle, position INT64)",
    "CREATE REL TABLE APPLIES_TO(FROM SemanticBundle TO Rule, FROM SemanticBundle TO Claim, "
    "FROM SemanticBundle TO SemanticBundle)",
    "CREATE REL TABLE IN_SCOPE(FROM Rule TO Scope, FROM Claim TO Scope, FROM Calculation TO Scope, "
    "FROM Entity TO Scope, FROM SemanticBundle TO Scope, FROM Condition TO Scope, FROM Scope TO Scope)",
    "CREATE REL TABLE RANGES_OVER(FROM Entity TO Entity)",
    "CREATE REL TABLE SCOPES_ENTITY(FROM Scope TO Entity)",
    "CREATE REL TABLE DECLARES(FROM Scope TO Entity)",
    "CREATE REL TABLE SUBCLASS_OF(FROM Concept TO Concept)",
    "CREATE REL TABLE HAS_PROPERTY(FROM Concept TO Property)",
    "CREATE REL TABLE HAS_RANGE(FROM Property TO Concept, FROM Property TO Enumeration)",
    "CREATE REL TABLE INVERSE_OF(FROM Property TO Property)",
    "CREATE REL TABLE HAS_VALUE(FROM Enumeration TO EnumValue)",
    "CREATE REL TABLE ABOUT(FROM Constraint TO Concept, FROM Constraint TO Property, "
    "FROM Constraint TO Enumeration, FROM Constraint TO EnumValue)",
    "CREATE REL TABLE HAS_REASON(FROM Constraint TO Reason)",
    "CREATE REL TABLE REASON_USES(FROM Reason TO Property)",
    "CREATE REL TABLE REASON_CONDITION(FROM Reason TO Condition)",
    "CREATE REL TABLE REFERS_TO(FROM Rule TO Concept, FROM Rule TO Property, FROM Rule TO Enumeration, "
    "FROM Rule TO EnumValue)",
    "CREATE REL TABLE EVIDENCED_BY(FROM Concept TO Information, FROM Property TO Information, "
    "FROM Enumeration TO Information, FROM Constraint TO Information, FROM Fact TO Information, "
    "FROM Concept TO Rule, FROM Property TO Rule, FROM Enumeration TO Rule, FROM Constraint TO Rule, "
    "FROM Fact TO Rule, FROM Entity TO Evidence, FROM Scope TO Evidence, FROM Condition TO Evidence, "
    "FROM Event TO Evidence, FROM Claim TO Evidence, FROM Calculation TO Evidence, "
    "FROM SemanticBundle TO Evidence, source_lines INT64[], role STRING)",
]

# Node tables first: relationship tables reference them.
SCHEMA = [*NODE_TABLES, *REL_TABLES]
