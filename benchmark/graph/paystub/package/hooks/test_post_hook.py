"""Tests for the paystub_standard post-run hook validators.

Run from this directory:
    python -m pytest graph/paystub_standard/package/hooks/test_post_hook.py -v
"""

import post_hook as m


def _valid_result() -> dict:
    """Build a minimal valid paystub result covering all 11 rule keys."""
    field = lambda v: {"present": True, "value": v, "valid": True}
    calc = lambda expr, val: {"calculation": expr, "stated": val, "valid": True, "_sources": {}}
    return {
        "Expected_Fields": {
            "verification": {
                "Current_CPP_QPP": field("0"),
                "Current_EI": field("0"),
                "Current_Regular_Pay": field("1600.00"),
                "Employer_Name": field("Acme Corp"),
                "Pay_Date": field("20231120"),
                "YTD_CPP_QPP": field("3687.50"),
                "YTD_EI": field("1049.12"),
                "YTD_Regular_Pay": field("73843.75"),
                "_sources": {},
            },
            "rule": "The expected fields must be present.",
        },
        "Numerical_Fields": {
            "verification": {"This_Period_Regular": "amount", "_sources": {}},
            "rule": "Numerical fields should be amounts.",
        },
        "Current_Base_Pay": {"verification": calc("40.00 * 39.00 = 1560.00", 1560.00), "rule": "rate * hours"},
        "Current_Gross_Pay": {"verification": calc("1560.00 + 468.00 = 2028.00", 2028.00), "rule": "sum of earnings"},
        "YTD_Gross_Pay": {"verification": calc("73843.75 + 32588.29 = 109743.42", 109743.42), "rule": "sum of ytd earnings"},
        "Current_Total_Deductions": {"verification": calc("443.74 + 270.00 = 713.74", 713.74), "rule": "sum of deductions"},
        "YTD_Total_Deductions": {"verification": calc("26526.96 + 8294.62 = 34821.58", 34821.58), "rule": "sum of ytd deductions"},
        "Current_Net_Pay": {"verification": calc("2028.00 - 713.74 = 1314.26", 1314.26), "rule": "gross - deductions"},
        "YTD_Net_Pay": {"verification": calc("109743.42 - 34821.58 = 74921.84", 74921.84), "rule": "ytd gross - ytd deductions"},
        "EI": {
            "verification": {
                "Pay_Date": "20231120",
                "EI": {"Current": "0", "YTD": "1049.12", "Cap": "1049.12", "valid": True},
                "_sources": {},
            },
            "rule": "EI cap check.",
        },
        "CPP": {
            "verification": {
                "Province": "ON",
                "Pay_Date": "20231120",
                "YTD_Gross_Pay": "109743.42",
                "CPP": {"Current": "0", "YTD": "3867.50", "Cap": "3867.50", "valid": True},
                "CPP2": {"Current": "0", "YTD": "0", "Cap": "188", "valid": True, "note": ""},
                "_sources": {},
            },
            "rule": "CPP cap check.",
        },
    }


# --- Basic valid/invalid ---

def test_valid_result_has_no_errors():
    assert m._validate_result_structure(_valid_result()) == []


def test_missing_rule_key():
    result = _valid_result()
    del result["EI"]
    assert "Missing rule key: EI" in m._validate_result_structure(result)


def test_unexpected_extra_key():
    result = _valid_result()
    result["Bonus"] = {"verification": {}, "rule": ""}
    assert "Unexpected keys: Bonus" in m._validate_result_structure(result)


def test_empty_result_reports_all_missing():
    errors = m._validate_result_structure({})
    assert len(errors) == 11
    for key in m.RULE_KEYS:
        assert f"Missing rule key: {key}" in errors


# --- Rule/verification structure ---

def test_rule_must_be_str():
    result = _valid_result()
    result["Current_Base_Pay"]["rule"] = 123
    assert "Current_Base_Pay.rule must be a str" in m._validate_result_structure(result)


def test_verification_must_be_dict():
    result = _valid_result()
    result["EI"]["verification"] = "bad"
    assert "EI.verification must be a dict" in m._validate_result_structure(result)


def test_entry_must_be_dict():
    result = _valid_result()
    result["YTD_Net_Pay"] = "not a dict"
    assert "YTD_Net_Pay must be a dict" in m._validate_result_structure(result)


# --- Expected_Fields ---

def test_expected_fields_missing_field():
    result = _valid_result()
    del result["Expected_Fields"]["verification"]["Pay_Date"]
    errors = m._validate_result_structure(result)
    assert "Expected_Fields.verification missing key: Pay_Date" in errors


def test_expected_fields_nested_wrong_type():
    result = _valid_result()
    result["Expected_Fields"]["verification"]["Employer_Name"]["present"] = "yes"
    errors = m._validate_result_structure(result)
    assert "Expected_Fields.verification.Employer_Name.present must be bool" in errors


def test_expected_fields_sources_wrong_type():
    result = _valid_result()
    result["Expected_Fields"]["verification"]["_sources"] = "bad"
    assert "Expected_Fields.verification._sources must be dict" in m._validate_result_structure(result)


# --- Calculation rules ---

def test_calculation_stated_must_be_number():
    result = _valid_result()
    result["Current_Gross_Pay"]["verification"]["stated"] = "2028.00"
    errors = m._validate_result_structure(result)
    assert "Current_Gross_Pay.verification.stated must be int/float" in errors


def test_calculation_valid_must_be_bool():
    result = _valid_result()
    result["YTD_Gross_Pay"]["verification"]["valid"] = "true"
    errors = m._validate_result_structure(result)
    assert "YTD_Gross_Pay.verification.valid must be bool" in errors


def test_calculation_missing_field():
    result = _valid_result()
    del result["Current_Net_Pay"]["verification"]["calculation"]
    errors = m._validate_result_structure(result)
    assert "Current_Net_Pay.verification missing key: calculation" in errors


def test_calculation_stated_int_is_valid():
    result = _valid_result()
    result["Current_Base_Pay"]["verification"]["stated"] = 1560
    assert m._validate_result_structure(result) == []


# --- Numerical_Fields dynamic ---

def test_numerical_fields_empty_verification():
    result = _valid_result()
    result["Numerical_Fields"]["verification"] = {}
    assert m._validate_result_structure(result) == []


def test_numerical_fields_dynamic_keys_must_be_str():
    result = _valid_result()
    result["Numerical_Fields"]["verification"] = {"Field_A": 123}
    errors = m._validate_result_structure(result)
    assert "Numerical_Fields.verification.Field_A must be str" in errors


def test_numerical_fields_sources_optional():
    result = _valid_result()
    result["Numerical_Fields"]["verification"] = {"X": "amount"}
    assert m._validate_result_structure(result) == []


def test_numerical_fields_sources_wrong_type():
    result = _valid_result()
    result["Numerical_Fields"]["verification"] = {"_sources": "bad", "X": "ok"}
    errors = m._validate_result_structure(result)
    assert "Numerical_Fields.verification._sources must be dict" in errors


# --- EI ---

def test_ei_missing_sub_field():
    result = _valid_result()
    del result["EI"]["verification"]["EI"]["Cap"]
    errors = m._validate_result_structure(result)
    assert "EI.verification.EI missing key: Cap" in errors


def test_ei_pay_date_wrong_type():
    result = _valid_result()
    result["EI"]["verification"]["Pay_Date"] = 20231120
    errors = m._validate_result_structure(result)
    assert "EI.verification.Pay_Date must be str" in errors


# --- CPP dynamic pension plan fields ---

def test_cpp_valid_with_qpp_only():
    result = _valid_result()
    result["CPP"]["verification"] = {
        "Province": "QC",
        "Pay_Date": "20231120",
        "YTD_Gross_Pay": "80000.00",
        "QPP": {"Current": "100", "YTD": "3000", "Cap": "3800", "valid": True},
        "_sources": {},
    }
    assert m._validate_result_structure(result) == []


def test_cpp_no_pension_plan_field():
    result = _valid_result()
    result["CPP"]["verification"] = {
        "Province": "ON",
        "Pay_Date": "20231120",
        "YTD_Gross_Pay": "50000.00",
        "_sources": {},
    }
    errors = m._validate_result_structure(result)
    assert "CPP.verification must have at least one pension plan field" in errors


def test_cpp_pension_field_missing_required_key():
    result = _valid_result()
    result["CPP"]["verification"]["CPP"] = {"Current": "0", "YTD": "0"}
    errors = m._validate_result_structure(result)
    assert "CPP.verification.CPP missing key: Cap" in errors
    assert "CPP.verification.CPP missing key: valid" in errors


def test_cpp_pension_field_wrong_type():
    result = _valid_result()
    result["CPP"]["verification"]["CPP"]["valid"] = "yes"
    errors = m._validate_result_structure(result)
    assert "CPP.verification.CPP.valid must be bool" in errors


def test_cpp_note_optional():
    result = _valid_result()
    del result["CPP"]["verification"]["CPP2"]["note"]
    assert m._validate_result_structure(result) == []


def test_cpp_note_wrong_type():
    result = _valid_result()
    result["CPP"]["verification"]["CPP2"]["note"] = 123
    errors = m._validate_result_structure(result)
    assert "CPP.verification.CPP2.note must be str" in errors


def test_cpp_missing_fixed_field():
    result = _valid_result()
    del result["CPP"]["verification"]["Province"]
    errors = m._validate_result_structure(result)
    assert "CPP.verification missing key: Province" in errors


# --- _check_field utility ---

def test_check_field_str():
    assert m._check_field("x", "ok", str) == []
    assert m._check_field("x", 1, str) == ["x must be str"]


def test_check_field_tuple_type():
    assert m._check_field("x", 1.5, (int, float)) == []
    assert m._check_field("x", 1, (int, float)) == []
    assert m._check_field("x", "bad", (int, float)) == ["x must be int/float"]


def test_check_field_dict_spec():
    assert m._check_field("x", {"a": "v"}, {"a": str}) == []
    assert m._check_field("x", "not-dict", {"a": str}) == ["x must be a dict"]
    assert m._check_field("x", {}, {"a": str}) == ["x missing key: a"]


# --- Multiple errors accumulate ---

def test_multiple_errors_accumulate():
    result = _valid_result()
    result["Expected_Fields"]["rule"] = 5
    result["Current_Base_Pay"]["verification"]["valid"] = "yes"
    del result["EI"]["verification"]["Pay_Date"]
    errors = m._validate_result_structure(result)
    assert len(errors) == 3
    assert "Expected_Fields.rule must be a str" in errors
    assert "Current_Base_Pay.verification.valid must be bool" in errors
    assert "EI.verification missing key: Pay_Date" in errors
