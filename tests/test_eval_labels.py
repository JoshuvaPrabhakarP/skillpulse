import json

import pytest

from eval.labels import LabelStore, ROLE_FAMILIES, parse_skills, validate_label


def test_skills_text_is_split_on_lines_and_commas_trimmed_and_deduplicated():
    raw = "Python\n  SQL , Apache Kafka\npython\n\n  Apache   Spark "
    assert parse_skills(raw) == ["Python", "SQL", "Apache Kafka", "Apache Spark"]


def test_empty_skills_text_is_a_valid_empty_list():
    assert parse_skills("  \n ") == []


def good(**over):
    return {**dict(job_id=1, skills="Python\nSQL", role_family="Data Engineering", salary=None, notes=""), **over}


def test_a_valid_label_is_normalised():
    label = validate_label(good())
    assert label == dict(job_id=1, skills=["Python", "SQL"], role_family="Data Engineering", salary=None, notes="",
                         assisted=False)


def test_role_family_must_be_one_of_the_known_families():
    assert "Data Engineering" in ROLE_FAMILIES and len(ROLE_FAMILIES) == 16
    with pytest.raises(ValueError, match="role_family"):
        validate_label(good(role_family="Wizard"))


@pytest.mark.parametrize("salary", [
    dict(min=100, max=50, period="YEARLY", currency="USD"),          # min above max
    dict(min=50000, max=60000, period="DECADE", currency="USD"),     # bad period
    dict(min=50000, max=60000, period="YEARLY", currency="DOLLARS"), # bad currency
    dict(min=-5, max=60000, period="YEARLY", currency="USD"),
])
def test_invalid_salaries_are_rejected(salary):
    with pytest.raises(ValueError, match="salary"):
        validate_label(good(salary=salary))


def test_a_valid_salary_passes_and_a_single_figure_may_have_equal_ends():
    s = dict(min=55.0, max=55.0, period="HOURLY", currency="usd")
    assert validate_label(good(salary=s))["salary"] == dict(min=55.0, max=55.0, period="HOURLY", currency="USD")


def test_store_saves_resumes_and_lets_the_latest_label_win(tmp_path):
    path = tmp_path / "labels.jsonl"
    store = LabelStore(path)
    store.save(validate_label(good(job_id=1, skills="Python")))
    store.save(validate_label(good(job_id=2, skills="SQL")))
    store.save(validate_label(good(job_id=1, skills="Python\nGo")))      # a correction
    reopened = LabelStore(path)
    assert reopened.labeled_ids() == {1, 2}
    assert reopened.get(1)["skills"] == ["Python", "Go"]
    assert len(path.read_text().splitlines()) == 3                      # append-only: history is kept
    assert all(json.loads(line)["job_id"] for line in path.read_text().splitlines())


def test_next_item_serves_dev_before_test_and_skips_labeled(tmp_path):
    sample = [dict(job_id=1, split="test"), dict(job_id=2, split="dev"), dict(job_id=3, split="dev"),
              dict(job_id=4, split="test")]
    store = LabelStore(tmp_path / "l.jsonl")
    assert [store.next_item(sample)["job_id"]] == [2]
    store.save(validate_label(good(job_id=2)))
    assert store.next_item(sample)["job_id"] == 3
    for j in (3, 1, 4):
        store.save(validate_label(good(job_id=j)))
    assert store.next_item(sample) is None
    assert store.progress(sample) == dict(done=4, total=4, dev_done=2, dev_total=2)


def test_assisted_flag_is_kept_so_results_can_be_reported_blind_only():
    assert validate_label(good(assisted=True))["assisted"] is True


@pytest.mark.parametrize("skill", [
    "Veeva Systems is looking for a functional Senior QA Engineer",   # a sentence copied from the posting
    "x" * 61,
])
def test_a_sentence_is_not_a_skill(skill):
    with pytest.raises(ValueError, match="skill"):
        validate_label(good(skills=f"Python\n{skill}"))


def test_normal_multi_word_skills_are_fine():
    assert validate_label(good(skills="Black Box Testing\nApache Spark\nCI/CD pipelines"))["skills"] == [
        "Black Box Testing", "Apache Spark", "CI/CD pipelines"]
