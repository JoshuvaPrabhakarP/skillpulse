"""What an extraction is, and how to validate one. Shared by the LLM extractor and the labeling tool, so a
model's answer is held to exactly the same rules as a human label."""
import json
import re
from dataclasses import dataclass, field

ROLE_FAMILIES = [
    "Machine Learning / AI", "Data Engineering", "Data Science", "Data Analytics / BI", "DevOps / Cloud / SRE",
    "Security", "QA / Test Automation", "Software Engineering", "Healthcare", "Sales", "Customer Service",
    "Retail & Food Service", "Management & Operations", "Finance & Accounting", "Trades & Logistics", "Other",
]
PERIODS = {"YEARLY", "MONTHLY", "BIWEEKLY", "WEEKLY", "HOURLY"}
MAX_SKILL_CHARS, MAX_SKILL_WORDS = 60, 6

# JSON Schema for models that support response_format json_schema
JSON_SCHEMA_FORMAT = {"type": "json_schema", "json_schema": {"name": "posting_extraction", "strict": True, "schema": {
    "type": "object", "additionalProperties": False, "required": ["skills", "role_family", "salary"],
    "properties": {
        "skills": {"type": "array", "items": {"type": "string"}},
        "role_family": {"type": "string", "enum": ROLE_FAMILIES},
        "salary": {"anyOf": [{"type": "null"}, {
            "type": "object", "additionalProperties": False, "required": ["min", "max", "period", "currency"],
            "properties": {"min": {"type": "number"}, "max": {"type": "number"},
                           "period": {"type": "string", "enum": sorted(PERIODS)}, "currency": {"type": "string"}}}]},
    }}}}


class ExtractionError(Exception):
    pass


def clean_skill(skill):
    return re.sub(r"\s+", " ", str(skill)).strip()


def is_skill_sized(skill):
    return len(skill) <= MAX_SKILL_CHARS and len(skill.split()) <= MAX_SKILL_WORDS


def normalize_salary(s):
    if s is None:
        return None
    try:
        lo, hi = float(s["min"]), float(s["max"])
        period, currency = str(s["period"]).upper(), str(s["currency"]).upper()
    except (KeyError, TypeError, ValueError):
        raise ValueError("salary needs numeric min and max, a period and a currency") from None
    if lo < 0 or hi < lo:
        raise ValueError(f"salary range is invalid: min={lo} max={hi}")
    if period not in PERIODS:
        raise ValueError(f"salary period must be one of {sorted(PERIODS)}")
    if not (len(currency) == 3 and currency.isalpha()):
        raise ValueError("salary currency must be a 3-letter code such as USD")
    return dict(min=lo, max=hi, period=period, currency=currency)


@dataclass
class Extraction:
    skills: list
    role_family: str | None
    salary: dict | None
    dropped_skills: list = field(default_factory=list)
    flags: list = field(default_factory=list)


def extract_json(text):
    """The first JSON object in a model reply, whether it is bare, fenced, preceded by <think> reasoning or
    followed by chatter."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    decoder = json.JSONDecoder()
    for m in re.finditer(r"\{", text):
        try:
            obj, _ = decoder.raw_decode(text[m.start():])
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    raise ExtractionError("no JSON object found in the model reply")


def parse_extraction(text):
    data = extract_json(text)
    if not isinstance(data.get("skills"), list):
        raise ExtractionError("reply has no 'skills' list")
    seen, skills, dropped = set(), [], []
    for raw in data["skills"]:
        skill = clean_skill(raw)
        if not skill or skill.casefold() in seen:
            continue
        seen.add(skill.casefold())
        (skills if is_skill_sized(skill) else dropped).append(skill)
    flags = []
    family = data.get("role_family")
    if family not in ROLE_FAMILIES:
        family = None
        flags.append("invalid_family")
    try:
        salary = normalize_salary(data.get("salary"))
    except ValueError:
        salary = None
        flags.append("invalid_salary")
    return Extraction(skills, family, salary, dropped, flags)
