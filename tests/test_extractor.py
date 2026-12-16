import json

import pytest

from extraction.extractor import SYSTEM_PROMPT, LLMExtractor
from extraction.llm_client import BudgetExceeded, LLMError, LLMResult, Usage
from extraction.schema import ROLE_FAMILIES

GOOD = json.dumps(dict(skills=["Python", "Airflow"], role_family="Data Engineering", salary=None))
POSTING = dict(job_id=7, title="Data Engineer", description="Build pipelines with Python and Airflow. " * 3)


class FakeClient:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def chat(self, model, messages, response_format=None, max_tokens=800, temperature=0, tag=None):
        self.calls.append(dict(model=model, messages=messages, response_format=response_format, tag=tag))
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return LLMResult(r, Usage(1000, 50), 0.5, model, 0.0003)


def test_a_good_reply_becomes_a_successful_extraction_with_cost_and_latency():
    out = LLMExtractor(FakeClient(GOOD), "m").extract(POSTING)
    assert out.ok and out.extraction.skills == ["Python", "Airflow"] and out.attempts == 1
    assert (out.cost_usd, out.latency_s, out.prompt_tokens) == (0.0003, 0.5, 1000)


def test_the_prompt_carries_the_labeling_rules_the_title_and_the_description():
    fake = FakeClient(GOOD)
    LLMExtractor(fake, "m").extract(POSTING)
    system, user = fake.calls[0]["messages"]
    assert system["role"] == "system" and system["content"] == SYSTEM_PROMPT
    assert all(f in SYSTEM_PROMPT for f in ROLE_FAMILIES) and "soft skills" in SYSTEM_PROMPT
    assert "Data Engineer" in user["content"] and "Airflow" in user["content"]


def test_very_long_descriptions_are_truncated_to_bound_the_cost():
    fake = FakeClient(GOOD)
    LLMExtractor(fake, "m", max_chars=500).extract(dict(job_id=1, title="t", description="x" * 5000))
    assert len(fake.calls[0]["messages"][1]["content"]) < 700


def test_an_unparseable_reply_gets_one_repair_attempt_and_the_costs_add_up():
    fake = FakeClient("Sorry, here are the skills: Python", GOOD)
    out = LLMExtractor(fake, "m").extract(POSTING)
    assert out.ok and out.attempts == 2 and out.cost_usd == pytest.approx(0.0006)
    assert "valid JSON" in fake.calls[1]["messages"][-1]["content"]


def test_two_bad_replies_are_a_recorded_failure_not_a_silent_skip():
    out = LLMExtractor(FakeClient("nope", "still nope"), "m").extract(POSTING)
    assert not out.ok and out.extraction is None and out.attempts == 2 and "JSON" in out.error


def test_an_api_error_is_a_recorded_failure():
    out = LLMExtractor(FakeClient(LLMError("Together API returned 500")), "m").extract(POSTING)
    assert not out.ok and "500" in out.error


def test_the_configured_response_format_is_passed_through():
    fake = FakeClient(GOOD)
    fmt = {"type": "json_object"}
    LLMExtractor(fake, "m", response_format=fmt).extract(POSTING)
    assert fake.calls[0]["response_format"] == fmt


def test_the_spending_cap_stops_the_whole_run_instead_of_being_recorded_as_one_failure():
    with pytest.raises(BudgetExceeded):
        LLMExtractor(FakeClient(BudgetExceeded("spent $5.00 of the $5.00 budget")), "m").extract(POSTING)
