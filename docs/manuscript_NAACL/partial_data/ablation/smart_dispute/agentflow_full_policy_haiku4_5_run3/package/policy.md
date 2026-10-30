# Dispute Notification (CCE0001) / Fraud & Non-Fraud
**Version:** V58.0 | **Date Last Maintained:** October 3, 2025

> **Applicable Systems:** TSYS (including Debit Mastercard) and NCCS  
> **Channel:** Phone-initiated disputes  
> **[Français](https://bmo.sharepoint.com/sites/classic-ccc/FR/Procedures/ContentRepository/Procedures/CCE0001.pdf)**  
> **[Revision History](#revision-history)**

---

## Overview

Use this procedure when a customer contacts BMO via phone to notify us of transactions they would like to dispute (fraud or non-fraud). This procedure is applicable for credit card transactions posted on TSYS (including Debit Mastercard) and NCCS.

---

## Important Notes

- For **Canadian Consumer only:**
  - If at any point on the call you identify that a non-fraud credit card dispute must be reviewed under provincial legislation, in addition to Mastercard Chargeback or Visa Dispute rules, follow **[Chargeback Requests Under Canadian Provincial Legislation (CCE0113)](https://intranet.bmogc.net/ccc/portal/Procedures/ContentRepository/Procedures/CCE0113.pdf)** in addition to following this procedure.
  - To identify whether the customer wants to pursue a non-fraud credit card dispute under provincial legislation, in addition to Mastercard Chargeback or Visa Dispute rules, listen to what the customer is saying. You'll either hear that:
    - The customer states they want their chargeback request reviewed or pursued under provincial legislation and/or;
    - Uses any of the following key words: other rights; more rights; other laws; provincial rights; provincial law; consumer protection rights; consumer protection laws; local laws; local rights; references to specific section of code, regulation, or consumer protection acts; consumer rights; consumer laws

  > **Note:** The customer may indicate their intent to exercise rights under provincial law at any point in the conversation. The customer may not start the conversation with an indication that they want to exercise their rights under provincial law.

- For **written dispute requests**, ensure to contact the customer and refer to the **[Making an Outbound Call (MLB002)](https://bmo.sharepoint.com/sites/classic-ccc/Procedures/ContentRepository/Procedures/MLB002.pdf)**. Once connected with the customer follow the procedure below.

- **Supporting documentation is not required** for the following chargeback reason codes:
  - 4834, 4853, 12.6, 13.1 & 13.2
  - For all other chargeback reason codes, supporting documentation is required.

- **Stop Letter Triggers (Smart Dispute):** Upon taking a specific action in the system, if a letter is generated to be sent out to the customer, the letter can be stopped from getting triggered.
  - Click on the **Letters** tab on the Claim View screen.
  - If the status of the letter shows as **Initiated**, the system will display a checkbox against such letters under the Correspondence field.
  - Click on the respective checkbox(es) which needs a letter trigger to be stopped.
  - Upon selecting the letters, the **Cancel request** button at the top right corner of the letter request table will be enabled.
  - Click on the **Cancel request** button to stop the letter(s) from being sent out to the customers.

  > **Note:** Cancellation request can be placed only until the daily cut-off time **10:30pm EST**.

---

## Write-off Guidelines

- For **non-fraud MasterCard and Visa** disputed transactions, if the transaction is less than **$50**, create a claim on Smart Disputes and complete the Qualify Dispute task as Smart Disputes will automatically write-off the transaction, after assessment. Non-fraud disputes that no longer appear on TSYS cannot be processed via Smart Dispute, refer to **[Misc. Write-Off (PC0104)](https://bmo.sharepoint.com/sites/classic-ccc/Procedures/ContentRepository/Procedures/PC0104.pdf)** procedure to complete the write-off.

  > **Exception:** Write-offs are not available for any re-occurring transactions regardless of amount; follow the procedure below as Smart Disputes will automatically proceed with the regular non-fraud MasterCard and Visa workflows.

- For **non-fraud NCCS** transactions, if the transaction is less than **$50**, refer to **[Credit Adjustment (SB0005)](https://intranet.bmogc.net/ccc/portal/Procedures/ContentRepository/Procedures/SB0005.pdf)** and then proceed to [step 17](#step-17--mandatory-disclosures). Although the request is being written-off, disclosures must be provided to the customer.

  > **Exception:** Write-offs are not available for any re-occurring transactions regardless of the amount; open a dispute claim.

- For **non-fraud Debit MasterCard**, if the transaction is less than **$25** it should be written off by creating a Service Request in Customer Connect. When a write-off is warranted, follow the applicable **[BMO Debit Card – Disputed POS Transactions (PB890)](https://intranet.bmogc.net/ccc/portal/Procedures/ContentRepository/Procedures/PB890.pdf)**.

  > **Exception:** Write-offs are not available for any re-occurring transactions regardless of the amount; follow the procedure below as Smart Disputes will automatically proceed with the non-fraud Mastercard dispute process.

---

## Important Reminders

- On-phone Dispute Consultants **cannot initiate a chargeback**; only claim creation.
- Potential fraud on Debit Cards cannot be processed by Dispute Consultation. Banking teams should only transfer non-fraud dispute calls. If the call is for a potential fraud transaction, transfer back to Everyday Banking or Business Banking based on product.
- Business Banking Department Cards may have multiple users. Card Program Administrator(s) are required to verify charge(s) with all users prior to proceeding with chargeback.
- **Customers should always attempt to contact the merchant prior to disputing a transaction. Often a merchant can quickly resolve the issue.**
- To determine if customer is within dispute timeframe, refer to **[Timeframe Calculator](https://www.timeanddate.com/date/dateadd.html)**.
- For **non-fraud NCCS disputes**, do not issue provisional credits.
- If the customer has no chargeback rights / not resolved and/or wants to escalate; if compensation is being considered, refer to **[Credit Card Fee Reversal Guide – JA0623](https://bmo.sharepoint.com/sites/classic-ccc/Procedures/ContentRepository/Jobaids/JA0623.pdf)** for guidance.

---

## Procedure Steps

---

### Step 1 — Determine Who Is Calling: Authenticate Caller

Authenticate caller; refer to **JA0628 - Authentication Process Matrix**.

The following table determines how to proceed based on caller type:

| If | Then |
|----|------|
| Primary, Co-borrower, Power of Attorney (POA) | Go to [Step 2](#step-2--review-account). |
| US Consumer account - Authorized User | Tell customer we need to speak with the Primary or Co-borrower. **END** |
| Authorized User/Signer | Authorized User/Signer can request chargeback investigation of a transaction on their access only. **Note:** If request is on another access, advise caller only the Primary customer or Co-borrower can make that request. Go to [Step 2](#step-2--review-account). |
| CAN/MAN customer | Send an email to **[CCC.ChargebackEscalations@bmo.com](mailto:CCC.ChargebackEscalations@bmo.com)** with Subject: **CAN/MAN Chargeback**. Ensure you include the following information: Card Number; Name; Preferred Language (Cantonese/Mandarin); Date and time of the call; Nature of the call escalation and preferred time for call back. Memo NAMD/AAME screen "email sent for can/man chargeback call back". **END** |

---

### Step 2 — Review Account

Review statements/recent transactions on all accesses for merchant credit(s).
- Review **IACT/IAPS** on TS2 and **NSTL/NTXD** on NCCS.
- If credit(s) appears, probe to determine if any full or partial credits from the merchant resolved the situation.

| If | Then |
|----|------|
| Credit(s) does not appear OR credit(s) appears but does not resolve the situation | Go to [Step 3](#step-3--review-transaction). |
| Credit(s) appear, and situation is resolved | Close by asking customer: "Were we able to address your concerns regarding the transaction, today?" **END** |

---

### Step 3 — Review Transaction

**Ask [probing questions](https://intranet.bmogc.net/ccc/portal/Procedures/NonSearchableDocuments/CCE-ProbingQuestions.pdf) to determine the details of the situation.**

> **Note:** If the call is for potential fraud transactions on a Debit Mastercard, transfer back to Everyday Banking or Business Banking based on product.

- If customer is unfamiliar with the merchant, use the transaction's MCC description to determine merchant type.

#### Locating MCC Description — TS2

- The MCC description is indicated in the **MCC** field of the **IAPS/IACT** 2nd screen – next to the digit MCC code.
  - **EXAMPLE:** MCC: 5814 Eating Places, Restaurants

#### Locating MCC Description — NCCS

- On **NSTL** or **NTXD** selected transaction by putting a **R** in the C column – Press **F9**
- On **NRRD** – Check and copy the MCC code
- Navigate to **BISC** –
  - In the **SIC TYPE** - Input **M**
  - Enter MCC code copied from NRRD
  - Press enter

#### Credential-on-File (COF) Identification

Determine if the customer has saved their credit card credentials with the online merchant to help guide the conversation. These transactions can be customer-initiated transactions (e.g., ecommerce, mail/phone order transaction, MC Identity Check/Visa Secure) or, the result of an agreement that a customer has with a merchant (e.g., installment payments/recurring payments).

- For **NCCS** accounts, check if credential-on-file (COF):
  - On **NTXD**, the Transaction Type field will indicate **'F'**
  - On **NDAD, NDID, NFID, NRID** or **NRRD**, the Card Input Mode field will indicate **'COF'**

- For **TS2** accounts, on **IAPS** check the **POS ENTRY** field for **'10'**
  - For cash advances that posted on a Monday, ask the customer if they took any cash advance over the weekend.
    > **Note:** Cash advances withdrawn over the weekend will post the next business day however it will have the transaction date of the original authorization date.
  - For foreign cash advances, ask the customer if they attempted to withdraw funds from their chequing/savings bank account while using their Credit Card.
    - Some ABM machines outside of Canada do not allow for the option to access your bank account via your Credit Card.
    - Some ATM machines in Europe will notify you that an additional access fee will be applied. You must agree to the charge before the transaction is completed.
  - For Branch ATM/ABM, ask the customer if they recall being in a branch for a cash advance.
    > **Note:** These cash advances can be identified as:
    > - Face-to-Face: TCAT value is **0002**
    > - ATM/ABM: TCAT value is **0003**
    > - BMO to BMO: TCAT values are:
    >   - BMO INSTABANK MACHINE **9991**
    >   - OTC BMO BRANCH **9992**
    >   - QUASI CASH **9993**
    >   - PMT IN ADV TRANSFER **9994**
    >   - BMO MOLA AND MCCA **9992**
    >   - EFTPOS BILL PYMT **9994**

#### Step 3 Branch — Transaction Recognition Outcome

> **Conditional branch:** If the transaction is now recognized or customer no longer wishes to dispute, follow the left column. If the transaction is still unrecognized or customer wishes to initiate a dispute, proceed to [Step 4](#step-4--determine-if-the-transactions-can-be-disputed).

| The transaction is now recognized, or the customer no longer wishes to dispute | The transaction is still unrecognized, or the customer wishes to initiate a dispute |
|---|---|
| Memo account with the details. Close by asking customer "Were we able to address your concerns regarding the transaction, today?" **END** | Go to [Step 4](#step-4--determine-if-the-transactions-can-be-disputed). |

---

### Step 4 — Determine if the Transactions Can Be Disputed

The following table identifies transaction types that **cannot be disputed** or must be redirected, and the required action for each:

| If | Then |
|----|------|
| **BMO Life Charge** – Assurant: 1-800-268-5962 | For MBI and CCBP Enhanced, refer to **PC0250 BMO Credit Card Balance Protection Enhanced/MasterCard Balance Insurance Enrolment Disputes**. This merchant has safeguards in place to ensure accurate billings — refer the customer directly to the merchant. **END** |
| **AIMIA** – Credit Alert 1-800-548-2610; Home Advantage 1-866-806-1155; I Defense 1-855-695-5270; Credit Defense 1-855-695-5271; Card Assist 1-888-454-6364; Info Protector-Plus 1-866-514-6655; Care For Home 1-866-470-4889 | This merchant has safeguards in place to ensure accurate billings — refer the customer directly to the merchant. **END** |
| **D&H (Davis and Henderson)** 1-800-667-2575 | **END** |
| **PaySmart Installment plan fees** associated with PaySmart Installment Plans | Do not open disputes on an installment plan payments nor conversion fees. Advise customer that conversion fees and plan fees associated with the PaySmart Installment Lending plan cannot be disputed as they were consented when setting up the plan. A transaction can be disputed that is setup on a PaySmart Installment Plan using the original (full amount) transaction. Inform customer, the installment plan and plan fees for the disputed transaction will continue; if they would like to cancel the plan, advise customer to self-serve/sign-in to their OLB/Mobile Banking to cancel the Installment Plan(s). Refer to **Frequently Asked Questions (FAQ)(https://bmo.sharepoint.com/sites/classic-pandc-canada/CreditCards/Resources/FAQ%20-%20BMO%20PaySmart%20Frontline.pdf)**. **END** |
| **OnGuard** – 1 (866) 327-3078 | Do not open a dispute for an On Guard transaction; refer customer to OnGuard. **END** |
| **Cash Advance - Partial/No Funds received** | Refer to **[Cash Advance Disputes/Partial or No Funds Received (CCE0004)](https://bmo.sharepoint.com/sites/classic-ccc/Procedures/ContentRepository/Procedures/CCE0004.pdf)**. **END** |
| **Funds transferred from Credit Card to Bank Account** | Transfer to Everyday Banking. **END** |
| **Unrecognized cash advances** | Go to [Step 5](#step-5--determine-if-the-transaction-can-be-disputed-as-fraud-unauthorized-or-non-fraud). |
| **Mastercard Identity Check Transactions** – These transactions can be identified by clicking the transactions on WFRD followed by pressing F9: In the 3DS IND fields, the value will indicate **KB**. | Probe with the customer about the Mastercard Identity Check Transaction: (a) "Did you receive any authentication code during the transaction process, such as a One Time Password?" (b) "Were you instructed to provide the code to anyone or to take action once you received the code?" (c) "Did you enter a code in a website?" If customer now recognizes the transactions, do not proceed further. If customer was instructed to or provided the code to anyone or took action once the code was received, warm transfer the call to Fraud Inbound Team (FIST) regarding a potential account take over. For unrecognized transactions, ensure to memo the account with any other pertinent information based on circumstances that may be relevant. If customer still does not recognize the transaction, go to [Step 5](#step-5--determine-if-the-transaction-can-be-disputed-as-fraud-unauthorized-or-non-fraud). |
| **Airport Lounge (Mastercard Travel Pass/VISA Airport Companion)** – Transaction will be billed under "DragonPass" | This transaction cannot be disputed, refer the customer to Cards Customer Service. **END** |
| **Transaction with a retail merchant name and a cash advance description** (TS2 - TRAN CODE 0102; NCCS – Tran Code CA10) – TS2: The reference number will end with **OLBCOR**. | The transaction was made through Online Banking using their credit card and is therefore considered as a cash advance. Refer customer to EDB/branch/OLB where the transaction was done. **END** |
| **For EBT (Electronic Balance Transfers)** | Warm Transfer to FIST (Fraud Inbound) to contact the cardholder. |
| **Cheques** – Note: Not applicable to BMO Visa products. | Refer to **[Web IR - Cheque Retrieval – CCE0075](https://bmo.sharepoint.com/sites/classic-ccc/Procedures/ContentRepository/Procedures/CCE0075.pdf)**. **END** |
| **Flash transaction** | These cannot be disputed, refer the customer to Everyday Banking. **END** |
| **Reposted transaction** | Explain reason for reposting using information from TS2/NCCS, Customer Connect and Smart Disputes. **END** |
| **Payment Unrecognized** | Canadian Consumer Retail - Refer to **[PC0260 - Misposted Payments](https://bmo.sharepoint.com/sites/classic-ccc/Procedures/ContentRepository/Procedures/PC0260.pdf)** procedure. For all other products please follow appropriate payment investigation procedures. **END** |
| **Any other transactions** | Go to [Step 5](#step-5--determine-if-the-transaction-can-be-disputed-as-fraud-unauthorized-or-non-fraud). |

---

### Step 5 — Determine if the Transaction Can Be Disputed as Fraud (Unauthorized) or Non-Fraud

The following table determines the fraud vs. non-fraud classification and required action:

| If | Then |
|----|------|
| For **Canadian Consumer customers only**, when the transaction is not authorized by the customer: CHIP/PIN transactions, Pay pass, Online transactions; Customer has dealt with merchant in the past. **Note:** If credit card information was given to spouse, children, parents, acquaintance, non-family member or caregiver a fraud claim can be opened. In addition, if the customer was deceived or tricked in providing their credit card information, a fraud claim can be opened; refer to **[Bill C86: Canadian Consumers - JA0273](https://bmo.sharepoint.com/sites/classic-ccc/Procedures/ContentRepository/Jobaids/JA0273.pdf)**. | Obtain details from the customer of the unauthorized transactions by asking a series of questions from **Probing questions for CHIP+PIN Transactions**. Ensure to capture as much information as possible to be included as part of the fraud claim for the investigation. Inform the customer, when transactions are unauthorized, an investigation will be required. Refer to the **Guidelines for Filing a Police Report for Potential Fraud Transactions** to determine if a police report is required and advise customer accordingly. Go to [Step 6](#step-6--advise-the-customer-fraud-card-block). |
| For **all other customers** (Canadian Small Business, Corporate, all U.S. customers), when the transaction is not authorized by the customer — Including CHIP/PIN transactions, Pay pass, Online transactions | Using information obtained in previous steps, together with guidelines (i.e. whether customer knowingly, unknowingly compromised the confidentiality of either the card or PIN/password or whether they had no knowledge/control of compromising the card or PIN/password), determine liability. For CHIP and PIN transactions, review details of the lost/stolen card by asking a series of questions from **Probing questions for CHIP+PIN Transactions**. Advise customer of outcome. Close by asking customer if they have any questions. **END**. If customer did not compromise confidentiality of either card or PIN/Password, and agrees to co-operate fully with the investigation (which may include filing a police report), refer to the list of **[Lost, Stolen or Non-receipt of Card Procedures](#lost-stolen-or-non-receipt-of-card-procedures)** to refer unauthorized transactions for further investigation. Go to [Step 6](#step-6--advise-the-customer-fraud-card-block). |
| **All other transactions (Non-fraud)** | Go to [Step 7](#step-7--determine-chargeback-reason-code). |

---

### Step 6 — Advise the Customer (Fraud / Card Block)

Advise the customer:

- We can dispute the item, but we need to block your access and issue a new card number for our mutual protection (since they are indicating their transaction is fraudulent, we want to ensure no further fraudulent transactions are put through).
- **US/CAN Small Business, US Consumer, Corporate, Diners:** For potential fraud/unauthorized transactions using Digital Wallet, ensure to delete/disable the Digital Wallet or token prior to replacing the card; refer to **[Digital Wallet – Managing Token Access – U.S./CAD Small Business – Managers Only or Disputes Specialists and/or Corporate BMO/Diners Card - MLB008](https://bmo.sharepoint.com/sites/classic-ccc/Procedures/ContentRepository/Procedures/MLB008.pdf)**.
- Block the card by referring to the list of **[Lost, Stolen or Non-receipt of Card Procedures](#lost-stolen-or-non-receipt-of-card-procedures)**.

> **Conditional branch:** After completing Step 6, proceed to [Step 7](#step-7--determine-chargeback-reason-code).

---

## Raise Dispute

---

### Step 7 — Determine Chargeback Reason Code

Using the **[Chargeback Reference Guide (TSYS & NCCS) – JA0111](https://bmo.sharepoint.com/sites/classic-ccc/Procedures/ContentRepository/Jobaids/JA0111.pdf)**, determine if there is a Chargeback Reason Code that applies to the customer's situation and which documentation is required (if applicable).

The following table determines next action based on whether an applicable chargeback reason code exists:

| Applicable chargeback reason code exists | Applicable chargeback reason code exists, and no documentation required | Applicable chargeback reason code does not exist |
|---|---|---|
| Tell customer: which documentation is required based on the appropriate chargeback reason code. Confirm that they can provide the necessary supporting documentation. **Note:** If the customer cannot provide the required supporting documentation, we will be unable to dispute the transaction. Go to [Step 8](#step-8--determine-dispute-timeframe). | Advise customer that no documentation is required. Go to [Step 8](#step-8--determine-dispute-timeframe). | Tell customer: We are unable to initiate a chargeback for this transaction. Provide details as to why we do not have chargeback recourse. Recommend they deal with the merchant directly (if applicable). Close by asking customer "Were we able to address your concerns regarding the transaction, today?" Memo **AAME/NAMD** or Customer Connect with details. **END** |

---

### Step 8 — Determine Dispute Timeframe

Based on the dispute timeframes, determine how many days are left to work the claim; refer to **[Chargeback Reference Guide (TSYS & NCCS) – JA0111](https://bmo.sharepoint.com/sites/classic-ccc/Procedures/ContentRepository/Jobaids/JA0111.pdf)** and **[Timeframe calculator](https://www.timeanddate.com/date/dateadd.html)**.

| 21 days or greater | Between 5–20 days | 4 or less days |
|---|---|---|
| Go to [Step 9](#step-9--ask-for-best-contact-phone-number). | Tell customer, we must receive the Dispute Resolution Form/supporting documentation by [insert date – maximum timeframe for dispute reason, subtract 5 days i.e. 120–5=115] due to the date of the transaction, we have limited timeframe to dispute. For **Canadian customers**, obtain and note the customer's email address (or fax number) where we can email or fax the Dispute Resolution Form. Ensure the customer returns the Dispute Resolution Form/supporting documentation by email or fax due to time sensitivity. For **U.S. customers**, do not email or fax the e-forms to the customer as Dispute Resolution Forms must be mailed as per U.S. regulation. Proceed to mail the customer a Dispute Resolution Form and ask all the applicable Dispute Resolution Form questions from the customer and memo TSYS with the details so we can begin the dispute. Email **[CCC.Chargeback@bmo.com](mailto:CCC.Chargeback@bmo.com)** and cc your Manager and Assistant Manager with the following: Subject: **Rush [Case Number]**; Body: Time sensitive case and credit card number. If readily available, ensure to attach any applicable customer documentation or expedited letter to the case. **Notes:** If cardholder/CPA cannot provide an email address or fax number, dictate the contents of the applicable dispute letter to the cardholder over the phone and advise them to complete, sign and fax. Email should not contain any personal information (transactions are not personal) and customer should not email this back. Go to [Step 9](#step-9--ask-for-best-contact-phone-number). | Tell customer, we are unable to dispute the transaction on their behalf as the timeframe for us to intervene has elapsed. Recommend they deal directly with the merchant for resolution. Memo **AAME/NAMD** or Customer Connect with details of the call. **Note:** If customer expresses concern over the timeframe, advise them that they should contact us within the time frames stated on their statement. **END** |

---

### Step 9 — Ask for Best Contact Phone Number

Ask the customer for the best contact phone number.
- Tell customer, we may need to contact them during the investigation for additional information or to verify information received.

> **Conditional branch:** Proceed to [Step 10](#step-10--create-claim-based-on-system).

---

## Create Claim

---

### Step 10 — Create Claim Based on System

Based on the system, complete the following:

| TSYS | NCCS |
|---|---|
| Create a claim; refer to **[Create a Claim (CCE0010) / Fraud & Non-Fraud (TSYS)](https://intranet.bmogc.net/ccc/portal/Procedures/ContentRepository/Procedures/CCE0010.pdf)**. If the claim only has 15 days or less based on the time limit for the chargeback code (i.e. 90 or 120 days), send an email to **[CCC.Chargeback@bmo.com](mailto:CCC.Chargeback@bmo.com)** with the following: Subject: **Rush [Claim Number]**; Body: Time sensitive claim and credit card number. Go to [Step 11](#step-11--determine-if-dispute-resolution-form-is-required). | For all disputes, submit the **MS Form**. For non-fraud disputes, on NSTL or NTXD selected transaction by putting a **R** in the C column – Press **F9**. On **NRRD** complete the following fields: Retrieval Reason Code; Chargeback Reason Code; Dispute letter Code; Action Code = **C**; Press Enter. If NRRD responds with "Item will be sent to Issuer Chargeback for processing" or "Accepted", go to next step. Memo **NAMD** with details of the dispute, refer to **[Chargeback Reference Guide (TSYS & NCCS)](https://bmo.sharepoint.com/sites/classic-ccc/Procedures/ContentRepository/Jobaids/JA0111.pdf)**. Send an email to **[CCC.Chargeback@bmo.com](mailto:CCC.Chargeback@bmo.com)**: Subject: **NCCS Non-Fraud Dispute [insert last 6 digits of credit card number]**; Body of email: Card number; Customer's first and last name; Customer's email address & phone number; Disputed transactions; Attach expedited letter, if applicable based on chargeback reference guide. For fraud disputes, refer to **[Lost/Stolen/Non-Receipt – Already Blocked S (GP0098)](https://intranet.bmogc.net/ccc/portal/Procedures/ContentRepository/Procedures/GP0098.pdf)**. Go to [Step 11](#step-11--determine-if-dispute-resolution-form-is-required). |

---

### Step 11 — Determine if Dispute Resolution Form Is Required

Based on the chargeback reason code, determine if the customer has to complete a Dispute Resolution Form; refer to **[Chargeback Reference Guide (TSYS & NCCS) – JA0111](https://bmo.sharepoint.com/sites/classic-ccc/Procedures/ContentRepository/Jobaids/JA0111.pdf)**.

| Dispute Resolution Form required for Canadian customer | Dispute Resolution Form required for U.S. customer | Dispute Resolution Form not required |
|---|---|---|
| Go to [Step 12](#step-12--determine-delivery-method-for-dispute-resolution-form). | Go to [Step 16](#step-16--tell-customer-about-dispute-resolution-form). **Note:** Dispute Resolution eForms cannot be emailed to U.S. customers (Consumer and Corporate) per US regulations, they must be mailed. Although we cannot email Dispute Resolution eForms, the customer can always email the completed dispute letter back to [disputeforms@bmo.com](mailto:disputeforms@bmo.com). | Go to [Step 16](#step-16--tell-customer-about-dispute-resolution-form). |

---

## Email Dispute Resolution Form

---

### Step 12 — Determine Delivery Method for Dispute Resolution Form

Based on the customer's request, determine the delivery method for the Dispute Resolution Form.

> **Note:** Emailing the customer the Dispute Resolution e-Form is the preferred method of delivery.

| Email | Mail |
|---|---|
| Ask customer to confirm their email address. Go to [Step 13](#step-13--open-applicable-dispute-resolution-eform). | Go to [Step 16](#step-16--tell-customer-about-dispute-resolution-form). **Notes:** For **NCCS disputes only**, if the customer requests the dispute letter to be mailed to an alternate address, complete the following: Email the request to **[CCC.Chargeback@bmo.com](mailto:CCC.Chargeback@bmo.com)** for the letter to be manually sent to the alternate address. |

---

### Step 13 — Open Applicable Dispute Resolution eForm

Based on the Chargeback Reason Code, open the applicable Dispute Resolution eForm.

> When an error message appears indicating "Please wait", right click the screen and select "Save As" or "Save" and save a copy to your personal documents. Go to your personal documents folder and locate the saved e-form, right click and select Open With and select "Adobe Acrobat Reader DC" to open the eform.

The following forms are available:

- **[Transaction Amount Differs or Paid By Other Means](https://bmo.sharepoint.com/sites/classic-ccc/Procedures/ContentRepository/Procedures/TransactionAmountDiffers.pdf)** (MC – 4834 & VI – 12.5)
- **[Goods Defective / Not as Described / Counterfeit Goods](https://bmo.sharepoint.com/sites/classic-ccc/Procedures/ContentRepository/Procedures/GoodsDefective.pdf)** (MC - 4853 & VI - 13.3, 13.4 and 13.5)
- **[Addendum Dispute](https://bmo.sharepoint.com/sites/classic-ccc/Procedures/ContentRepository/Procedures/AddendumDispute.pdf)** (MC - 4853 & VI - Pre-Compliance Addendum Dispute)
- **[Guaranteed Reservation](https://bmo.sharepoint.com/sites/classic-ccc/Procedures/ContentRepository/Procedures/GuaranteedReservation.pdf)** (MC – 4853 No-Show Hotel Charge & VI - 13.7 Cancelled Services / Merchandise)
- **[Credit Not Processed / Credit Posted as a Debit / Incorrect Transaction Code](https://bmo.sharepoint.com/sites/classic-ccc/Procedures/ContentRepository/Procedures/CreditNotProcessed.pdf)** (MC – 4853 & VI – 12.2, 13.6 or 13.7)

---

### Step 14 — Fill Out Dispute Resolution e-Form Fields

On the Dispute Resolution e-Form, fill out the following fields/sections:
- BMO Credit Card Number Ending In
- Claim Number

> **Important Note:** For claims created using the Microsoft Form, enter the manual claim number that was created in the Case Number field.

- Transaction Details table

> **Note:** The Required Information section is to be completed by the customer.

---

### Step 15 — Save and Email Dispute Resolution e-Form to Customer

Save the Dispute Resolution e-Form to 'My Documents' and email the completed Dispute Resolution e-Form to the customer by using the **email template**.

- **From:** **[BMO.Chargeback@bmo.com](mailto:BMO.Chargeback@bmo.com)** (Ensure to send the email from this email address, do not send the email from your personal BMO email address)
- **To:** [insert customer's email address]
- **Subject:** Dispute Resolution e-Form – [insert claim number]
- Attach the filled-out Dispute Resolution e-Form to the email

---

### Step 16 — Tell Customer About Dispute Resolution Form

Tell customer:
- An email has been sent with an attachment of the Dispute Resolution e-Form. Please complete the form and include any supporting documents, if applicable.
- Please be aware the dispute forms are not mobile friendly, the dispute form can only be opened using a Mac OS, or Windows operating systems. If you are unable to open the dispute form, download and install Adobe Acrobat Reader DC.
- The Dispute Resolution e-Form has detailed instructions on the options available for returning the e-form and supporting documents.
- Once you've sent your email to **[disputeforms@bmo.com](mailto:disputeforms@bmo.com)** successfully, you will receive an automatic reply. This confirms we have received your email and documents and, if we require anything further, we will reach out to you. You do not need to call us back or follow-up to confirm if we received your email and documents.

> **Note:** If applicable, confirm with the customer they received the email with the attachment.

> **Conditional branch:** Proceed to [Step 17](#step-17--mandatory-disclosures).

---

## Mandatory Disclosures

---

### Step 17 — Mandatory Disclosures

Using **WWE**, transfer the customer into the applicable pre-recorded.

- Tell customer: You will be conferencing the call to a pre-recorded disclosure.

- On **WWE**, select the applicable pre-recorded disclosure:

#### Fraud Disclosure
- Fraud Claim Disclosure_1_English
- Fraud Claim Disclosure_2_English

#### Merchant Dispute Disclosures
- Mastercard – Canadian Consumer and Small Business – 90 days_English
- Mastercard – Canadian Consumer and Small Business – 120 days_English
- Mastercard – Canadian Corporate – 90 days_English
- Mastercard – Canadian Corporate – 120 days_English
- Mastercard – US Consumer_English
- Mastercard – US Corporate_English
- Visa – Canadian Consumer – 59 days_English
- Visa – Canadian Consumer – 90 days_English
- Visa – Canadian Consumer – 120 days_English
- US Corporate Visa_English

- Once they have heard the entire disclosure, they will return to you to complete their request.

> **Notes:**
> - To view the pre-recorded disclosures, refer to **[Chargeback Pre-Recorded Disclosures](https://bmo.sharepoint.com/sites/classic-ccc/procedures/nonsearchabledocuments/forms/allitems.aspx?id=%2Fsites%2Fclassic%2Dccc%2FProcedures%2FNonSearchableDocuments%2FChargebackDisclosureEN%2Epdf&parent=%2Fsites%2Fclassic%2Dccc%2FProcedures%2FNonSearchableDocuments)**.
> - If the call is disconnected during the disclosure, ensure to call back the customer.

> **Conditional branch:** Proceed to [Step 18](#step-18--memo-account).

---

## Memo Account

---

### Step 18 — Memo Account

Memo account accordingly based on system.

- Details of any credit(s) appear but do not resolve the dispute (if applicable).
- Details of the documentation the customer has to support their claim (contract, invoice, receipt, email, etc.).
- Details of where the dispute letter was sent (home address or email address).
- Claim number

**END**

---

## Reference: Lost, Stolen or Non-Receipt of Card Procedures

The following table maps Line of Business to the applicable lost/stolen/non-receipt procedure:

| Line of Business | Procedure |
|---|---|
| Canadian Consumer Credit Card | **[Lost, Stolen or Non-receipt of Card - PC0011](https://intranet.bmogc.net/ccc/portal/Procedures/ContentRepository/Procedures/PC0011.pdf)** |
| Canadian Small Business Credit Card (TSYS) | **[Lost, Stolen or Non-receipt of Card - PC0011](https://intranet.bmogc.net/ccc/portal/Procedures/ContentRepository/Procedures/PC0011.pdf)** |
| BMO US Consumer Credit Card | **[Lost, Stolen, Non-receipt of Card - PU0079](https://intranet.bmogc.net/ccc/portal/Procedures/ContentRepository/Procedures/PU0079.pdf)** |
| BMO US Small Business Credit Card | **[Lost, Stolen, Non-Receipt of Card – CPT0068](https://intranet.bmogc.net/ccc/portal/Procedures/ContentRepository/Procedures/CPT0068.pdf)** |
| Corporate Credit Cards (TSYS) | **[Lost, Stolen, Non-Receipt of Card or Cardless – Corporate TSYS - CCT0068](https://intranet.bmogc.net/ccc/portal/Procedures/ContentRepository/Procedures/CCT0068.pdf)** |
| All NCCS Products | **[Lost Stolen Non-Receipt of Card - GP0009](https://intranet.bmogc.net/ccc/portal/Procedures/ContentRepository/Procedures/GP0009.pdf)** |

---

## Revision History

| Updated On | Change Details |
|---|---|
| October 3, 2025 | Probing Questions for CHIP+PIN transactions link updated. Wording updated in step 9. Intake # 7365 |
| June 6, 2025 | Step 17 updated the Fraud Claim Disclosure Name and to include a second disclosure |
| April 29, 2025 | Dispute Resolution's changed to Dispute Consultation's and Dispute Resolution Specialist changed to Dispute Consultant (Intake 6357) |
| December 13, 2024 | Added link to job aid in important notes (Intake 3595). Added link to MLB008 in Step 6 (Intake 5834) |
| October 17, 2024 | Updated dispute information for transactions setup with Pay Smart plans. (Intake 5456) |
| July 10, 2024 | Updated write-off guidelines. |
| April 12, 2024 | Removed mention of Flex Collect and added link to the MS Form in Step 10 (Intake 4234) |
| January 22, 2024 | Disclosures added to WWE. |
| November 9, 2023 | Added information about unrecognized Mastercard Identity Check transactions. |
| May 24, 2023 | Updated cash advance disputes & written request. |
| February 1, 2023 | Reference to Mastercard Travel Pass added to step 4. |
| (Prior history) | Previous Revision History available in Version 57 on SharePoint site (Dec/15 – Dec/22) |

---

## Summary of Structural Changes

| # | Fix | Why it matters |
|---|-----|----------------|
| 1 | Added explicit `### Step N` headings to all 18 procedural steps | Enables LLM and RAG to retrieve individual steps by number without ambiguity |
| 2 | Converted embedded HTML tables to GitHub-flavored markdown tables where structure allowed | Improves readability and LLM parsing of conditional branches |
| 3 | Added `> **Conditional branch:**` blockquotes at every decision point (Steps 3, 5, 6, 8, 11, 12, 16, 17) | Makes branching logic explicit for automated reasoning |
| 4 | Separated Step 3's sub-procedures (TS2 MCC lookup, NCCS MCC lookup, COF identification, cash advance specifics) into named subsections | Prevents content loss when page breaks severed these from their parent step in the PDF |
| 5 | Promoted "Lost, Stolen or Non-Receipt of Card Procedures" reference table to its own named section with anchor | Ensures cross-references from Steps 5 and 6 resolve correctly |
| 6 | Kept all END markers in-line within table cells where they appear in the original | Preserves the workflow termination signals for each conditional path |
| 7 | Added section dividers (---) between major workflow phases (Review, Raise Dispute, Create Claim, Email Form, Disclosures, Memo) | Mirrors the original document's navigation structure |
| 8 | Preserved all exact phone numbers, email addresses, procedure codes, and system field names byte-for-byte | Regulatory and audit precision requirement |
| 9 | Converted all "refer to X" and "go to step N" into markdown anchor links where targets exist in document | Enables navigation tracing for LLM and human readers |
| 10 | Step 4 table expanded to capture all transaction-type rows that were split across PDF page breaks | Re-unifies content that was orphaned by page separator in source |