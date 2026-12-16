from extraction.extract_skills import skill_rows


def test_rows_are_job_id_and_skill_pairs_in_posting_order():
    rows = skill_rows([(1, "Python and SQL"), (2, "a friendly team"), (3, "Docker, Kubernetes")], workers=1)
    assert rows == [(1, "Python"), (1, "SQL"), (3, "Docker"), (3, "Kubernetes")]


def test_missing_descriptions_are_skipped_not_fatal():
    assert skill_rows([(1, None), (2, ""), (3, "Python")], workers=1) == [(3, "Python")]


def test_parallel_and_serial_extraction_agree():
    postings = [(i, "Python SQL Airflow" if i % 2 else "Docker AWS") for i in range(50)]
    assert skill_rows(postings, workers=1) == skill_rows(postings, workers=3, chunk=7)
