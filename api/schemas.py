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
