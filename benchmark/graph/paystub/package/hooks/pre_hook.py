"""Pre-run hook for paystub_standard: input validation, page map, Textract table extraction, and knowledge extraction."""

import base64
import io
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, ConfigDict, create_model
from PIL import Image
from textractor import Textractor
from textractor.data.constants import TextractFeatures

from executor.hook.hook import GraphHook, Hook, HookError, HookResult
from executor.middleware.memory import MemoryDocumentUpdate, MemoryVariableUpdate

logger = logging.getLogger(__name__)

MAX_EXTRACTION_ATTEMPTS = 3
MAX_TEXTRACT_WORKERS = 5
# MAX_OUTPUT_TOKENS = 4096
EXTRACTION_TOOL_NAME = "extract_paystub_fields"

_PROVINCE_CODES = (
    "AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT",
)
_PROVINCE_NAMES = {
    "ALBERTA": "AB",
    "BRITISH COLUMBIA": "BC",
    "COLOMBIE-BRITANNIQUE": "BC",
    "MANITOBA": "MB",
    "NEW BRUNSWICK": "NB",
    "NEWFOUNDLAND": "NL",
    "NEWFOUNDLAND AND LABRADOR": "NL",
    "NORTHWEST TERRITORIES": "NT",
    "NOVA SCOTIA": "NS",
    "NOUVEAU-BRUNSWICK": "NB",
    "NOUVELLE-ECOSSE": "NS",
    "NUNAVUT": "NU",
    "ONTARIO": "ON",
    "PRINCE EDWARD ISLAND": "PE",
    "QUEBEC": "QC",
    "SASKATCHEWAN": "SK",
    "TERRE-NEUVE": "NL",
    "TERRE-NEUVE-ET-LABRADOR": "NL",
    "TERRITOIRES DU NORD-OUEST": "NT",
    "YUKON": "YT",
}
_ACCENTS = str.maketrans("ÉÈÊÎÔÛÇÀ", "EEEIOUCA")

EXT_TO_MEDIA_TYPE = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}

KNOWLEDGE_EXTRACTOR_INSTRUCTION = """\
<task>
You are an assistant that verifies documents. Your task is to extract specific fields information from the image. Please do not make up any values.
</task>
 
<instructions>
1. Use the image and the OCR result as reference for determining the content.
    <ocr_result>
    {merged_ocr_result}
    </ocr_result>
    Each element in OCR result is an object containing:
    - text: Extracted text
    - box: Bounding box of the text in the relative coordinates [left, top, width, height]
2. Use HTML tables as references for identifying the layout and structure of the data.
    - HTML tables may contain incorrect or incomplete content and structure. Always use the image as the source of truth.
    - If the data is split across multiple tables, merge them before calculation to avoid missing items.
    <html_tables>
    {html_tables}
    </html_tables>
3. For each of the following fields:
    - If it is present, provide the corresponding content or information.
    - Field labels are examples; match printed labels by meaning (abbreviations, punctuation, language).
    - Do not infer any value for empty fields; if it is not present, set the value to "".
    - For masked/redacted fields (e.g. "***838"), if the full value cannot be determined, set the value to "".
    - The document may be in French. Recognize abbreviated French headers for the current-period vs. year-to-date columns, e.g. "Montants Cour."/"Mont. Cour." = current period, "Montants Acc."/"Mont. Acc." = year-to-date.
    {field_instructions}
4. Normalize values as follows:
    - Empty or missing fields: set the value to "" (an empty string). Never use "0" or "0.00" as a placeholder for a field that is actually blank.
    - If the document itself prints "0", "0.00", or ".00" for a field, report that printed value as-is; do not change a genuinely printed zero to "".
    - Date fields: output in YYYYMMDD format.
    - Monetary/numeric fields: output as a plain decimal string with no "$" and no thousands separators (e.g. "$1,234.56" -> "1234.56"). Always positive; ignore any negative sign, minus, or parentheses-as-negative shown in the source.
</instructions>

<example_values>
{{
    "Start_Date": "20240101",
    "Employee_Address": "1234 Main St, Toronto, ON",
    "Current_Gross_Pay": "1234.56",
    "Current_EI": ""
}}
</example_values>

<output_format>
Before calling the tool, think and check each value against the image.
Call the `extract_paystub_fields` tool exactly once with the extracted field values.
</output_format>
"""

PAYSTUB_FIELDS = [
    {"field_name": "Employer_Name", "description": "The employer or company name, exactly as printed on the page (header, footer, fine print near the bottom, or elsewhere) — report it even when it has no corporate suffix (e.g. \"Peak Construction Group\" is a valid, complete value on its own). Only prefer a different name when TWO different names for the same employer both appear on the page and conflict: a shortened/recognizable consumer brand or logo mark (e.g. Walmart, Desjardins) versus a fuller registered legal name printed elsewhere (e.g. \"Wal-Mart Canada Corp\", \"9488-5605 Québec inc.\") — in that case, record the fuller legal name, not the brand. Never leave this blank merely because the printed name lacks a suffix like Inc./Ltd./Corp.; a plain company name is still a valid value. The employer may be a company, government, agency, or other entity; if a formal corporate name cannot be found, use the prominently identified entity when it can reasonably be recognized as the employer."},
    {"field_name": "Employee_Address", "description": "The employee's full address. Also referred to as customer address."},
    {"field_name": "Current_Regular_Pay", "description": "Current amount for standard, regular pay or salary. Do not use a value from a dedicated Rate or Taux column, and do not use a bare \"GAINS\" summary-table total (French for total earnings, not a specific pay type). A pay-type label containing \"Rate\", such as \"Monthly Regular Rate\", may still identify regular salary; when it does, extract the associated current amount. First look for \"Regular\", \"Regular Pay\", \"Regular Earnings\", \"Regular Time\", or the French \"HRES REGU\" (Heures Régulières), including labels that also contain \"Rate\". If none are found, use the first available alternative pay type: Salary, Hourly Wage, Gross Salary (or French: Salaire Brut), Commission, Overtime, Shift Premium, Bank Stat, Maternity Top-Up, Bonus, or similar pay type labels. Prefer any regular-pay row over Bonus or another fallback pay type. Report the value of the first matching label found."},
    {"field_name": "YTD_Regular_Pay", "description": "Year-to-date amount for standard, regular pay or salary. Do not use a value from a dedicated Rate or Taux column, and do not use a bare \"GAINS\" summary-table total (French for total earnings, not a specific pay type). A pay-type label containing \"Rate\", such as \"Monthly Regular Rate\", may still identify regular salary; when it does, extract the associated year-to-date amount. First look for \"Regular\", \"Regular Pay\", \"Regular Earnings\", \"Regular Time\", or the French \"HRES REGU\" (Heures Régulières), including labels that also contain \"Rate\". If none are found, use the first available alternative pay type: Salary, Hourly Wage, Gross Salary (or French: Salaire Brut), Commission, Overtime, Shift Premium, Bank Stat, Maternity Top-Up, Bonus, or similar pay type labels. Prefer any regular-pay row over Bonus or another fallback pay type. Report the value of the first matching label found."},
    {"field_name": "YTD_CPP_QPP", "description": "Year-to-date employee's CPP or QPP deduction. May appear as Government Pension, or in French as R.R.Q. (Régie des rentes du Québec). Report only the base CPP/QPP row. If the document lists a separate CPP2/QPP2 second-contribution row, do not include it or add it to this value. RQAP, QPIP, and PPIP are separate parental-insurance deductions, not CPP/QPP; never use their values for this field."},
    {"field_name": "Current_CPP_QPP", "description": "Current period employee's CPP or QPP deduction. May appear as Government Pension, or in French as R.R.Q. (Régie des rentes du Québec). Report only the base CPP/QPP row. If the document lists a separate CPP2/QPP2 second-contribution row, do not include it or add it to this value. RQAP, QPIP, and PPIP are separate parental-insurance deductions, not CPP/QPP; never use their values for this field."},
    {"field_name": "CPP2_QPP2_Label", "description": "The exact label text of a separate CPP2/QPP2 (second/additional CPP or QPP contribution) row, when one is printed anywhere in the document as its own distinct line item, separate from the base CPP/QPP row. Search the ENTIRE document, not just the table/section that contains the base CPP/QPP row — a CPP2/QPP2 row may be printed under a different section heading (e.g. a \"Taxes\" or \"Withholdings\" table instead of \"Deductions\"). Report the label even when that row's Current/YTD amounts are blank or zero. May appear as CPP2, QPP2, \"CPP Second Contrib.\", \"Enhanced CPP\", \"CP2 / QP2\", or similar. A generic pension-plan row without a CPP/QPP keyword (e.g. \"Defined Cont. Pension\", \"Registered Pension Plan\") is NOT this row. RQAP, QPIP, and PPIP are separate parental-insurance deductions, not CPP2/QPP2; never use their values for this field. If no such separate row exists anywhere in the document, set to \"\"."},
    {"field_name": "Current_CPP2_QPP2", "description": "Current period amount of the row identified in CPP2_QPP2_Label. Set to \"\" when that row's current-period cell is blank, or when CPP2_QPP2_Label is \"\"."},
    {"field_name": "YTD_CPP2_QPP2", "description": "Year-to-date amount of the row identified in CPP2_QPP2_Label. Set to \"\" when that row's YTD cell is blank, or when CPP2_QPP2_Label is \"\"."},
    {"field_name": "YTD_EI", "description": "Year-to-date employee's (EE) EI deduction, labeled EI, Employment Insurance, or Assurance-emploi (may be abbreviated ASS-EMPLOI, ASS. EMPLOI, or AE). OCR often misreads \"EI\" as \"El\" — treat it as EI. When the document prints both an employee (EE) amount and a separate employer (ER) amount, use only the EE/employee value; never use the ER/employer value. RQAP, QPIP, and PPIP are separate parental-insurance deductions, not EI; never use their values for this field. Never borrow a value from a different-labeled row (e.g. Federal Tax, CPP/QPP); if no EI row exists, set to \"\"."},
    {"field_name": "Current_EI", "description": "Current period employee's (EE) EI deduction, labeled EI, Employment Insurance, or Assurance-emploi (may be abbreviated ASS-EMPLOI, ASS. EMPLOI or AE). OCR often misreads \"EI\" as \"El\" — treat it as EI. When the document prints both an employee (EE) amount and a separate employer (ER) amount, use only the EE/employee value; never use the ER/employer value. RQAP, QPIP, and PPIP are separate parental-insurance deductions, not EI; never use their values for this field. Never borrow a value from a different-labeled row (e.g. Federal Tax, CPP/QPP); if no EI row exists, set to \"\"."},
    {"field_name": "Current_Total_Deductions", "description": "The current-period TOTAL DEDUCTIONS amount exactly as printed on the document's own summary line (e.g. a \"Total Deductions\", \"Payroll Deductions\", or bottom summary row labeled \"TOTAL DEDUCTIONS\"; French \"Retenues totales\"). This is a single printed total covering all deductions, NOT a named category subtotal such as \"Taxes\", \"Pre-Tax Deductions\", \"Post-Tax Deductions\", \"Benefits\", or \"Adjustments to Net Pay\", even when that subtotal equals the sum of statutory deductions (CIT/Federal Tax/CPP/EI). Do not compute the value yourself. If no printed total exists, set to \"\"."},
    {"field_name": "YTD_Total_Deductions", "description": "The year-to-date TOTAL DEDUCTIONS amount exactly as printed on the document's own YTD summary line (same label and row as Current_Total_Deductions, YTD column). This must be a single printed total covering all deductions, NOT a named category subtotal such as \"Taxes\", \"Pre-Tax Deductions\", \"Post-Tax Deductions\", \"Benefits\", or \"Adjustments to Net Pay\", and NOT a computed value. If no printed YTD total exists, set to \"\"."},
    {"field_name": "Current_Gross_Pay", "description": "The current-period GROSS PAY amount exactly as printed on the document's own summary line (e.g. a row labeled Gross, Taxable Gross, TOTAL GROSS, or TOTAL EARNINGS; French Salaire Brut). When both TOTAL EARNINGS and TOTAL GROSS are printed, use TOTAL GROSS. Do not compute the value yourself. If no printed total exists, set to \"\"."},
    {"field_name": "YTD_Gross_Pay", "description": "The year-to-date GROSS PAY amount exactly as printed on the document's own YTD summary line (same label and row as Current_Gross_Pay, YTD column). When both TOTAL EARNINGS and TOTAL GROSS are printed, use TOTAL GROSS. Do not compute the value yourself. If no printed YTD total exists, set to \"\"."},
    {"field_name": "Current_Net_Pay", "description": "Current period net pay, the amount actually paid out. May appear as Net Pay, Net Amount. Do not compute the value yourself. If no printed value exists, set to \"\"."},
    {"field_name": "YTD_Net_Pay", "description": "Year-to-date net pay, the cumulative amount actually paid out. May appear as YTD Net Pay, YTD Net Amount. Do not compute the value yourself. If no printed YTD net pay exists, set to \"\"."},
    {"field_name": "Start_Date", "description": "Start Date of Pay Period."},
    {"field_name": "End_Date", "description": "End Date of Pay Period."},
    {"field_name": "Pay_Date", "description": "Pay date for the pay period. May also appear as: Advice Date, Payment Date, Cheque Date, Deposit Date."},
]

# Fields the model must report as a plain non-negative decimal string (see
# KNOWLEDGE_EXTRACTOR_INSTRUCTION step 4). The model doesn't reliably honor that
# instruction on its own, so _normalize_monetary_fields enforces it deterministically.
_MONETARY_FIELD_NAMES = frozenset({
    "Current_Regular_Pay",
    "YTD_Regular_Pay",
    "YTD_CPP_QPP",
    "Current_CPP_QPP",
    "Current_CPP2_QPP2",
    "YTD_CPP2_QPP2",
    "YTD_EI",
    "Current_EI",
    "Current_Total_Deductions",
    "YTD_Total_Deductions",
    "Current_Gross_Pay",
    "YTD_Gross_Pay",
    "Current_Net_Pay",
    "YTD_Net_Pay",
})


def _complete_shape(schema: dict) -> None:
    """Advertise every field as required to the model, while validation stays lenient."""
    schema["required"] = [field["field_name"] for field in PAYSTUB_FIELDS]
    schema["additionalProperties"] = False


# Tool schema the model is forced to fill. Missing fields default to "" so the last
# attempt can accept an incomplete reply; `model_fields_set` still reveals what was omitted.
ExtractionResult = create_model(
    EXTRACTION_TOOL_NAME,
    __doc__="Record the extracted paystub field values.",
    __config__=ConfigDict(json_schema_extra=_complete_shape),
    **{field["field_name"]: (str, "") for field in PAYSTUB_FIELDS},
)


class PreRunHook(GraphHook):
    """Validate request inputs, build page map, extract tables via Textract, and extract knowledge."""

    def attempt(self) -> HookResult:
        result_dir_str, documents = self._validate_inputs()

        result_dir = Path(result_dir_str)
        page_map = self._build_page_map(documents)
        html_tables = self._table_to_html(page_map, result_dir)
        knowledge = self._knowledge_extraction(page_map, html_tables)

        return HookResult(
            memory=MemoryDocumentUpdate(
                predefined_variable_updates={
                    "page_map": MemoryVariableUpdate(value=page_map),
                    "html_table": MemoryVariableUpdate(value=html_tables),
                    "document_fields": MemoryVariableUpdate(value=knowledge),
                },
            ),
        )

    def _validate_inputs(self) -> tuple[str, list[dict]]:
        """Parse request JSON and validate all required fields."""
        request = self.workspace.request_record
        request_text = request.get("text", "").strip()
        failures: list[str] = []

        # --- Parse request text as JSON ---
        parsed_input = None
        if request_text:
            try:
                parsed_input = json.loads(request_text)
                if not isinstance(parsed_input, dict):
                    failures.append("Request text must be a JSON object.")
                    parsed_input = None
            except json.JSONDecodeError as e:
                failures.append(f"Request text is not valid JSON: {e}")

        if parsed_input is None:
            raise HookError(
                f"Input validation FAILED: {'; '.join(failures)}."
            )

        # --- Validate result_dir ---
        result_dir_str = parsed_input.get("result_dir")
        if not result_dir_str:
            failures.append("result_dir is required.")
        elif not isinstance(result_dir_str, str) or not result_dir_str.strip():
            failures.append("result_dir must be a non-empty string.")

        # --- Validate documents ---
        documents = request.get("documents", [])
        if not documents or not isinstance(documents, list):
            failures.append("documents is required and must be a non-empty list.")
        else:
            for i, doc in enumerate(documents):
                if not isinstance(doc, dict):
                    failures.append(f"documents[{i}] must be a dict.")
                    continue
            try:
                self.workspace.require_request_documents()
            except Exception as exc:
                failures.append(str(exc))

        if failures:
            raise HookError(
                f"Input validation FAILED: {'; '.join(failures)}."
            )

        return result_dir_str, documents

    # --- Functions to analyze documents and fetch data --- #
    def _build_page_map(self, documents: list[dict]) -> dict[str, dict[str, str | None]]:
        """Group documents by stem into page_N -> {img, ocr} entries."""
        IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
        OCR_EXTS = {".tsv"}

        stems: dict[str, dict[str, str | None]] = {}
        for doc in documents:
            name = doc["name"]
            source_path = doc.get("source_path")
            stem = Path(name).stem
            ext = Path(name).suffix.lower()
            if stem not in stems:
                stems[stem] = {"img": None, "ocr": None}
            if ext in IMAGE_EXTS:
                stems[stem]["img"] = source_path
            elif ext in OCR_EXTS:
                stems[stem]["ocr"] = source_path

        page_map: dict[str, dict[str, str | None]] = {}
        for idx, stem in enumerate(sorted(stems), start=0):
            page_map[f"page_{idx}"] = stems[stem]
        return page_map

    def _table_to_html(self, page_map: dict, result_dir: Path) -> str:
        """Run Textract on each page image in parallel, save .html files, return combined markdown."""
        extractor = Textractor(region_name="us-east-1")
        features = [
            TextractFeatures.LAYOUT,
            TextractFeatures.TABLES,
            TextractFeatures.FORMS,
            TextractFeatures.SIGNATURES,
        ]

        def _process_page(page_key: str) -> tuple[str, str]:
            page = page_map[page_key]
            img_ref = page.get("img")
            if not img_ref:
                return page_key, ""
            image_bytes = Path(img_ref).read_bytes()
            image = Image.open(io.BytesIO(image_bytes))
            try:
                document = extractor.analyze_document(
                    file_source=image, features=features, save_image=True,
                )
                html = document.tables.to_html() if document.tables else ""
            except Exception as exc:
                logger.warning("Textract failed for %s: %s", page_key, exc)
                html = ""
            if html and page.get("ocr"):
                html = _reconcile_table_numbers(html, _ocr_number_tokens(page["ocr"]))
            if html:
                html = _normalize_numeric_cells(html)

            # Save the HTML to a file in result_dir if available. Don't save when Textract failed.
            if html:
                img_stem = Path(img_ref).stem
                html_path = result_dir / f"{img_stem}.html"
                html_path.parent.mkdir(parents=True, exist_ok=True)
                html_path.write_text(html, encoding="utf-8")
            else:
                # If Textract failed, return a placeholder HTML comment instead of an empty string
                html = f"<!-- Textract failed, html not available for this page -->"
            return page_key, html

        results: dict[str, str] = {}
        # Paystubs are almost always a single page. Running the sole page inline avoids a
        # ThreadPoolExecutor teardown race ("cannot schedule new futures after interpreter
        # shutdown") seen when trials finish near interpreter shutdown. Use the pool only
        # when there is genuine multi-page work to parallelize.
        if len(page_map) <= 1:
            for key in page_map:
                page_key, html = _process_page(key)
                results[page_key] = html
        else:
            with ThreadPoolExecutor(max_workers=MAX_TEXTRACT_WORKERS) as executor:
                futures = {
                    executor.submit(_process_page, key): key
                    for key in page_map
                }
                for future in as_completed(futures):
                    page_key, html = future.result()
                    results[page_key] = html

        # Combine in page_map key order
        parts: list[str] = []
        for key in page_map:
            html = results.get(key, "")
            if html:
                parts.append(f"#### {key}\n{html}")
        return "\n\n".join(parts)

    def _knowledge_extraction(self, page_map: dict, html_tables: str) -> dict:
        """Call the configured hook model with images + prompt, return the extracted field dict."""
        # Build the prompt with merged OCR results, HTML tables, and field instructions
        ocr_by_page = self._build_ocr_by_page(page_map)
        field_instructions = self._format_field_instructions(PAYSTUB_FIELDS)
        prompt = KNOWLEDGE_EXTRACTOR_INSTRUCTION.format(
            merged_ocr_result=json.dumps(ocr_by_page, ensure_ascii=False),
            html_tables=html_tables,
            field_instructions=field_instructions,
        )

        # Build content blocks for each page's image
        content_blocks: list[dict] = []
        for page_key, page in page_map.items():
            img_ref = page.get("img")
            if not img_ref:
                continue
            ext = Path(img_ref).suffix.lower()
            media_type = EXT_TO_MEDIA_TYPE.get(ext)
            if not media_type:
                logger.warning(
                    "Unsupported image format %s for %s; skipping",
                    ext,
                    page_key,
                )
                continue
            encoded = base64.b64encode(Path(img_ref).read_bytes()).decode("ascii")
            content_blocks.append({
                "type": "image",
                "source": {"type": "base64", "media_type": media_type, "data": encoded},
            })

        content_blocks.append({"type": "text", "text": prompt})

        messages = [HumanMessage(content=content_blocks)]

        # Force the model to call a tool whose schema requires every field, so bound
        # tool-choice enforcement — not just prompt compliance — enforces complete output shape.
        field_names = [field["field_name"] for field in PAYSTUB_FIELDS]

        def validate(result: BaseModel, is_last_attempt: bool) -> dict:
            # model sometimes writes an empty value as the two-character string '""'.
            knowledge = {
                name: "" if isinstance(value, str) and value.strip() in ('""', "''") else value
                for name, value in result.model_dump().items()
            }
            missing = [name for name in field_names if name not in result.model_fields_set]
            if missing and not is_last_attempt:
                raise ValueError(f"Model omitted required fields: {', '.join(missing)}")
            if missing:
                logger.warning(
                    "Final paystub extraction attempt omitted fields; "
                    "filling with empty strings: %s",
                    ", ".join(missing),
                )
            knowledge["Province"] = _resolve_province(knowledge, page_map, html_tables)
            return _normalize_monetary_fields(knowledge)

        # No max_tokens override: the configured hook model already carries its own
        # max_tokens, which must stay above any extended-thinking budget_tokens it
        # also carries (Bedrock rejects max_tokens <= thinking.budget_tokens).
        return self.invoke_base_model(
            messages,
            ExtractionResult,
            max_attempts=MAX_EXTRACTION_ATTEMPTS,
            validate=validate,
        )

    # --- Functions to build _knowledge_extraction's prompt --- #
    def _format_field_instructions(self, fields: list[dict]) -> str:
        """Format the field list into numbered instruction lines."""
        lines = []
        for field in fields:
            name = field.get("field_name", "")
            desc = field.get("description", "")
            lines.append(f"    • {name}: {desc}" if desc else f"    • {name}")
        return "\n".join(lines)

    def _build_ocr_by_page(self, page_map: dict) -> dict[str, list[dict]]:
        """Read and merge OCR TSV for each page, grouped by page key."""
        ocr_by_page: dict[str, list[dict]] = {}
        for page_key, page in page_map.items():
            ocr_ref = page.get("ocr")
            if not ocr_ref:
                logger.warning("No OCR for %s; skipping", page_key)
                continue
            data = Path(ocr_ref).read_bytes()
            df = pd.read_csv(io.BytesIO(data), sep="\t")
            ocr_by_page[page_key] = self._get_merged_ocr_by_block(df)
        return ocr_by_page
    
    def _get_merged_ocr_by_block(
        self,
        df: pd.DataFrame,
        conf_threshold: float = 50,
        filter_tag: list | None = None,
    ) -> list[dict]:
        """Merge OCR rows by block_num, filtering by confidence and tags."""
        if filter_tag is None:
            filter_tag = []

        required_cols = {"block_num", "word_num", "text", "left", "top", "width", "height", "conf"}
        if not required_cols.issubset(df.columns):
            raise ValueError(f"OCR TSV must contain columns: {required_cols - set(df.columns)}")

        df = df.copy()

        # If 'tag' column is missing, create it from 'predict' column
        if "tag" not in df.columns and "predict" in df.columns:
            df["tag"] = df["predict"]

        df["text"] = df["text"].fillna("").astype(str)
        df = df[df["text"].str.strip() != ""]

        df["conf"] = pd.to_numeric(df["conf"], errors="coerce")
        df = df.dropna(subset=["conf"])

        # Consistent tag assignment per unique text
        if "tag" in df.columns:
            df["text_lower"] = df["text"].str.lower()
            tag_map = (
                df[["text_lower", "tag"]]
                .dropna()
                .drop_duplicates()
                .set_index("text_lower")["tag"]
                .to_dict()
            )
            df["tag"] = df["text_lower"].map(tag_map).fillna(df["tag"])

        merged_data: list[dict] = []
        for _, group_df in df.groupby("block_num"):
            if group_df.empty or group_df["conf"].min() < conf_threshold:
                continue
            if filter_tag and "tag" in group_df.columns and group_df["tag"].isin(filter_tag).any():
                continue

            group_df = group_df.sort_values("word_num")
            merged_text = " ".join(group_df["text"].str.strip().tolist())
            if not re.search(r"[a-zA-Z0-9]", merged_text):
                continue

            left = group_df.iloc[0]["left"]
            top = group_df["top"].min()
            right = (group_df["left"] + group_df["width"]).max()
            bottom = (group_df["top"] + group_df["height"]).max()
            merged_data.append({
                "text": merged_text,
                "box": [
                    float(round(left, 3)),
                    float(round(top, 3)),
                    float(round(right - left, 3)),
                    float(round(bottom - top, 3)),
                ],
            })

        return merged_data


_NUMBER = re.compile(r"(?<![\w.,])[\d.,]*\d[\d.,]*(?!\w)")
_SEPARATOR = re.compile(r"[.,]")


def _ocr_number_tokens(ocr_path: str) -> set[str]:
    """Number tokens printed in the OCR TSV."""
    frame = pd.read_csv(ocr_path, sep="\t", dtype=str, keep_default_na=False)
    return {token for text in frame["text"] for token in _NUMBER.findall(text)}


def _reconcile_table_numbers(html: str, ocr_tokens: set[str]) -> str:
    """Fix table numbers whose '.'/',' placement differs from the one OCR word with the same digits."""
    by_digits: dict[str, set[str]] = {}
    for token in ocr_tokens:
        if _SEPARATOR.search(token):
            by_digits.setdefault(re.sub(r"\D", "", token), set()).add(token)

    def fix_token(match: re.Match) -> str:
        token = match.group(0)
        if token in ocr_tokens or not _SEPARATOR.search(token):
            return token
        candidates = by_digits.get(re.sub(r"\D", "", token), set())
        return next(iter(candidates)) if len(candidates) == 1 else token

    def fix_cell(match: re.Match) -> str:
        return match.group(1) + _NUMBER.sub(fix_token, match.group(2)) + match.group(3)

    return re.sub(r"(<t[dh][^>]*>)(.*?)(</t[dh]>)", fix_cell, html, flags=re.S)


_ANNOTATED_NUMBER = re.compile(r"(?P<lead>[=+-]?)\s*(?P<num>\d[\d.,]*)\s*(?P<trail>[=+-]?)\s*(?P<code>CAD|USD|EUR|GBP)?")
_DATE_LEGEND = re.compile(r"(?P<date>\d[\d.,/-]*)\s+(?:[A-Za-z]/[A-Za-z]\s*){2,}")


def _clean_numeric_cell(text: str) -> str:
    """Reduce a number or date cell carrying only formatting marks to its bare value; other text is kept."""
    cell = text.strip()
    match = _DATE_LEGEND.fullmatch(cell)
    if match:
        return match.group("date")
    match = _ANNOTATED_NUMBER.fullmatch(cell)
    if match and (match.group("lead") or match.group("trail") or match.group("code")):
        negative = "-" in (match.group("lead") + match.group("trail"))
        return ("-" if negative else "") + match.group("num")
    return text


def _normalize_numeric_cells(html: str) -> str:
    """Strip operators, currency codes and date-format legends that Textract keeps inside value cells."""
    return re.sub(
        r"(<t[dh][^>]*>)(.*?)(</t[dh]>)",
        lambda match: match.group(1) + _clean_numeric_cell(match.group(2)) + match.group(3),
        html,
        flags=re.S,
    )


def _normalize_monetary_fields(knowledge: dict) -> dict:
    """Return knowledge with any negative sign stripped from monetary fields."""

    for name in _MONETARY_FIELD_NAMES:
        if name in knowledge:
            knowledge[name] = _to_positive_decimal(knowledge[name])
    return knowledge


def _to_positive_decimal(value: object) -> str:
    """Return value as a bare non-negative decimal string ("" stays "")."""

    text = str(value).strip()
    if not text:
        return text
    return text.strip("()").lstrip("-").replace("$", "").replace(",", "").strip()


def _resolve_province(knowledge: dict, page_map: dict, html_tables: str = "") -> str:
    """Resolve one Canadian province for all downstream paystub checks."""

    employee_address = str(knowledge.get("Employee_Address", "")).strip()
    employee_ocr = _tagged_ocr_text(page_map, "EMPLOYEE_ADDRESS")
    employee_provinces = _province_codes_in(f"{employee_address} {employee_ocr}")
    if len(employee_provinces) == 1:
        return employee_provinces.pop()
    if len(employee_provinces) > 1:
        return ""

    explicit_provinces = _payroll_province_indicators(_all_ocr_text(page_map))
    if len(explicit_provinces) == 1:
        return explicit_provinces.pop()
    if explicit_provinces:
        return ""

    html_provinces = _province_names_in(html_tables)
    if len(html_provinces) == 1:
        return html_provinces.pop()
    if html_provinces:
        return ""
    if employee_address or employee_ocr:
        return ""

    company_provinces = _province_codes_in(
        _tagged_ocr_text(page_map, "COMPANY_ADDRESS")
    )
    return company_provinces.pop() if len(company_provinces) == 1 else ""


def _province_names_in(text: str) -> set[str]:
    normalized = text.upper().translate(_ACCENTS)
    return {
        code
        for name, code in _PROVINCE_NAMES.items()
        if re.search(rf"\b{re.escape(name)}\b", normalized)
    }


def _province_codes_in(text: str) -> set[str]:
    normalized = text.upper().translate(_ACCENTS)
    provinces = {
        code
        for name, code in _PROVINCE_NAMES.items()
        if re.search(rf"\b{re.escape(name)}\b", normalized)
    }
    provinces.update(
        code for code in _PROVINCE_CODES if re.search(rf"\b{code}\b", normalized)
    )
    return provinces


def _payroll_province_indicators(text: str) -> set[str]:
    normalized = text.upper().translate(_ACCENTS)
    provinces: set[str] = set()
    if re.search(r"\bR\.?\s*R\.?\s*Q\.?\b|\bR\.?\s*Q\.?\s*A\.?\s*P\.?\b", normalized):
        provinces.add("QC")
    for code in _PROVINCE_CODES:
        if re.search(
            rf"(?:PIT|PROVINC(?:E|IAL)\s+INCOME\s+TAX)[^\n]{{0,24}}\b{code}\b",
            normalized,
        ):
            provinces.add(code)
    return provinces


def _tagged_ocr_text(page_map: dict, tag: str) -> str:
    return " ".join(
        row["text"]
        for row in _ocr_rows(page_map)
        if row["tag"] == tag and row["text"]
    )


def _all_ocr_text(page_map: dict) -> str:
    return "\n".join(row["text"] for row in _ocr_rows(page_map) if row["text"])


def _ocr_rows(page_map: dict) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for page in page_map.values():
        ocr_ref = page.get("ocr") if isinstance(page, dict) else None
        if not ocr_ref or not Path(ocr_ref).exists():
            continue
        frame = pd.read_csv(ocr_ref, sep="\t", dtype=str, keep_default_na=False)
        tag_column = "tag" if "tag" in frame.columns else "predict"
        for _, row in frame.iterrows():
            rows.append({
                "text": str(row.get("text", "")).strip(),
                "tag": str(row.get(tag_column, "")).strip(),
            })
    return rows
