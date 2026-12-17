import json

import pytest

from eval.auto_review import REVIEW_INSTRUCTIONS, ReviewExtractor, review_all
from eval.labels import LabelStore
from eval.run_eval import drafted_by
from extraction.extractor import SYSTEM_PROMPT
from extraction.llm_client import BudgetExceeded, LLMError, LLMResult, Usage

DRAFT = dict(job_id=7, model="draft/model", ok=True, skills=["Python", "communication", "Airflow"],
             role_family="Data Engineering", salary=None)
ITEM = dict(job_id=7, split="dev", title="Data Engineer", description="Build pipelines with Python and Airflow. " * 3)
FIXED = json.dumps(dict(skills=["Python", "Airflow"], role_family="Data Engineering", salary=None))


class FakeClient:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def chat(self, model, messages, response_format=None, max_tokens=800, temperature=0, tag=None):
        self.calls.append(messages)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return LLMResult(r, Usage(1000, 50), 0.5, model, 0.002)


def run(tmp_path, items, drafts, *replies, store=None, reviewer="rev/model"):
    store = store or LabelStore(tmp_path / "labels.jsonl")
    fake = FakeClient(*replies)
    stats = review_all(items, drafts, store, ReviewExtractor(fake, reviewer), reviewer)
    return store, stats, fake


def test_the_reviewer_sees_the_rules_the_posting_and_the_draft_to_judge():
    fake = FakeClient(FIXED)
    ReviewExtractor(fake, "rev/model").extract({**ITEM, "draft": DRAFT})
    system, user = fake.calls[0]
    assert SYSTEM_PROMPT in system["content"] and REVIEW_INSTRUCTIONS in system["content"]
    assert "Airflow" in user["content"] and "communication" in user["content"]  # posting text and the draft's chips


def test_a_corrected_draft_is_saved_as_a_label_that_records_who_drafted_and_who_reviewed(tmp_path):
    store, stats, _ = run(tmp_path, [ITEM], {7: DRAFT}, FIXED)
    label = store.get(7)
    assert label["skills"] == ["Python", "Airflow"] and label["role_family"] == "Data Engineering"
    assert (label["draft_model"], label["reviewer_model"], label["reviewed_by"]) == ("draft/model", "rev/model", "model")
    assert label["assisted"] is True and label["edited"] is True      # the soft skill was removed
    assert (stats.saved, stats.edited, stats.failed) == (1, 1, 0) and stats.cost_usd == pytest.approx(0.002)


def test_a_draft_the_reviewer_leaves_alone_is_not_counted_as_edited(tmp_path):
    same = json.dumps(dict(skills=DRAFT["skills"], role_family="Data Engineering", salary=None))
    store, stats, _ = run(tmp_path, [ITEM], {7: DRAFT}, same)
    assert store.get(7)["edited"] is False and stats.edited == 0


def test_an_existing_label_is_never_overwritten_and_costs_nothing(tmp_path):
    store = LabelStore(tmp_path / "labels.jsonl")
    store.save(dict(job_id=7, skills=["Mine"], role_family="Other", salary=None, notes="", assisted=False))
    store, stats, fake = run(tmp_path, [ITEM], {7: DRAFT}, store=store)
    assert store.get(7)["skills"] == ["Mine"] and fake.calls == [] and stats.skipped == 1


def test_a_failed_review_saves_nothing_so_it_can_be_retried(tmp_path):
    store, stats, _ = run(tmp_path, [ITEM], {7: DRAFT}, "not json", "still not json")
    assert store.get(7) is None and stats.failed == 1 and stats.saved == 0


def test_a_sentence_passed_off_as_a_skill_is_dropped_and_the_real_skills_are_kept(tmp_path):
    reply = json.dumps(dict(skills=["Python", "x " * 40], role_family="Other", salary=None))
    store, stats, _ = run(tmp_path, [ITEM], {7: DRAFT}, reply)
    assert store.get(7)["skills"] == ["Python"] and stats.saved == 1


def test_a_posting_without_a_usable_draft_is_skipped(tmp_path):
    store, stats, fake = run(tmp_path, [ITEM], {})
    assert store.get(7) is None and fake.calls == [] and stats.skipped == 1


def test_the_spending_cap_stops_the_whole_run_and_keeps_what_was_saved(tmp_path):
    second = {**ITEM, "job_id": 8}
    drafts = {7: DRAFT, 8: {**DRAFT, "job_id": 8}}
    store = LabelStore(tmp_path / "labels.jsonl")
    with pytest.raises(BudgetExceeded):
        review_all([ITEM, second], drafts, store, ReviewExtractor(FakeClient(FIXED, BudgetExceeded("cap")), "rev/model"), "rev/model")
    assert store.get(7) is not None and store.get(8) is None


def test_an_api_error_is_a_recorded_failure_and_the_run_continues(tmp_path):
    second = {**ITEM, "job_id": 8}
    store, stats, _ = run(tmp_path, [ITEM, second], {7: DRAFT, 8: {**DRAFT, "job_id": 8}}, LLMError("503"), FIXED)
    assert store.get(7) is None and store.get(8) is not None and (stats.failed, stats.saved) == (1, 1)


def test_the_reviewer_is_left_out_of_the_scoring_like_the_drafter(tmp_path):
    store, _, _ = run(tmp_path, [ITEM], {7: DRAFT}, FIXED)
    assert drafted_by(store._latest) == {"draft/model", "rev/model"}


def test_parallel_workers_review_every_posting_and_save_each_once(tmp_path):
    items = [{**ITEM, "job_id": j} for j in range(10, 16)]
    drafts = {i["job_id"]: {**DRAFT, "job_id": i["job_id"]} for i in items}
    store = LabelStore(tmp_path / "labels.jsonl")
    stats = review_all(items, drafts, store, ReviewExtractor(FakeClient(*[FIXED] * 6), "rev/model"), "rev/model", workers=3)
    assert stats.saved == 6 and store.labeled_ids() == {i["job_id"] for i in items}
    assert len((tmp_path / "labels.jsonl").read_text().splitlines()) == 6


def test_the_spending_cap_stops_a_parallel_run_and_keeps_what_was_saved(tmp_path):
    items = [{**ITEM, "job_id": j} for j in range(10, 14)]
    drafts = {i["job_id"]: {**DRAFT, "job_id": i["job_id"]} for i in items}
    store = LabelStore(tmp_path / "labels.jsonl")
    fake = FakeClient(FIXED, BudgetExceeded("cap"), BudgetExceeded("cap"), BudgetExceeded("cap"))
    with pytest.raises(BudgetExceeded):
        review_all(items, drafts, store, ReviewExtractor(fake, "rev/model"), "rev/model", workers=2)
    assert len(store.labeled_ids()) <= 1
