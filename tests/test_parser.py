from workers.parser import parse_response


def test_clean_json_array():
    raw = '[{"line_start": 1, "line_end": 3, "severity": "critical", "category": "security", "comment": "SQL injection", "suggestion": "Use parameterised queries"}]'
    result = parse_response(raw)
    assert len(result) == 1
    assert result[0].severity == "critical"
    assert result[0].comment == "SQL injection"


def test_json_with_markdown_fences():
    raw = '```json\n[{"line_start": 1, "line_end": 1, "severity": "warning", "category": "logic", "comment": "Missing check", "suggestion": "Add validation"}]\n```'
    result = parse_response(raw)
    assert len(result) == 1
    assert result[0].severity == "warning"


def test_empty_array():
    raw = "[]"
    result = parse_response(raw)
    assert result == []


def test_invalid_json_fallback():
    raw = "This code looks fine to me, no issues found."
    result = parse_response(raw)
    assert len(result) == 1
    assert result[0].severity == "info"
    assert result[0].comment == raw


def test_missing_optional_fields():
    raw = '[{"severity": "info", "category": "style", "comment": "Consider renaming"}]'
    result = parse_response(raw)
    assert len(result) == 1
    assert result[0].line_start == 0
    assert result[0].suggestion == ""