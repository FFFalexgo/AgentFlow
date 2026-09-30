"""Pre-run hook for paystub_standard: input validation, page map, Textract table extraction, and knowledge extraction."""

import io
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
from PIL import Image
from textractor import Textractor
from textractor.data.constants import TextractFeatures

from aws_service.bedrock import create_bedrock_client
from aws_service.settings import AWSSettings
from executor.hook import GraphHook, Hook, HookError, HookResult

MODEL_ID = "us.anthropic.claude-sonnet-5"
MAX_EXTRACTION_ATTEMPTS = 3
MAX_TEXTRACT_WORKERS = 5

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

EXT_TO_FORMAT = {
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
    ".png": "png",
    ".gif": "gif",
    ".webp": "webp",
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
2. For each of the following fields:
    - Do not infer any value for empty fields.
    - If it is present, provide the corresponding content or information.
    - If it is not present, set the value to "".
    - For masked/redacted fields (e.g. "***838"), if the full value cannot be determined, set the value to "".
    {field_instructions}
3. Output as follows:
    - Only output the fields stated in the instrctions, do not include any other fields stated in example_output.
    - If any field is not present or empty, set the value to "".
    - Replace all spaces in keys with underscores "_".
    - Do not include parentheses"()" or the content inside them in keys.
    - For keys containing slashes "/", only keep the text before slash.    
    - Output date in YYYYMMDD format.
</instructions>
 
<example_output>
{{
    "Tax_Year": "2024",
    "Start_Date": "20240101",
    "Employee_Address": "1234 Main St, Toronto, ON",
}}
</example_output>

<output_format>
Return solely the JSON object without any additional explanations, comments, preamble, or formatting like backticks.
</output_format>
"""

PAYSTUB_FIELDS = [
    {"field_name": "Employer_Name", "description": "The employer or company name, exactly as printed on the page (header, footer, fine print near the bottom, or elsewhere) — report it even when it has no corporate suffix (e.g. \"Peak Construction Group\" is a valid, complete value on its own). Only prefer a different name when TWO different names for the same employer both appear on the page and conflict: a shortened/recognizable consumer brand or logo mark (e.g. Walmart, Desjardins) versus a fuller registered legal name printed elsewhere (e.g. \"Wal-Mart Canada Corp\", \"9488-5605 Québec inc.\") — in that case, record the fuller legal name, not the brand. Never leave this blank merely because the printed name lacks a suffix like Inc./Ltd./Corp.; a plain company name is still a valid value. The employer may be a company, government, agency, or other entity; if a formal corporate name cannot be found, use the prominently identified entity when it can reasonably be recognized as the employer."},
    {"field_name": "Employee_Address", "description": "The employee's full address. Also referred to as customer address."},
    {"field_name": "Current_Regular_Pay", "description": "Current amount for standard, regular pay or salary. Do not use a value from a dedicated Rate or Taux column. A pay-type label containing \"Rate\", such as \"Monthly Regular Rate\", may still identify regular salary; when it does, extract the associated current amount. First look for \"Regular\", \"Regular Pay\", \"Regular Earnings\", or \"Regular Time\", including labels that also contain \"Rate\". If none are found, use the first available alternative pay type: Salary, Hourly Wage, Gross Salary (or French: Salaire Brut), Commission, Overtime, Shift Premium, Bank Stat, Maternity Top-Up, Bonus, or similar pay type labels. Prefer any regular-pay row over Bonus or another fallback pay type. Report the value of the first matching label found."},
    {"field_name": "YTD_Regular_Pay", "description": "Year-to-date amount for standard, regular pay or salary. Do not use a value from a dedicated Rate or Taux column. A pay-type label containing \"Rate\", such as \"Monthly Regular Rate\", may still identify regular salary; when it does, extract the associated year-to-date amount. First look for \"Regular\", \"Regular Pay\", \"Regular Earnings\", or \"Regular Time\", including labels that also contain \"Rate\". If none are found, use the first available alternative pay type: Salary, Hourly Wage, Gross Salary (or French: Salaire Brut), Commission, Overtime, Shift Premium, Bank Stat, Maternity Top-Up, Bonus, or similar pay type labels. Prefer any regular-pay row over Bonus or another fallback pay type. Report the value of the first matching label found."},
    {"field_name": "YTD_CPP_QPP", "description": "Year-to-date CPP or QPP deduction. May appear as Government Pension. Report only the base CPP/QPP row. If the document lists a separate CPP2/QPP2 second-contribution row, do not include it or add it to this value."},
    {"field_name": "Current_CPP_QPP", "description": "Current period CPP or QPP deduction. May appear as Government Pension. Report only the base CPP/QPP row. If the document lists a separate CPP2/QPP2 second-contribution row, do not include it or add it to this value."},
    {"field_name": "YTD_EI", "description": "Year-to-date EI deduction. RQAP, QPIP, and PPIP are parental-insurance deductions, not EI; never use their values for this field, and continue searching for a separately labeled EI, Employment Insurance, or Assurance-emploi row."},
    {"field_name": "Current_EI", "description": "Current period EI deduction. RQAP, QPIP, and PPIP are parental-insurance deductions, not EI; never use their values for this field, and continue searching for a separately labeled EI, Employment Insurance, or Assurance-emploi row."},
    {"field_name": "Current_Net_Pay", "description": "Current period net pay, the amount actually paid out. May appear as Net Pay, Net Amount."},
    {"field_name": "YTD_Net_Pay", "description": "Year-to-date net pay, the cumulative amount actually paid out. May appear as YTD Net Pay, YTD Net Amount."},
    {"field_name": "Start_Date", "description": "Start Date of Pay Period."},
    {"field_name": "End_Date", "description": "End Date of Pay Period."},
    {"field_name": "Pay_Date", "description": "Pay date for the pay period. May also appear as: Advice Date, Payment Date, Cheque Date, Deposit Date."},
    {"field_name": "Current_Total_Deductions", "description": "The current-period TOTAL DEDUCTIONS amount exactly as printed on the document's own summary line (e.g. a \"Total Deductions\", \"Payroll Deductions\", or bottom summary row labeled \"TOTAL DEDUCTIONS\"; French \"Retenues totales\"). This is a single printed total covering all deductions, NOT a named category subtotal such as \"Taxes\", \"Pre-Tax Deductions\", \"Post-Tax Deductions\", \"Benefits\", or \"Adjustments to Net Pay\", even when that subtotal equals the sum of statutory deductions (CIT/Federal Tax/CPP/EI). Do not compute the value yourself. If no printed total exists, set to \"\"."},
    {"field_name": "YTD_Total_Deductions", "description": "The year-to-date TOTAL DEDUCTIONS amount exactly as printed on the document's own YTD summary line (same label and row as Current_Total_Deductions, YTD column). This must be a single printed total covering all deductions, NOT a named category subtotal such as \"Taxes\", \"Pre-Tax Deductions\", \"Post-Tax Deductions\", \"Benefits\", or \"Adjustments to Net Pay\", and NOT a computed value. If no printed YTD total exists, set to \"\"."},
]


class PreRunHook(GraphHook):
    """Validate request inputs, build page map, extract tables via Textract, and extract knowledge."""

    def attempt(self) -> HookResult:
        result_dir_str, documents = self._validate_inputs()

        result_dir = Path(result_dir_str)
        page_map = self._build_page_map(documents)
        html_tables = self._table_to_html(page_map, result_dir)
        knowledge = self._knowledge_extraction(page_map)
        memory_text = self._build_memory_text(page_map, html_tables, knowledge)

        return HookResult(
            summary=json.dumps(knowledge, ensure_ascii=False),
            memory=memory_text,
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
                print(f"[PreRunHook] WARNING: Textract failed for {page_key}: {exc}")
                html = ""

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

    def _knowledge_extraction(self, page_map: dict) -> dict:
        """Call Bedrock Converse with images + prompt, return parsed JSON dict."""
        client = create_bedrock_client(AWSSettings())

        # Build the prompt with merged OCR results and field instructions
        ocr_by_page = self._build_ocr_by_page(page_map)
        field_instructions = self._format_field_instructions(PAYSTUB_FIELDS)
        prompt = KNOWLEDGE_EXTRACTOR_INSTRUCTION.format(
            merged_ocr_result=json.dumps(ocr_by_page, ensure_ascii=False),
            field_instructions=field_instructions,
        )

        # Build content blocks for each page's image
        content_blocks: list[dict] = []
        for page_key, page in page_map.items():
            img_ref = page.get("img")
            if not img_ref:
                continue
            ext = Path(img_ref).suffix.lower()
            fmt = EXT_TO_FORMAT.get(ext)
            if not fmt:
                print(f"[PreRunHook] WARNING: unsupported image format {ext} for {page_key}, skipping")
                continue
            image_bytes = Path(img_ref).read_bytes()
            content_blocks.append({
                "image": {"format": fmt, "source": {"bytes": image_bytes}}
            })

        content_blocks.append({"text": prompt})

        messages = [{"role": "user", "content": content_blocks}]

        # Retry when the model fails to produce valid JSON output
        tracker = _DirectUsage()
        last_error: Exception | None = None
        for attempt in range(1, MAX_EXTRACTION_ATTEMPTS + 1):
            try:
                t0 = time.monotonic()
                response = client.converse(
                    modelId=MODEL_ID,
                    messages=messages,
                    inferenceConfig={"maxTokens": 4096},
                )
                elapsed_ms = int((time.monotonic() - t0) * 1000)
                tracker.add(response, elapsed_ms)
                content = response["output"]["message"]["content"]
                raw_text = next(
                    (block["text"] for block in content if "text" in block), None,
                )
                if raw_text is None:
                    raise ValueError(f"No text block in response: {content}")
                knowledge = self._string_to_json(raw_text)
                if not isinstance(knowledge, dict):
                    raise ValueError("Model response is not a JSON object")
                knowledge["Province"] = _resolve_province(knowledge, page_map)
                self._expose_usage(tracker)
                return knowledge
            except Exception as exc:
                last_error = exc
                print(f"[PreRunHook] Extraction attempt {attempt} failed: {exc}")

        self._expose_usage(tracker)
        raise HookError(
            f"Knowledge extraction failed after {MAX_EXTRACTION_ATTEMPTS} attempts: {last_error}"
        )

    @staticmethod
    def _string_to_json(json_string: str) -> dict:
        json_string = json_string.replace("```json\n", "")
        json_string = json_string.replace("\n```", "")
        json_string = json_string.replace(",\n}", "\n}")
        json_string = json_string.replace(",\n]", "\n]")
        return json.loads(json_string)
    
    def _expose_usage(self, tracker: "_DirectUsage") -> None:
        """Set internal state so the executor persists usage to node-history."""
        self._usage_callback = tracker  # type: ignore[assignment]
        self._agent_invoked = True
        self.model_id = MODEL_ID

    # --- Functions to fill pre-defined fields to memory --- #
    def _build_memory_text(
        self, page_map: dict, html_tables: str, knowledge: dict,
    ) -> str:
        """Fill all predefined variable slots in memory and return the text."""
        memory_path = self.workspace.memory_path
        memory_text = memory_path.read_text(encoding="utf-8")

        page_map_json = json.dumps(page_map, indent=2, ensure_ascii=False)
        knowledge_json = json.dumps(knowledge, indent=2, ensure_ascii=False)

        memory_text = self._fill_variable(memory_text, "page_map", page_map_json)
        memory_text = self._fill_variable(memory_text, "html_table", html_tables)
        memory_text = self._fill_variable(memory_text, "document_fields", knowledge_json)
        
        return memory_text

    @staticmethod
    def _fill_variable(memory_text: str, variable_name: str, value: str) -> str:
        """Fill a predefined variable's Value slot in memory markdown."""
        marker = f"### `{variable_name}`"
        idx = memory_text.find(marker)
        if idx == -1:
            raise ValueError(f"Variable {variable_name!r} not found in memory template")
        # Find "Value:\n\n" after the marker
        value_marker = "Value:\n\n"
        value_idx = memory_text.find(value_marker, idx)
        if value_idx == -1:
            raise ValueError(f"Value slot not found for variable {variable_name!r}")
        insert_pos = value_idx + len(value_marker)
        # Find the next section (### or ##) to know where the slot ends
        next_section = len(memory_text)
        for prefix in ("### ", "## "):
            pos = memory_text.find(prefix, insert_pos)
            if pos != -1 and pos < next_section:
                next_section = pos
        # Replace the slot content
        return memory_text[:insert_pos] + value + "\n\n" + memory_text[next_section:]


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
                print(f"[PreRunHook] WARNING: no OCR for {page_key}, skipping")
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


def _resolve_province(knowledge: dict, page_map: dict) -> str:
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
    if employee_address or employee_ocr:
        return ""

    company_provinces = _province_codes_in(
        _tagged_ocr_text(page_map, "COMPANY_ADDRESS")
    )
    return company_provinces.pop() if len(company_provinces) == 1 else ""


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


class _DirectUsage:
    """Accumulates Bedrock converse() usage; exposes snapshot() for the executor."""

    def __init__(self) -> None:
        self._input_tokens = 0
        self._output_tokens = 0
        self._cache_read_tokens = 0
        self._cache_write_tokens = 0
        self._model_latency_ms = 0
        self._call_latency_ms = 0

    def add(self, response: dict, call_latency_ms: int) -> None:
        usage = response.get("usage", {})
        self._input_tokens += usage.get("inputTokens", 0)
        self._output_tokens += usage.get("outputTokens", 0)
        self._cache_read_tokens += usage.get("cacheReadInputTokenCount", 0)
        self._cache_write_tokens += usage.get("cacheWriteInputTokenCount", 0)
        metrics = response.get("metrics", {})
        self._model_latency_ms += metrics.get("latencyMs", 0)
        self._call_latency_ms += call_latency_ms

    def snapshot(self) -> dict[str, int] | None:
        if self._input_tokens == 0 and self._output_tokens == 0:
            return None
        return {
            "input_tokens": self._input_tokens,
            "output_tokens": self._output_tokens,
            "cache_read_tokens": self._cache_read_tokens,
            "cache_write_tokens": self._cache_write_tokens,
            "model_latency_ms": self._model_latency_ms,
            "call_latency_ms": self._call_latency_ms,
        }
