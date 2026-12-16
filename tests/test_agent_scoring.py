import pytest

from eval.agent_scoring import is_refusal, skills_mentioned, states_count, summarize


def test_expected_skills_are_found_under_any_spelling_in_the_answer():
    answer = "Data engineers need Python and SQL, plus Kafka and k8s for infrastructure."
    assert skills_mentioned(answer, ["Python", "SQL", "Apache Kafka", "Kubernetes", "Terraform"]) == pytest.approx(4 / 5)


def test_skill_matching_respects_word_boundaries():
    assert skills_mentioned("JavaScript only", ["Java"]) == 0.0
    assert skills_mentioned("We use NoSQL stores", ["SQL"]) == 0.0
    assert skills_mentioned("C++ and C#", ["C++", "C#"]) == 1.0


def test_nothing_expected_is_a_perfect_score_not_a_division_error():
    assert skills_mentioned("anything", []) == 1.0


def test_the_stated_number_of_postings_is_matched_with_or_without_a_thousands_separator():
    assert states_count("Based on 1,514 postings", 1514) and states_count("Based on 1514 postings", 1514)
    assert not states_count("Based on 1,500 postings", 1514)
    assert not states_count("about 151 postings", 1514)          # a substring of another number is not a match


@pytest.mark.parametrize("answer,expected", [
    ("I can't answer that. The dataset is a single snapshot.", True),
    ("There is no historical data, so a trend is not possible.", True),
    ("The data doesn't include earlier periods.", True),
    ("Python appears in 62% of the 136 matching postings.", False),
])
def test_refusals_are_recognised(answer, expected):
    assert is_refusal(answer) is expected


def test_the_summary_averages_by_question_kind_and_reports_cost_and_latency_percentiles():
    rows = [
        dict(kind="skills", faithfulness=1.0, correct=1.0, tool_ok=True, cost_usd=0.001, latency_s=2.0, steps=2),
        dict(kind="skills", faithfulness=0.5, correct=0.5, tool_ok=True, cost_usd=0.003, latency_s=4.0, steps=2),
        dict(kind="unanswerable", faithfulness=None, correct=1.0, tool_ok=True, cost_usd=0.002, latency_s=3.0, steps=1),
    ]
    s = summarize(rows)
    assert s["n"] == 3 and s["by_kind"]["skills"]["correct"] == 0.75 and s["by_kind"]["skills"]["n"] == 2
    assert s["faithfulness"] == 0.75 and s["faithfulness_n"] == 2      # unscored questions are left out of the mean, and counted
    assert s["by_kind"]["skills"]["faithfulness_n"] == 2 and s["by_kind"]["unanswerable"]["faithfulness_n"] == 0
    assert s["cost_usd"] == pytest.approx(0.006) and s["latency_p50"] == 3.0 and s["tool_ok"] == 1.0
