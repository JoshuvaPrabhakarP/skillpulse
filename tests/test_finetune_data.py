import json

import pytest

from extraction.extractor import SYSTEM_PROMPT, LLMExtractor
from extraction.finetune_data import description_hash, select_training, split_train_valid, training_example
from extraction.llm_client import LLMResult, Usage
from extraction.schema import parse_extraction

LONG = "Build data pipelines with Python and Airflow every day. " * 20


def doc(job_id, family="Data Engineering", text=None, repost=False):
    return dict(job_id=job_id, title=f"Job {job_id}", role_family=family, is_repost=repost,
                description=text or f"{LONG} variant {job_id}")


def ids(selected):
    return [d["job_id"] for d in selected]


def test_quotas_are_respected_per_family_and_other_families_are_left_out():
    docs = [doc(i) for i in range(10)] + [doc(100 + i, "Sales") for i in range(10)] + [doc(200 + i, "Healthcare") for i in range(10)]
    got = select_training(docs, {"Data Engineering": 4, "Sales": 2}, seed=1)
    assert sorted(d["role_family"] for d in got) == ["Data Engineering"] * 4 + ["Sales"] * 2


def test_reposts_short_postings_and_evaluation_postings_are_never_selected():
    docs = [doc(1), doc(2, repost=True), doc(3, text="too short"), doc(4), doc(5)]
    got = select_training(docs, {"Data Engineering": 10}, seed=1, exclude_ids={4})
    assert sorted(ids(got)) == [1, 5]


def test_a_posting_whose_text_matches_an_evaluation_posting_is_excluded_even_with_a_new_id():
    leaked = doc(9, text=LONG + "  \n same text")
    held_out = {description_hash(leaked["description"].upper())}      # case and spacing must not hide a copy
    got = select_training([leaked, doc(1)], {"Data Engineering": 10}, seed=1, exclude_hashes=held_out)
    assert ids(got) == [1]


def test_identical_texts_inside_the_selection_appear_once():
    twins = [doc(1, text=LONG), doc(2, text=LONG), doc(3)]
    assert len(select_training(twins, {"Data Engineering": 10}, seed=1)) == 2


def test_the_same_seed_gives_the_same_selection_and_another_seed_a_different_one():
    docs = [doc(i) for i in range(200)]
    a = ids(select_training(docs, {"Data Engineering": 20}, seed=7))
    assert a == ids(select_training(list(reversed(docs)), {"Data Engineering": 20}, seed=7))
    assert a != ids(select_training(docs, {"Data Engineering": 20}, seed=8))


def test_a_training_example_is_exactly_what_the_extractor_sends_plus_the_answer():
    posting = doc(7)
    extraction = parse_extraction(json.dumps(dict(skills=["Python", "Airflow"], role_family="Data Engineering", salary=None)))
    ex = training_example(posting, extraction)

    sent = []

    class Spy:
        def chat(self, model, messages, **kw):
            sent.append(messages)
            return LLMResult("{}", Usage(1, 1), 0.0, model, 0.0)

    LLMExtractor(Spy(), "m").extract(posting)
    assert ex["messages"][:2] == sent[0] and ex["messages"][0]["content"] == SYSTEM_PROMPT
    answer = json.loads(ex["messages"][2]["content"])
    assert ex["messages"][2]["role"] == "assistant" and answer == dict(skills=["Python", "Airflow"],
                                                                       role_family="Data Engineering", salary=None)


def test_non_ascii_text_stays_readable_in_the_answer():
    extraction = parse_extraction(json.dumps(dict(skills=["Café management"], role_family="Other", salary=None)))
    assert "Café" in training_example(doc(1), extraction)["messages"][2]["content"]


def test_the_validation_split_is_deterministic_and_disjoint():
    rows = [dict(job_id=i) for i in range(100)]
    train, valid = split_train_valid(rows, valid_share=0.1, seed=3)
    assert len(valid) == 10 and len(train) == 90
    assert not {r["job_id"] for r in train} & {r["job_id"] for r in valid}
    assert split_train_valid(rows, valid_share=0.1, seed=3) == (train, valid)


def test_a_validation_share_outside_zero_to_one_is_rejected():
    with pytest.raises(ValueError):
        split_train_valid([dict(job_id=1)], valid_share=1.5, seed=1)
