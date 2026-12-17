"""Ask an LLM for a posting's skills, role family and stated salary, validate the answer, and keep the cost."""
from dataclasses import dataclass

from extraction.llm_client import BudgetExceeded, LLMError
from extraction.schema import ROLE_FAMILIES, ExtractionError, parse_extraction

SYSTEM_PROMPT = f"""You extract structured data from one job posting. Reply with a single JSON object and nothing else:
{{"skills": [string], "role_family": string, "salary": null or {{"min": number, "max": number, "period": string, "currency": string}}}}

SKILLS: named, specific, learnable things the posting asks for or prefers: technologies, tools, programming languages,
frameworks, platforms, methods, certifications, licenses, named domain knowledge (examples: Python, Apache Kafka, Agile,
PMP, CPA, BLS, HIPAA, QuickBooks, forklift operation). Required and preferred skills both count; list each once.
Do NOT include: soft skills (communication, teamwork, "self-starter"), generic duties ("answer phones", "manage a team"),
degrees, years of experience, seniority, benefits, or facts about the employer.
Rules: use the shortest common name ("Python", not "Python programming"); no versions ("Python 3" becomes "Python");
split lists ("AWS/Azure" becomes two skills); do not infer skills the text does not mention; if there are none, return [].

ROLE_FAMILY: the single best match for what the person will do (judge by the duties, not only the title), exactly one of:
{" | ".join(ROLE_FAMILIES)}. Use "Other" only when none fits.

SALARY: only if a pay figure is written in the text; never infer or look it up. One figure goes in both min and max.
period is YEARLY, MONTHLY, BIWEEKLY, WEEKLY or HOURLY, exactly as the text states (do not convert); currency is a 3-letter
code. If several ranges are given, use the one for the posting's own location, else the lowest min and highest max.
Ignore bonuses, commissions and equity. Otherwise salary is null."""

REPAIR_PROMPT = "That was not valid JSON in the required shape. Reply again with only the JSON object, nothing else."


@dataclass
class ExtractionResult:
    job_id: int
    ok: bool
    extraction: object = None
    error: str | None = None
    attempts: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    latency_s: float = 0.0
    raw: str = ""


class LLMExtractor:
    def __init__(self, client, model, response_format=None, max_chars=12000, max_tokens=800, tag=None,
                 system_prompt=SYSTEM_PROMPT):
        self.client, self.model, self.response_format = client, model, response_format
        self.max_chars, self.max_tokens, self.tag, self.system_prompt = max_chars, max_tokens, tag, system_prompt

    def _user_message(self, posting):
        text = (posting.get("description") or "")[: self.max_chars]
        return {"role": "user", "content": f"Job title: {posting.get('title') or ''}\n\nPosting:\n{text}"}

    def extract(self, posting):
        messages = [{"role": "system", "content": self.system_prompt}, self._user_message(posting)]
        out = ExtractionResult(job_id=posting["job_id"], ok=False)
        for attempt in (1, 2):                      # one repair attempt, then a recorded failure
            try:
                res = self.client.chat(self.model, messages, response_format=self.response_format,
                                       max_tokens=self.max_tokens, tag=self.tag)
            except BudgetExceeded:
                raise                               # stop the whole run: never swallow the spending cap
            except LLMError as e:
                out.attempts, out.error = attempt, str(e)
                return out
            out.attempts = attempt
            out.prompt_tokens += res.usage.prompt_tokens
            out.completion_tokens += res.usage.completion_tokens
            out.cost_usd += res.cost_usd
            out.latency_s += res.latency_s
            out.raw = res.text
            try:
                out.extraction, out.ok, out.error = parse_extraction(res.text), True, None
                return out
            except ExtractionError as e:
                out.error = f"invalid JSON from the model: {e}"
                messages = messages + [{"role": "assistant", "content": res.text}, {"role": "user", "content": REPAIR_PROMPT}]
        return out
