from datetime import date
from decimal import Decimal

from search.index_postings import row_to_doc


def test_a_snowflake_row_becomes_a_search_document():
    row = dict(job_id=Decimal(7), title="Data Engineer", company_name="Acme", location="Austin, TX",
               role_family="Data Engineering", listed_date=date(2024, 4, 1), salary_min_yearly=Decimal("120000.0"),
               salary_max_yearly=None, is_repost=False, job_posting_url="https://e.com/7", skills="Python|SQL",
               description="Build pipelines.")
    doc = row_to_doc(row)
    assert doc["job_id"] == 7 and isinstance(doc["job_id"], int)
    assert doc["salary_min_yearly"] == 120000.0 and doc["salary_max_yearly"] is None
    assert doc["listed_date"] == "2024-04-01" and doc["skills"] == ["Python", "SQL"]


def test_postings_without_skills_or_text_still_index():
    doc = row_to_doc(dict(job_id=1, title="x", company_name=None, location=None, role_family="Other", listed_date=None,
                          salary_min_yearly=None, salary_max_yearly=None, is_repost=True, job_posting_url=None,
                          skills=None, description=None))
    assert doc["skills"] == [] and doc["description"] == "" and doc["is_repost"] is True
