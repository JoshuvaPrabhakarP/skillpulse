from datetime import date
from decimal import Decimal

from search.index_postings import row_to_doc


def test_a_snowflake_row_becomes_a_search_document():
    row = dict(job_id=Decimal(7), title="Data Engineer", company_name="Acme", company_id=Decimal(3), location="Austin, TX",
               role_family="Data Engineering", listed_date=date(2024, 4, 1), salary_min_yearly=Decimal("120000.0"),
               salary_max_yearly=None, salary_mid_yearly=None, remote_allowed=False, is_repost=False,
               job_posting_url="https://e.com/7", skills="Python|SQL", description="Build pipelines.", job_functions=None)
    doc = row_to_doc(row)
    assert doc["job_id"] == 7 and isinstance(doc["job_id"], int)
    assert doc["salary_min_yearly"] == 120000.0 and doc["salary_max_yearly"] is None
    assert doc["listed_date"] == "2024-04-01" and doc["skills"] == ["Python", "SQL"]


def test_postings_without_skills_or_text_still_index():
    doc = row_to_doc(dict(job_id=1, title="x", company_name=None, company_id=None, location=None, role_family="Other", listed_date=None,
                          salary_min_yearly=None, salary_max_yearly=None, salary_mid_yearly=None, remote_allowed=None, is_repost=True,
                          job_posting_url=None, skills=None, description=None, job_functions=None))
    assert doc["skills"] == [] and doc["description"] == "" and doc["is_repost"] is True
    assert doc["job_functions"] == [] and doc["company_id"] == -1 and doc["remote_allowed"] is False


def test_the_new_fields_for_the_aggregates_are_carried_into_the_document():
    doc = row_to_doc(dict(job_id=1, title="x", company_name="A", company_id=Decimal(42), location=None, role_family="Other", listed_date=None,
                          salary_min_yearly=None, salary_max_yearly=None, salary_mid_yearly=Decimal("90000.5"), remote_allowed=True,
                          is_repost=False, job_posting_url=None, skills=None, description=None,
                          job_functions="IT|Information Technology;ENG|Engineering"))
    assert doc["company_id"] == 42 and doc["salary_mid_yearly"] == 90000.5 and doc["remote_allowed"] is True
    assert doc["job_functions"] == ["IT|Information Technology", "ENG|Engineering"]
