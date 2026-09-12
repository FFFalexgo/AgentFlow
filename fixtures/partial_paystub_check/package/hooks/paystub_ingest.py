"""Pre-run lifecycle hook that ingests the paystub picture into execution memory."""

from executor.hook import GraphHook, HookResult

INSTRUCTION = """\
Read the paystub picture supplied as a request document and populate execution memory with the values the policy needs.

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
3. Read the current contents of memory.md. Fill the Value area of each predefined variable with the corresponding extracted value:
   - employer_name ← Employer (Company) Name
   - current_regular_pay ← Current Regular Pay/Salary Amount
   - ytd_regular_pay ← YTD Regular Pay/Salary Amount
   - payment_date ← Payment Date (ISO YYYY-MM-DD)
   - ytd_cpp_qpp ← YTD CPP/QPP
   - current_cpp_qpp ← Current CPP/QPP
   - current_ei ← Current EI
   - year_to_date_ei ← YTD EI
4. Leave any Value blank when the field is absent or cannot be read confidently; never guess. Do not add, rename, or remove any predefined variable. Do not change definitions or scopes.
5. Return the complete resulting memory.md as the memory field. Preserve the Metadata section and every predefined variable name, definition, and scope exactly; edit only the predefined Value areas and the Agent working memory section.
"""


class PreRunHook(GraphHook):
    """Ingest all expected paystub field values into execution memory."""

    def attempt(self) -> HookResult:
        return self.invoke_agent(INSTRUCTION, include_request=True)
