# Runtime Memory

## Metadata

- Memory format: 1.0.0
- Execution ID: <execution_id>
- Graph ID: cce0001

## Predefined variables

### `caller_type`

Definition: Caller relationship to the account reported by the customer-context tool.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `caller_authenticated`

Definition: Whether the customer-context evidence says the caller is authenticated.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `jurisdiction`

Definition: Customer jurisdiction and product segment reported by account context.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `card_network`

Definition: Card network reported by account context.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `card_product`

Definition: Card product reported by account context.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `card_last_four`

Definition: Last four digits of the relevant card; not the complete card number.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `processing_system`

Definition: Account processing system, TSYS or NCCS.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `merchant_credit_found`

Definition: Whether the account review found a merchant credit.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `merchant_credit_resolved`

Definition: Whether the merchant credit resolved the disputed situation.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `transaction_recognition_status`

Definition: Explicit customer recognition of the selected transaction: recognized, unrecognized, or not_specifically_mentioned. Recognition alone does not establish authorization.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `credential_on_file`

Definition: Whether the selected transaction used a stored payment credential.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `mcc_code`

Definition: Merchant category code for the selected transaction.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `mcc_description`

Definition: Merchant category description for the selected transaction.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `transaction_id`

Definition: Opaque tool-returned identifier of the selected transaction.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `transaction_merchant`

Definition: Merchant name of the selected transaction.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `transaction_amount`

Definition: Amount of the selected transaction in its reported currency; the current fixtures use CAD.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `transaction_date`

Definition: Date of the selected transaction as reported by transaction evidence.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `transaction_status`

Definition: Status of the selected transaction reported by the backend.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `transaction_system`

Definition: Processing system of the selected transaction, TSYS or NCCS.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `transaction_type`

Definition: Policy-relevant type of the selected transaction.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `recurring_transaction`

Definition: Whether the selected transaction is recurring.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `dispute_classification`

Definition: Supported classification of the selected dispute, fraud or non_fraud.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `chargeback_reason_code`

Definition: Reason code established by the reference lookup, or null when no code applies.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `supporting_documentation_required`

Definition: Whether the applicable chargeback rule requires supporting documentation.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `days_remaining`

Definition: Calendar days remaining in the dispute timeframe, calculated using the reference evaluation date.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `best_contact_phone_last_four`

Definition: Exactly four final digits of the best contact number confirmed by the customer, copied from phone_last_four in the contact-recording tool response. This is a suffix, not a complete phone number.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `claim_number`

Definition: Identifier of the created claim, called claim_reference by the tool response.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `claim_system`

Definition: Processing system of the created claim, called system by the tool response.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `dispute_resolution_form_required`

Definition: Whether the applicable reference rule requires a dispute-resolution form.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `document_type`

Definition: Applicable dispute form document type, or null when no form applies.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `form_id`

Definition: Applicable dispute form identifier, or null when no form applies.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `customer_must_sign`

Definition: Whether the applicable form requires the customer signature.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `allowed_delivery_methods`

Definition: Delivery methods permitted by the applicable form reference rule.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `completed_form_return_channel`

Definition: Return channel specified by the applicable form reference rule.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `delivery_method`

Definition: Customer-confirmed delivery method, email or mail; called method by the delivery-selection tool response.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `opened`

Definition: Whether the applicable form-opening operation completed successfully.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `form_fields_completed`

Definition: Names of form fields reported completed by the current form-preparation node.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `customer_form_instructions_provided`

Definition: Whether the current node reports providing the applicable form instructions to the customer.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

### `confirmed_email`

Definition: Exact email address explicitly confirmed by the customer for delivery of the dispute form; null when mail delivery was selected. Not an inferred address or a private backend value.

Scope: Execution; the current dispute and selected transaction

Value:

Unknown

## Agent working memory
