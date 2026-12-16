from eval.retrieval_eval import build_query_messages, clean_query, valid_query

POSTING = dict(job_id=1, title="Senior Data Engineer", company_name="Acme Analytics",
               description="Build data pipelines with Python, Airflow and Snowflake. " * 40)


def test_the_prompt_asks_for_a_short_natural_search_and_forbids_copying_the_title_or_company():
    system, user = build_query_messages(POSTING, max_chars=500)
    text = system["content"].lower()
    assert "search" in text and "do not" in text and "title" in text and "company" in text
    assert "Senior Data Engineer" in user["content"] and len(user["content"]) < 700    # description is truncated


def test_model_chatter_is_stripped_from_a_query():
    assert clean_query('  "python pipelines for fintech"\n') == "python pipelines for fintech"
    assert clean_query("Query: remote data engineer airflow snowflake") == "remote data engineer airflow snowflake"
    assert clean_query("data   engineer\nairflow") == "data engineer airflow"


def test_queries_that_copy_the_title_or_name_the_company_are_rejected_as_leaks():
    assert not valid_query("senior data engineer", POSTING)                 # the exact title
    assert not valid_query("Senior Data Engineer at Acme Analytics", POSTING)
    assert not valid_query("jobs at acme analytics", POSTING)               # names the company
    assert valid_query("airflow snowflake pipelines remote", POSTING)


def test_queries_must_be_short_but_not_empty():
    assert not valid_query("", POSTING) and not valid_query("data", POSTING)
    assert not valid_query(" ".join(["word"] * 15), POSTING)
    assert valid_query("python data pipeline role", POSTING)
