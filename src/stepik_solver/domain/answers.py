"""Task eligibility and reply validation, without network or persistence."""
import ast
import json
import math
import re
from decimal import Decimal, InvalidOperation

SUPPORTED = {"choice", "string", "number", "code", "sorting", "matching", "math"}

MEDIA = re.compile(r"<(?:img|svg|iframe|video|audio|object|embed|a)\b|!\[[^\]]*\]\(", re.I)

FORMATS = {
    "choice": 'choices — массив boolean по dataset.options в том же порядке.',
    "string": '{"text":"ответ"}.',
    "number": '{"number":"3.14"} без единиц измерения.',
    "math": '{"formula":"x^2"}.',
    "code": '{"code":"полная программа Python 3"}; учитывай шаблон и формат ввода/вывода.',
    "sorting": '{"ordering":[1,0]} — индексы dataset.options с нуля в нужном порядке.',
    "matching": '{"ordering":[1,0]} — индексы second из dataset.pairs в порядке first.',
}

def answer_format(step, attempt, explain=False):
    """Constrain shape to the live dataset, without selecting any answer for the model."""
    kind = step["block"]["name"]
    instruction = FORMATS[kind]
    if kind != "choice":
        return instruction, {"type": "json_object"}
    dataset = attempt.get("dataset")
    options = dataset.get("options") if isinstance(dataset, dict) else None
    if not isinstance(options, list) or not options or not all(isinstance(x, str) for x in options):
        raise ValueError("missing_attempt_options")
    multiple = dataset.get("is_multiple_choice")
    if type(multiple) is not bool:
        raise ValueError("invalid_choice_cardinality")
    count = len(options)
    instruction += f' Ровно {count} элементов true/false; true означает выбранный вариант. '
    instruction += "Выбери один или несколько." if multiple else "Выбери ровно один."
    schema = {"oneOf": [
        {"type": "object", "properties": {"choices": {"type": "array", "items": {"type": "boolean"},
             "minItems": count, "maxItems": count}}, "required": ["choices"], "additionalProperties": False},
        {"type": "object", "properties": {"skip": {"const": True}}, "required": ["skip"], "additionalProperties": False},
    ]}
    if explain:
        instruction = f"choices: {count} booleans in dataset.options order; true selects. "
        instruction += "Select all that apply. " if multiple else "Select exactly one. "
        instruction += "Give choices, then a brief explanation based on the reference."
        result = schema["oneOf"][0]
        result["properties"]["explanation"] = {"type": "string", "minLength": 1, "maxLength": 240}
        result["required"] = ["choices", "explanation"]
    return instruction, {"type": "json_schema", "json_schema": {"name": "stepik_answer", "strict": True, "schema": schema}}

def python_language(step, attempt):
    dataset = attempt.get("dataset")
    dataset = dataset if isinstance(dataset, dict) else {}
    opts = step["block"].get("options") or {}
    templates = dataset.get("code_templates") or (opts.get("code_templates") if isinstance(opts, dict) else {})
    if not isinstance(templates, dict):
        return None
    return next((x for x in templates if re.fullmatch(r"python3(?:\.\d+)?", x)), None)

def task_reason(step):
    block = step.get("block") or {}
    if block.get("name") not in SUPPORTED:
        return "unsupported_type"
    if step.get("is_enabled") is False or step.get("status", "ready") != "ready":
        return "step_unavailable"
    if step.get("has_submissions_restrictions"):
        return "limited_submissions"
    if step.get("instruction") or step.get("instruction_type"):
        return "review_required"
    if MEDIA.search(json.dumps(block, ensure_ascii=False)):
        return "external_or_visual_material"
    if block.get("name") == "code" and not python_language(step, {}):
        return "no_python3_template"
    return None

def validate_reply(step, attempt, answer):
    if not isinstance(answer, dict) or answer.get("skip"):
        raise ValueError("model_abstained_or_invalid_json")
    kind = step["block"]["name"]
    raw = attempt.get("dataset")
    dataset = raw if isinstance(raw, dict) else {}
    if MEDIA.search(json.dumps(raw, ensure_ascii=False)) or attempt.get("dataset_url"):
        raise ValueError("external_or_visual_dataset")
    if kind == "choice":
        options = dataset.get("options")
        choices = answer.get("choices")
        if not isinstance(options, list) or not options or not all(isinstance(x, str) for x in options):
            raise ValueError("missing_attempt_options")
        if not isinstance(choices, list) or len(choices) != len(options) or any(type(x) is not bool for x in choices):
            raise ValueError("invalid_choices")
        multiple = dataset.get("is_multiple_choice")
        if type(multiple) is not bool or not any(choices) or (not multiple and sum(choices) != 1):
            raise ValueError("invalid_choice_cardinality")
        return {"choices": choices}
    if kind in {"sorting", "matching"}:
        options = dataset.get("options" if kind == "sorting" else "pairs")
        order = answer.get("ordering")
        if not isinstance(options, list) or not options or not isinstance(order, list):
            raise ValueError("missing_ordering")
        if kind == "sorting" and not all(isinstance(x, str) for x in options):
            raise ValueError("invalid_sorting_dataset")
        if kind == "matching" and not all(isinstance(x, dict) and isinstance(x.get("first"), str)
                                           and isinstance(x.get("second"), str) for x in options):
            raise ValueError("invalid_matching_dataset")
        if any(type(x) is not int for x in order) or sorted(order) != list(range(len(options))):
            raise ValueError("invalid_ordering")
        return {"ordering": order}
    if kind in {"string", "math"}:
        key = "text" if kind == "string" else "formula"
        value = answer.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError("missing_text_or_formula")
        return {key: value.strip()}
    if kind == "number":
        value = answer.get("number")
        if type(value) not in (str, int, float) or (isinstance(value, float) and not math.isfinite(value)):
            raise ValueError("invalid_number")
        value = str(value).strip()
        if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", value):
            raise ValueError("invalid_number")
        try:
            if not Decimal(value).is_finite():
                raise ValueError("invalid_number")
        except InvalidOperation:
            raise ValueError("invalid_number") from None
        return {"number": value}
    if kind == "code":
        language, code = python_language(step, attempt), answer.get("code")
        if not language or not isinstance(code, str) or not code.strip():
            raise ValueError("no_python3_or_code")
        try:
            ast.parse(code)
        except (SyntaxError, ValueError):
            raise ValueError("invalid_python_syntax") from None
        return {"code": code, "language": language}
    raise ValueError("unsupported_type")
