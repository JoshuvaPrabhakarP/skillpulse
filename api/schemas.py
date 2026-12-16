from pydantic import BaseModel


class Role(BaseModel):
    slug: str
    role_family: str
    postings: int
    unique_postings: int
    share_of_postings: float
    median_salary_mid: float | None
    remote_share: float


class FunctionCount(BaseModel):
    function_code: str
    function_name: str
    postings: int
    pct_of_role_postings: float


class CompanyCount(BaseModel):
    company_id: int
    company_name: str
    postings: int
    unique_postings: int


class PostingOut(BaseModel):
    job_id: int
    title: str
    company_name: str
    location: str | None
    role_family: str
    salary_min_yearly: float | None
    salary_max_yearly: float | None
    job_posting_url: str | None
    skills: list[str]


class SkillStat(BaseModel):
    skill: str
    postings: int
    pct: float


class ExploreResponse(BaseModel):
    matched: int
    with_salary: int
    postings: list[PostingOut]
    skills: list[SkillStat]
