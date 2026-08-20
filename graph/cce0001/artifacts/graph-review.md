# Graph Review: cce0001

- Graph version: 1.0.0
- Nodes: 65 (26 terminal nodes)
- Segments: 10
- Entry nodes: step_1

> Human review adjustment: split only at numbered policy steps or decisions that change route, action, or terminal outcome. Straight-through guidance is merged into its owning step or gateway.

## Routes

```mermaid
graph TD
    step_1{"Authenticate Caller and Determine Caller Type"}
    step_2{"Review Account for Merchant Credits"}
    step_3{"Review and Identify the Transaction"}
    step_4{"Determine Whether the Transaction Can Be Disputed"}
    step_5{"Classify Fraud or Non-Fraud"}
    step_6["Advise Customer and Block Fraud Card"]
    writeoff_decision{"Determine Non-Fraud Write-off Handling"}
    tsys_writeoff["Complete TSYS Smart Disputes Write-off"]
    tsys_missing_writeoff["Refer Missing TSYS Transaction to Misc. Write-Off"]
    debit_mastercard_writeoff["Complete Debit Mastercard Write-off"]
    nccs_writeoff["Complete NCCS Credit Adjustment Write-off"]
    nccs_writeoff_step_17["Provide Mandatory Disclosure — NCCS Write-off"]
    nccs_writeoff_step_18["Memo Account — NCCS Write-off"]
    fraud_step_7{"Determine Chargeback Reason Code — Fraud"}
    fraud_step_8{"Determine Dispute Timeframe — Fraud"}
    fraud_step_9["Obtain Best Contact Phone Number — Fraud"]
    fraud_step_10["Create Claim Based on System — Fraud"]
    fraud_step_11{"Determine Whether a Dispute Resolution Form Is Required — Fraud"}
    fraud_step_12{"Determine Form Delivery Method — Fraud"}
    fraud_step_13["Open Applicable Dispute Resolution eForm — Fraud"]
    fraud_step_14["Fill Dispute Resolution eForm Fields — Fraud"]
    fraud_step_15["Save and Email Dispute Resolution eForm — Fraud"]
    fraud_step_16_direct["Tell Customer About Dispute Resolution Form — Fraud, No Email Path"]
    fraud_step_17_direct["Provide Mandatory Disclosure — Fraud, No Email Path"]
    fraud_step_18_direct["Memo Account — Fraud, No Email Path"]
    fraud_step_16_mail["Tell Customer About Dispute Resolution Form — Fraud, Mail Path"]
    fraud_step_17_mail["Provide Mandatory Disclosure — Fraud, Mail Path"]
    fraud_step_18_mail["Memo Account — Fraud, Mail Path"]
    fraud_step_16_email["Tell Customer About Dispute Resolution Form — Fraud, Email Path"]
    fraud_step_17_email["Provide Mandatory Disclosure — Fraud, Email Path"]
    fraud_step_18_email["Memo Account — Fraud, Email Path"]
    nonfraud_step_7{"Determine Chargeback Reason Code — Non-Fraud"}
    nonfraud_step_8{"Determine Dispute Timeframe — Non-Fraud"}
    nonfraud_step_9["Obtain Best Contact Phone Number — Non-Fraud"]
    nonfraud_step_10["Create Claim Based on System — Non-Fraud"]
    nonfraud_step_11{"Determine Whether a Dispute Resolution Form Is Required — Non-Fraud"}
    nonfraud_step_12{"Determine Form Delivery Method — Non-Fraud"}
    nonfraud_step_13["Open Applicable Dispute Resolution eForm — Non-Fraud"]
    nonfraud_step_14["Fill Dispute Resolution eForm Fields — Non-Fraud"]
    nonfraud_step_15["Save and Email Dispute Resolution eForm — Non-Fraud"]
    nonfraud_step_16_direct["Tell Customer About Dispute Resolution Form — Non-Fraud, No Email Path"]
    nonfraud_step_17_direct["Provide Mandatory Disclosure — Non-Fraud, No Email Path"]
    nonfraud_step_18_direct["Memo Account — Non-Fraud, No Email Path"]
    nonfraud_step_16_mail["Tell Customer About Dispute Resolution Form — Non-Fraud, Mail Path"]
    nonfraud_step_17_mail["Provide Mandatory Disclosure — Non-Fraud, Mail Path"]
    nonfraud_step_18_mail["Memo Account — Non-Fraud, Mail Path"]
    nonfraud_step_16_email["Tell Customer About Dispute Resolution Form — Non-Fraud, Email Path"]
    nonfraud_step_17_email["Provide Mandatory Disclosure — Non-Fraud, Email Path"]
    nonfraud_step_18_email["Memo Account — Non-Fraud, Email Path"]
    step4_bmo_life_action["Refer BMO Life Charge"]
    step4_aimia_action["Refer AIMIA Charge"]
    step4_dh_action["End D&H Charge Request"]
    step4_paysmart_fee_action["Explain PaySmart Restriction"]
    step4_onguard_action["Refer OnGuard Charge"]
    step4_cash_advance_partial_action["Refer Partial or Missing Cash Advance"]
    step4_card_to_bank_transfer_action["Transfer Card-to-Bank Transaction"]
    step4_identity_check_recognized_action["Close Recognized Identity Check Transaction"]
    step4_identity_check_account_takeover_action["Transfer Identity Check Account Takeover"]
    step4_airport_lounge_action["Refer Airport Lounge Transaction"]
    step4_retail_cash_advance_action["Refer Retail-Name Cash Advance"]
    step4_ebt_transfer_action["Transfer Electronic Balance Transfer"]
    step4_cheque_action["Refer Cheque Transaction"]
    step4_flash_action["Refer Flash Transaction"]
    step4_reposted_action["Explain Reposted Transaction"]
    step4_payment_unrecognized_action["Refer Unrecognized Payment"]
    step_1 -->|continue_to_account_review| step_2
    step_2 -->|unresolved| step_3
    step_3 -->|continue_to_disputability_review| step_4
    step_4 -->|continue_to_fraud_classification| step_5
    step_4 -->|bmo_life| step4_bmo_life_action
    step_4 -->|aimia| step4_aimia_action
    step_4 -->|dh| step4_dh_action
    step_4 -->|paysmart_fee| step4_paysmart_fee_action
    step_4 -->|onguard| step4_onguard_action
    step_4 -->|cash_advance_partial| step4_cash_advance_partial_action
    step_4 -->|card_to_bank_transfer| step4_card_to_bank_transfer_action
    step_4 -->|identity_check_recognized| step4_identity_check_recognized_action
    step_4 -->|identity_check_account_takeover| step4_identity_check_account_takeover_action
    step_4 -->|airport_lounge| step4_airport_lounge_action
    step_4 -->|retail_cash_advance| step4_retail_cash_advance_action
    step_4 -->|ebt_transfer| step4_ebt_transfer_action
    step_4 -->|cheque| step4_cheque_action
    step_4 -->|flash| step4_flash_action
    step_4 -->|reposted| step4_reposted_action
    step_4 -->|payment_unrecognized| step4_payment_unrecognized_action
    step_5 -->|canadian_consumer_fraud| step_6
    step_5 -->|other_customer_fraud_continue| step_6
    step_5 -->|non_fraud| writeoff_decision
    step_6 --> fraud_step_7
    writeoff_decision -->|regular_dispute| nonfraud_step_7
    writeoff_decision -->|tsys_smart_dispute_writeoff| tsys_writeoff
    writeoff_decision -->|tsys_missing_transaction_writeoff| tsys_missing_writeoff
    writeoff_decision -->|nccs_writeoff| nccs_writeoff
    writeoff_decision -->|debit_mastercard_writeoff| debit_mastercard_writeoff
    nccs_writeoff --> nccs_writeoff_step_17
    nccs_writeoff_step_17 --> nccs_writeoff_step_18
    fraud_step_7 -->|documentation_required| fraud_step_8
    fraud_step_7 -->|documentation_not_required| fraud_step_8
    fraud_step_8 -->|twenty_one_days_or_greater| fraud_step_9
    fraud_step_8 -->|five_to_twenty_days| fraud_step_9
    fraud_step_9 --> fraud_step_10
    fraud_step_10 --> fraud_step_11
    fraud_step_11 -->|canadian_form_required| fraud_step_12
    fraud_step_11 -->|us_form_required| fraud_step_16_direct
    fraud_step_11 -->|form_not_required| fraud_step_16_direct
    fraud_step_12 -->|email| fraud_step_13
    fraud_step_12 -->|mail| fraud_step_16_mail
    fraud_step_13 --> fraud_step_14
    fraud_step_14 --> fraud_step_15
    fraud_step_15 --> fraud_step_16_email
    fraud_step_16_direct --> fraud_step_17_direct
    fraud_step_17_direct --> fraud_step_18_direct
    fraud_step_16_mail --> fraud_step_17_mail
    fraud_step_17_mail --> fraud_step_18_mail
    fraud_step_16_email --> fraud_step_17_email
    fraud_step_17_email --> fraud_step_18_email
    nonfraud_step_7 -->|documentation_required| nonfraud_step_8
    nonfraud_step_7 -->|documentation_not_required| nonfraud_step_8
    nonfraud_step_8 -->|twenty_one_days_or_greater| nonfraud_step_9
    nonfraud_step_8 -->|five_to_twenty_days| nonfraud_step_9
    nonfraud_step_9 --> nonfraud_step_10
    nonfraud_step_10 --> nonfraud_step_11
    nonfraud_step_11 -->|canadian_form_required| nonfraud_step_12
    nonfraud_step_11 -->|us_form_required| nonfraud_step_16_direct
    nonfraud_step_11 -->|form_not_required| nonfraud_step_16_direct
    nonfraud_step_12 -->|email| nonfraud_step_13
    nonfraud_step_12 -->|mail| nonfraud_step_16_mail
    nonfraud_step_13 --> nonfraud_step_14
    nonfraud_step_14 --> nonfraud_step_15
    nonfraud_step_15 --> nonfraud_step_16_email
    nonfraud_step_16_direct --> nonfraud_step_17_direct
    nonfraud_step_17_direct --> nonfraud_step_18_direct
    nonfraud_step_16_mail --> nonfraud_step_17_mail
    nonfraud_step_17_mail --> nonfraud_step_18_mail
    nonfraud_step_16_email --> nonfraud_step_17_email
    nonfraud_step_17_email --> nonfraud_step_18_email
```

## Nodes

| Node ID | Title | Category | Terminal |
| --- | --- | --- | --- |
| `step_1` | Authenticate Caller and Determine Caller Type | decide | no |
| `step_2` | Review Account for Merchant Credits | decide | no |
| `step_3` | Review and Identify the Transaction | decide | no |
| `step_4` | Determine Whether the Transaction Can Be Disputed | decide | no |
| `step_5` | Classify Fraud or Non-Fraud | decide | no |
| `step_6` | Advise Customer and Block Fraud Card | process | no |
| `writeoff_decision` | Determine Non-Fraud Write-off Handling | decide | no |
| `tsys_writeoff` | Complete TSYS Smart Disputes Write-off | process | yes |
| `tsys_missing_writeoff` | Refer Missing TSYS Transaction to Misc. Write-Off | process | yes |
| `debit_mastercard_writeoff` | Complete Debit Mastercard Write-off | process | yes |
| `nccs_writeoff` | Complete NCCS Credit Adjustment Write-off | process | no |
| `nccs_writeoff_step_17` | Provide Mandatory Disclosure — NCCS Write-off | process | no |
| `nccs_writeoff_step_18` | Memo Account — NCCS Write-off | process | yes |
| `fraud_step_7` | Determine Chargeback Reason Code — Fraud | decide | no |
| `fraud_step_8` | Determine Dispute Timeframe — Fraud | decide | no |
| `fraud_step_9` | Obtain Best Contact Phone Number — Fraud | process | no |
| `fraud_step_10` | Create Claim Based on System — Fraud | process | no |
| `fraud_step_11` | Determine Whether a Dispute Resolution Form Is Required — Fraud | decide | no |
| `fraud_step_12` | Determine Form Delivery Method — Fraud | decide | no |
| `fraud_step_13` | Open Applicable Dispute Resolution eForm — Fraud | process | no |
| `fraud_step_14` | Fill Dispute Resolution eForm Fields — Fraud | process | no |
| `fraud_step_15` | Save and Email Dispute Resolution eForm — Fraud | process | no |
| `fraud_step_16_direct` | Tell Customer About Dispute Resolution Form — Fraud, No Email Path | process | no |
| `fraud_step_17_direct` | Provide Mandatory Disclosure — Fraud, No Email Path | process | no |
| `fraud_step_18_direct` | Memo Account — Fraud, No Email Path | process | yes |
| `fraud_step_16_mail` | Tell Customer About Dispute Resolution Form — Fraud, Mail Path | process | no |
| `fraud_step_17_mail` | Provide Mandatory Disclosure — Fraud, Mail Path | process | no |
| `fraud_step_18_mail` | Memo Account — Fraud, Mail Path | process | yes |
| `fraud_step_16_email` | Tell Customer About Dispute Resolution Form — Fraud, Email Path | process | no |
| `fraud_step_17_email` | Provide Mandatory Disclosure — Fraud, Email Path | process | no |
| `fraud_step_18_email` | Memo Account — Fraud, Email Path | process | yes |
| `nonfraud_step_7` | Determine Chargeback Reason Code — Non-Fraud | decide | no |
| `nonfraud_step_8` | Determine Dispute Timeframe — Non-Fraud | decide | no |
| `nonfraud_step_9` | Obtain Best Contact Phone Number — Non-Fraud | process | no |
| `nonfraud_step_10` | Create Claim Based on System — Non-Fraud | process | no |
| `nonfraud_step_11` | Determine Whether a Dispute Resolution Form Is Required — Non-Fraud | decide | no |
| `nonfraud_step_12` | Determine Form Delivery Method — Non-Fraud | decide | no |
| `nonfraud_step_13` | Open Applicable Dispute Resolution eForm — Non-Fraud | process | no |
| `nonfraud_step_14` | Fill Dispute Resolution eForm Fields — Non-Fraud | process | no |
| `nonfraud_step_15` | Save and Email Dispute Resolution eForm — Non-Fraud | process | no |
| `nonfraud_step_16_direct` | Tell Customer About Dispute Resolution Form — Non-Fraud, No Email Path | process | no |
| `nonfraud_step_17_direct` | Provide Mandatory Disclosure — Non-Fraud, No Email Path | process | no |
| `nonfraud_step_18_direct` | Memo Account — Non-Fraud, No Email Path | process | yes |
| `nonfraud_step_16_mail` | Tell Customer About Dispute Resolution Form — Non-Fraud, Mail Path | process | no |
| `nonfraud_step_17_mail` | Provide Mandatory Disclosure — Non-Fraud, Mail Path | process | no |
| `nonfraud_step_18_mail` | Memo Account — Non-Fraud, Mail Path | process | yes |
| `nonfraud_step_16_email` | Tell Customer About Dispute Resolution Form — Non-Fraud, Email Path | process | no |
| `nonfraud_step_17_email` | Provide Mandatory Disclosure — Non-Fraud, Email Path | process | no |
| `nonfraud_step_18_email` | Memo Account — Non-Fraud, Email Path | process | yes |
| `step4_bmo_life_action` | Refer BMO Life Charge | process | yes |
| `step4_aimia_action` | Refer AIMIA Charge | process | yes |
| `step4_dh_action` | End D&H Charge Request | process | yes |
| `step4_paysmart_fee_action` | Explain PaySmart Restriction | process | yes |
| `step4_onguard_action` | Refer OnGuard Charge | process | yes |
| `step4_cash_advance_partial_action` | Refer Partial or Missing Cash Advance | process | yes |
| `step4_card_to_bank_transfer_action` | Transfer Card-to-Bank Transaction | process | yes |
| `step4_identity_check_recognized_action` | Close Recognized Identity Check Transaction | process | yes |
| `step4_identity_check_account_takeover_action` | Transfer Identity Check Account Takeover | process | yes |
| `step4_airport_lounge_action` | Refer Airport Lounge Transaction | process | yes |
| `step4_retail_cash_advance_action` | Refer Retail-Name Cash Advance | process | yes |
| `step4_ebt_transfer_action` | Transfer Electronic Balance Transfer | process | yes |
| `step4_cheque_action` | Refer Cheque Transaction | process | yes |
| `step4_flash_action` | Refer Flash Transaction | process | yes |
| `step4_reposted_action` | Explain Reposted Transaction | process | yes |
| `step4_payment_unrecognized_action` | Refer Unrecognized Payment | process | yes |
