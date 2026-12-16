import json

import pytest

from extraction.schema import ExtractionError, extract_json, normalize_salary, parse_extraction


def reply(**over):
    return json.dumps({**dict(skills=["Python", "SQL"], role_family="Data Engineering", salary=None), **over})


@pytest.mark.parametrize("text", [
    '{"a": 1}',
    '```json\n{"a": 1}\n```',
    '<think>let me reason {about} this</think>\n{"a": 1}',
    'Here is the result:\n{"a": 1}\nHope that helps!',
])
def test_json_is_found_inside_fences_reasoning_and_chatter(text):
    assert extract_json(text) == {"a": 1}


def test_text_without_json_is_an_error():
    with pytest.raises(ExtractionError):
        extract_json("I could not find any skills.")


def test_a_clean_reply_parses():
    e = parse_extraction(reply())
    assert (e.skills, e.role_family, e.salary, e.flags) == (["Python", "SQL"], "Data Engineering", None, [])


def test_skills_are_cleaned_deduplicated_and_sentences_are_dropped_and_recorded():
    e = parse_extraction(reply(skills=["  Python ", "python", "Apache   Spark",
                                       "Experience building scalable data pipelines for large clients"]))
    assert e.skills == ["Python", "Apache Spark"]
    assert e.dropped_skills == ["Experience building scalable data pipelines for large clients"]


def test_an_unknown_role_family_is_flagged_not_invented():
    e = parse_extraction(reply(role_family="Wizard"))
    assert e.role_family is None and "invalid_family" in e.flags


def test_salary_is_validated_like_a_human_label():
    good = dict(min=120000, max=150000, period="yearly", currency="usd")
    assert parse_extraction(reply(salary=good)).salary == dict(min=120000.0, max=150000.0, period="YEARLY", currency="USD")
    bad = parse_extraction(reply(salary=dict(min=9, max=1, period="YEARLY", currency="USD")))
    assert bad.salary is None and "invalid_salary" in bad.flags


@pytest.mark.parametrize("text", [json.dumps({"role_family": "Sales"}), json.dumps({"skills": "Python"}), "[]"])
def test_a_reply_without_a_skills_list_is_an_error(text):
    with pytest.raises(ExtractionError):
        parse_extraction(text)


def test_normalize_salary_rejects_bad_ranges_with_a_salary_message():
    with pytest.raises(ValueError, match="salary"):
        normalize_salary(dict(min=5, max=1, period="YEARLY", currency="USD"))
