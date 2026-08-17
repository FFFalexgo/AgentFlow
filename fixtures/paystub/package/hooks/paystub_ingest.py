"""Pre-run lifecycle hook that ingests the paystub into runtime state."""

from executor.hooks import Hook, HookResult

INSTRUCTION = """\
Read the paystub picture supplied as a request document and return the values the policy needs through state_updates.

Steps:
1. Use the request-document tools to list the request documents and read the paystub image.
2. Extract these values from the paystub. Fields may appear in English or French:
   - Employer (Company) Name — typically found in the logo.
   - Current Regular Pay/Salary Amount (may appear as "Regular Time"; this is the current period amount, not the rate).
   - YTD Regular Pay/Salary Amount (may appear as "Regular Time").
   - Payment Date (may appear as "Advice Date"), written in ISO format YYYY-MM-DD.
   - YTD CPP/QPP (may appear as Government Pension), a numeric amount.
   - Current CPP/QPP (may appear as Government Pension), a numeric amount.
   - Current EI deduction, a numeric amount.
   - Year-to-date EI deduction (YTD EI), a numeric amount.
3. Return these dynamic state_updates keys with the corresponding extracted values:
   - employer_name ← Employer (Company) Name
   - current_regular_pay ← Current Regular Pay/Salary Amount
   - ytd_regular_pay ← YTD Regular Pay/Salary Amount
   - payment_date ← Payment Date (ISO YYYY-MM-DD)
   - ytd_cpp_qpp ← YTD CPP/QPP
   - current_cpp_qpp ← Current CPP/QPP
   - current_ei ← Current EI
   - year_to_date_ei ← YTD EI
4. Omit a key when the field is absent or cannot be read confidently; never guess.
"""


class PreRunHook(Hook):
    """Ingest all expected paystub field values into runtime state."""

    def attempt(self) -> HookResult:
        return self.invoke_agent(INSTRUCTION, include_request=True)
