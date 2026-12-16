import pytest

from eval.metrics import evaluate, salary_scores, skill_key, skill_scores


def test_spellings_of_one_skill_are_equal_and_unknown_skills_ignore_case_and_punctuation():
    assert skill_key("k8s") == skill_key("Kubernetes") == skill_key("kubernetes")
    assert skill_key("Apache Kafka") == skill_key("kafka")
    assert skill_key("Node.js") == skill_key("NodeJS")
    assert skill_key("Diffusion Models") == skill_key("diffusion-models")   # not in the dictionary: normalised
    assert skill_key("Python") != skill_key("Java")


def test_micro_precision_recall_f1_over_all_postings():
    gold = [["Python", "SQL", "Airflow"], ["Docker"]]
    pred = [["python", "SQL", "Spark"], ["Docker", "Kubernetes"]]
    s = skill_scores(pred, gold)
    # tp = Python, SQL, Docker = 3; fp = Spark, Kubernetes = 2; fn = Airflow = 1
    assert (s["tp"], s["fp"], s["fn"]) == (3, 2, 1)
    assert s["precision"] == pytest.approx(3 / 5) and s["recall"] == pytest.approx(3 / 4)
    assert s["f1"] == pytest.approx(2 * 0.6 * 0.75 / (0.6 + 0.75))


def test_empty_cases_do_not_divide_by_zero_and_a_correct_empty_posting_scores_one():
    s = skill_scores([[], []], [[], []])
    assert s["precision"] == s["recall"] == s["f1"] == 1.0 and s["posting_f1"] == 1.0
    s = skill_scores([[]], [["Python"]])
    assert s["recall"] == 0.0 and s["precision"] == 1.0 and s["f1"] == 0.0


def test_posting_level_f1_is_averaged_so_one_long_posting_cannot_dominate():
    gold = [["A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "A9", "A10"], ["B1"]]
    pred = [["A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "A9", "A10"], []]
    s = skill_scores(pred, gold)
    assert s["recall"] == pytest.approx(10 / 11) and s["posting_f1"] == pytest.approx(0.5)


def sal(lo, hi, period="YEARLY"):
    return dict(min=lo, max=hi, period=period, currency="USD")


def test_salary_is_scored_on_presence_and_on_yearly_equivalent_values():
    gold = [sal(120000, 150000), sal(55, 70, "HOURLY"), None, sal(90000, 100000)]
    pred = [sal(120000, 150000), sal(114400, 145600), sal(50000, 60000), None]
    s = salary_scores(pred, gold)
    # presence: pred has 3, gold has 3, both have 2 -> precision 2/3, recall 2/3
    assert s["presence_precision"] == pytest.approx(2 / 3) and s["presence_recall"] == pytest.approx(2 / 3)
    assert s["value_accuracy"] == 1.0           # 55-70 hourly == 114,400-145,600 yearly; value check only where both stated
    assert s["both_stated"] == 2


def test_salary_values_off_by_more_than_one_percent_are_wrong():
    s = salary_scores([sal(100000, 150000)], [sal(100000, 160000)])
    assert s["value_accuracy"] == 0.0


def test_evaluate_counts_failed_extractions_as_empty_predictions_and_splits_by_group():
    rows = [
        dict(job_id=1, gold=dict(skills=["Python"], role_family="Data Engineering", salary=None),
             pred=dict(skills=["Python"], role_family="Data Engineering", salary=None), ok=True),
        dict(job_id=2, gold=dict(skills=["BLS"], role_family="Healthcare", salary=None),
             pred=None, ok=False),                       # the model's reply was unusable
    ]
    r = evaluate(rows)
    assert r["n"] == 2 and r["failures"] == 1 and r["failure_rate"] == 0.5
    assert r["skills"]["recall"] == 0.5                  # the failed posting's BLS counts as missed
    assert r["role_family_accuracy"] == 0.5
    assert r["by_group"]["tech"]["skills"]["f1"] == 1.0 and r["by_group"]["non_tech"]["skills"]["f1"] == 0.0
