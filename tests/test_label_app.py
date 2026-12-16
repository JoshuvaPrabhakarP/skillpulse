import json

import pytest
from fastapi.testclient import TestClient

from eval.label_app import create_app

SAMPLE = [
    dict(job_id=11, title="Data Engineer", company_name="Acme", location="Austin, TX", description="Build pipelines in Python and SQL.",
         role_family="Data Engineering", split="dev"),
    dict(job_id=22, title="Nurse", company_name="Mercy", location="Ohio", description="BLS required.",
         role_family="Healthcare", split="test"),
]


@pytest.fixture
def client(tmp_path):
    sample = tmp_path / "sample.jsonl"
    sample.write_text("\n".join(json.dumps(r) for r in SAMPLE))
    return TestClient(create_app(sample, tmp_path / "labels.jsonl"))


def body(job_id=11, **over):
    return {**dict(job_id=job_id, skills="Python\nSQL", role_family="Data Engineering", salary=None, notes=""), **over}


def test_serves_the_first_unlabeled_dev_posting_without_leaking_the_rule_based_family(client):
    item = client.get("/api/item").json()
    assert item["job_id"] == 11 and item["description"].startswith("Build pipelines")
    assert "role_family" not in item          # showing the heuristic would anchor the human label


def test_saving_advances_to_the_next_posting_and_updates_progress(client):
    assert client.post("/api/label", json=body()).status_code == 200
    assert client.get("/api/item").json()["job_id"] == 22
    assert client.get("/api/progress").json() == dict(done=1, total=2, dev_done=1, dev_total=1)


def test_invalid_labels_are_rejected_with_the_reason(client):
    r = client.post("/api/label", json=body(role_family="Wizard"))
    assert r.status_code == 422 and "role_family" in r.json()["detail"]
    r = client.post("/api/label", json=body(salary=dict(min=9, max=1, period="YEARLY", currency="USD")))
    assert r.status_code == 422 and "salary" in r.json()["detail"]
    assert client.get("/api/progress").json()["done"] == 0


def test_an_earlier_posting_can_be_reopened_with_its_label_for_correction(client):
    client.post("/api/label", json=body())
    again = client.get("/api/item?job_id=11").json()
    assert again["label"]["skills"] == ["Python", "SQL"]
    client.post("/api/label", json=body(skills="Python"))
    assert client.get("/api/item?job_id=11").json()["label"]["skills"] == ["Python"]


def test_everything_labeled_reports_done(client):
    client.post("/api/label", json=body(11)); client.post("/api/label", json=body(22, role_family="Healthcare"))
    assert client.get("/api/item").json() == dict(done=True)
    assert client.get("/api/item?job_id=999").status_code == 404


def test_the_page_offers_skill_chips_selection_to_add_and_a_yearly_salary_preview(client):
    page = client.get("/").text
    assert 'id="chips"' in page and 'id="addskill"' in page and "Alt+A" in page and 'id="annual"' in page and "HOURLY: 2080" in page
    assert "innerHTML" not in page                         # posting text is scraped data: never injected as HTML


def test_dev_postings_come_with_suggestions_and_test_postings_stay_blind(client):
    dev = client.get("/api/item").json()
    assert dev["suggestions"] == ["Python", "SQL"]
    client.post("/api/label", json=body())
    test = client.get("/api/item").json()
    assert test["job_id"] == 22 and test["suggestions"] is None


def test_the_assisted_flag_is_saved_with_the_label(client):
    client.post("/api/label", json=body(assisted=True))
    assert client.get("/api/item?job_id=11").json()["label"]["assisted"] is True


def test_assistance_on_test_postings_can_be_switched_on_explicitly(tmp_path):
    sample = tmp_path / "s.jsonl"
    sample.write_text("\n".join(json.dumps(r) for r in SAMPLE))
    c = TestClient(create_app(sample, tmp_path / "l.jsonl", assist_splits=("dev", "test")))
    c.post("/api/label", json=body())
    assert c.get("/api/item").json()["suggestions"] == ["BLS"]


def test_labeled_postings_can_be_listed_for_review_and_reopened(client):
    assert client.get("/api/labeled").json() == []
    client.post("/api/label", json=body(11, skills=""))                       # saved with no skills by mistake
    listing = client.get("/api/labeled").json()
    assert listing == [dict(job_id=11, title="Data Engineer", split="dev", skills=0)]
    client.post("/api/label", json=body(11, skills="Python"))                  # the fix replaces it, history kept
    assert client.get("/api/labeled").json()[0]["skills"] == 1
    assert client.get("/api/item?job_id=11").json()["label"]["skills"] == ["Python"]


# --- review mode: a model's draft, corrected by the human ------------------------------------------

DRAFTS = [dict(job_id=11, model="draft/model", ok=True, skills=["Python", "SQL", "Airflow"], role_family="Data Engineering", salary=None),
          dict(job_id=22, model="draft/model", ok=False, error="bad json", skills=[], role_family=None, salary=None)]


@pytest.fixture
def review_client(tmp_path):
    sample = tmp_path / "sample.jsonl"
    sample.write_text("\n".join(json.dumps(r) for r in SAMPLE))
    drafts = tmp_path / "drafts.jsonl"
    drafts.write_text("\n".join(json.dumps(d) for d in DRAFTS))
    return TestClient(create_app(sample, tmp_path / "labels.jsonl", drafts_path=drafts))


def test_a_posting_comes_with_its_draft_and_a_failed_draft_is_simply_absent(review_client):
    first = review_client.get("/api/item").json()
    assert first["draft"] == dict(model="draft/model", skills=["Python", "SQL", "Airflow"], role_family="Data Engineering", salary=None)
    review_client.post("/api/label", json=body(11))
    assert review_client.get("/api/item").json()["draft"] is None          # posting 22's draft failed: nothing to review


def test_accepting_a_draft_unchanged_is_recorded_as_such(review_client):
    review_client.post("/api/label", json=body(11, skills="python\nSQL\nAirflow"))    # same skills, different spelling of the case
    label = review_client.get("/api/item?job_id=11").json()["label"]
    assert label["draft_model"] == "draft/model" and label["edited"] is False and label["assisted"] is True


def test_any_change_to_skills_family_or_salary_marks_the_label_as_edited(review_client):
    review_client.post("/api/label", json=body(11, skills="Python\nSQL"))                                  # removed a skill
    assert review_client.get("/api/item?job_id=11").json()["label"]["edited"] is True
    review_client.post("/api/label", json=body(11, skills="Python\nSQL\nAirflow", role_family="Data Science"))
    assert review_client.get("/api/item?job_id=11").json()["label"]["edited"] is True
    review_client.post("/api/label", json=body(11, skills="Python\nSQL\nAirflow",
                                               salary=dict(min=1, max=2, period="YEARLY", currency="USD")))
    assert review_client.get("/api/item?job_id=11").json()["label"]["edited"] is True


def test_a_label_without_a_draft_is_not_marked_assisted_by_the_draft_logic(review_client):
    review_client.post("/api/label", json=body(11))
    review_client.post("/api/label", json=body(22, role_family="Healthcare", skills="BLS"))
    label = review_client.get("/api/item?job_id=22").json()["label"]
    assert label.get("draft_model") is None and label["assisted"] is False
