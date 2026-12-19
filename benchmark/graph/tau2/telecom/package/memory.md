# Runtime Memory

## Metadata

- Memory format: 1.0.0
- Execution ID: <execution_id>
- Graph ID: telecom_policy

## Predefined variables

### `customer_id`

Definition: Verified customer ID when a customer lookup applies.

Scope: The current telecom support execution

Scope kind: Execution

Type: str

Value:

### `phone_number`

Definition: User-provided or verified phone number for the target line when a line action applies.

Scope: The current telecom support execution

Scope kind: Execution

Type: str

Value:

### `requested_service`

Definition: The user's requested telecom service or reported technical symptom.

Scope: The current telecom support execution

Scope kind: Execution

Type: str

Value:

### `max_refuel_gb`

Definition: Maximum data amount that may be refueled, in GB.

Scope: The current telecom support execution

Scope kind: Execution

Type: int

Value:

2

### `transfer_message`

Definition: Exact message sent after transfer_to_human_agents succeeds in a separate turn.

Scope: The current telecom support execution

Scope kind: Execution

Type: str

Value:

YOU ARE BEING TRANSFERRED TO A HUMAN AGENT. PLEASE HOLD ON.

## Agent working memory
