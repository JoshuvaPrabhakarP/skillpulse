import pytest

from extraction.baseline import find_skills


def test_finds_named_skills_with_canonical_spelling_in_order_of_appearance():
    text = "We use python and Apache Kafka with k8s on amazon web services. Also PYTHON again."
    assert find_skills(text) == ["Python", "Apache Kafka", "Kubernetes", "AWS"]


@pytest.mark.parametrize("text,absent", [
    ("Strong JavaScript skills", "Java"),            # Java is not a prefix of JavaScript
    ("Experience with NoSQL stores", "SQL"),
    ("PostgreSQL administration", "SQL"),
    ("Please go to the portal and report to the manager", "Go"),
    ("We excel in a fast-paced team", "Excel"),      # the verb, not the spreadsheet
    ("Lean on your teammates", "Six Sigma"),
])
def test_does_not_match_inside_other_words_or_as_ordinary_english(text, absent):
    assert absent not in find_skills(text)


@pytest.mark.parametrize("text,expected", [
    ("5 years of C++ and C# experience", ["C++", "C#"]),
    ("Build services in .NET and ASP.NET", [".NET", "ASP.NET"]),
    ("Proficient in Excel and Power BI", ["Excel", "Power BI"]),
    ("Postgres, MySQL or SQL Server", ["PostgreSQL", "MySQL", "SQL Server"]),
    ("CI/CD pipelines, Docker, Terraform", ["CI/CD", "Docker", "Terraform"]),
    ("Current BLS and ACLS certification", ["BLS", "ACLS"]),
    ("black box testing and regression testing", ["Black Box Testing", "Regression Testing"]),
])
def test_symbol_names_aliases_and_non_tech_terms(text, expected):
    assert find_skills(text) == expected


def test_a_posting_with_no_known_skills_gives_an_empty_list():
    assert find_skills("We are a friendly team that values kindness.") == []
