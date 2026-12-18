import json

from eval.run_eval import (assemble_rows, baseline_record, drafted_by, format_report, gold_from_label, llm_record,
                           load_prices, run_extractor)
from extraction.extractor import ExtractionResult
from extraction.schema import Extraction

ITEMS = [
    dict(job_id=1, title="Data Engineer", description="Python and Airflow", role_family="Data Engineering", split="dev"),
    dict(job_id=2, title="Nurse", description="BLS required", role_family="Healthcare", split="test"),
    dict(job_id=3, title="Cook", description="no skills here", role_family="Retail & Food Service", split="test"),
]
LABELS = {
    1: dict(job_id=1, skills=["Python", "Airflow"], role_family="Data Engineering", salary=None, notes="", assisted=True),
    2: dict(job_id=2, skills=["BLS"], role_family="Healthcare", salary=None, notes="", assisted=False),
}


def test_the_baseline_predicts_skills_from_the_dictionary_and_the_rule_based_family():
    rec = baseline_record(ITEMS[0])
    assert rec["pred"] == dict(skills=["Python", "Apache Airflow"], role_family="Data Engineering", salary=None)
    assert rec["ok"] and rec["cost_usd"] == 0


def test_an_llm_result_becomes_a_record_and_a_failure_keeps_its_error():
    ok = ExtractionResult(job_id=1, ok=True, extraction=Extraction(["Python"], "Sales", None), attempts=1,
                          prompt_tokens=900, completion_tokens=40, cost_usd=0.0002, latency_s=1.2)
    assert llm_record(ok)["pred"] == dict(skills=["Python"], role_family="Sales", salary=None)
    bad = ExtractionResult(job_id=2, ok=False, error="invalid JSON from the model: x", attempts=2)
    rec = llm_record(bad)
    assert rec["pred"] is None and not rec["ok"] and "invalid JSON" in rec["error"]


def test_a_run_writes_one_line_per_posting_and_resumes_without_repeating_work(tmp_path):
    path, calls = tmp_path / "run.jsonl", []

    def extract(item):
        calls.append(item["job_id"])
        return baseline_record(item)

    run_extractor(extract, ITEMS[:2], path)
    assert calls == [1, 2] and len(path.read_text().splitlines()) == 2
    run_extractor(extract, ITEMS, path)                       # crashed halfway? re-running only does the rest
    assert calls == [1, 2, 3] and len(path.read_text().splitlines()) == 3


def test_only_labeled_postings_in_the_chosen_split_are_scored(tmp_path):
    preds = {i["job_id"]: baseline_record(i) for i in ITEMS}
    rows = assemble_rows(ITEMS, LABELS, preds, split="all")
    assert [r["job_id"] for r in rows] == [1, 2]              # posting 3 has no label yet
    assert [r["job_id"] for r in assemble_rows(ITEMS, LABELS, preds, split="test")] == [2]


def test_blind_only_leaves_out_labels_made_with_suggestions():
    preds = {i["job_id"]: baseline_record(i) for i in ITEMS}
    assert [r["job_id"] for r in assemble_rows(ITEMS, LABELS, preds, split="all", blind_only=True)] == [2]


def test_gold_has_just_what_is_scored():
    assert gold_from_label(LABELS[1]) == dict(skills=["Python", "Airflow"], role_family="Data Engineering", salary=None)


def test_prices_are_read_from_the_models_listing_for_chat_models_only():
    listing = [
        dict(id="deepseek/flash", type="chat", pricing=dict(input=0.24, output=0.96)),
        dict(id="embed/e5", type="embedding", pricing=dict(input=0.02, output=0)),
        dict(id="broken/chat", type="chat"),
        dict(id="dedicated/only", type="chat", pricing=dict(input=0, output=0)),   # no serverless price: not "free"
    ]
    assert load_prices(listing) == {"deepseek/flash": (0.24, 0.96)}


def test_the_report_states_the_numbers_a_reader_needs():
    rows = [dict(job_id=1, gold=gold_from_label(LABELS[1]), pred=baseline_record(ITEMS[0])["pred"], ok=True)]
    from eval.metrics import evaluate
    text = format_report("baseline", evaluate(rows), dict(cost_usd=0.0, calls=1, avg_latency_s=0.0))
    assert "baseline" in text and "precision" in text.lower() and "recall" in text.lower() and "1 postings" in text


def test_embedding_models_are_priced_only_when_asked_for():
    listing = [dict(id="chat/a", type="chat", pricing=dict(input=1, output=2)),
               dict(id="embed/b", type="embedding", pricing=dict(input=0.008, output=0.008))]
    assert load_prices(listing, kinds=("embedding",)) == {"embed/b": (0.008, 0.008)}
    assert load_prices(listing, kinds=("chat", "embedding")) == {"chat/a": (1.0, 2.0), "embed/b": (0.008, 0.008)}


def test_the_models_that_drafted_the_labels_are_identified_so_they_can_be_kept_out_of_the_scoring():
    labels = {1: dict(draft_model="stepfun-ai/Step-5"), 2: dict(draft_model="stepfun-ai/Step-5"), 3: dict(), 4: dict(draft_model=None)}
    assert drafted_by(labels) == {"stepfun-ai/Step-5"}
    assert drafted_by({1: dict()}) == set()


def test_a_dedicated_endpoint_can_be_given_a_nominal_price_so_the_price_guard_accepts_it():
    import pytest
    from eval.run_eval import parse_price
    assert parse_price("0.01,0.02") == (0.01, 0.02)
    with pytest.raises(ValueError):
        parse_price("free")
