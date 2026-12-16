"""Build the WHERE clause for the explorer. Pure functions: every user-supplied value is bound as a
parameter (never pasted into the SQL text), and role words are reduced to a safe alphabet first."""
import re

MAX_TOKENS = 6
SCHEMA = "SKILLPULSE.ANALYTICS"


def role_tokens(role, limit=MAX_TOKENS):
    """'Senior Data_Engineer %' -> ['senior', 'data', 'engineer']. Keeps + # . so C++ and C# survive."""
    return re.findall(r"[a-z0-9+#.]+", (role or "").lower())[:limit]


def build_filter(role, salary_min, salary_max, skills):
    """Returns (where_sql, args) over the fact table aliased as f. Reposts are always excluded so one
    company re-posting identical text 500 times cannot dominate the skill counts."""
    clauses, args = ["not f.is_repost"], []
    for token in role_tokens(role):
        clauses.append("f.title ilike %s")
        args.append(f"%{token}%")
    # the salary filter means "the posted range overlaps mine"; postings without a salary never match it
    if salary_min is not None:
        clauses.append("f.salary_max_yearly >= %s")
        args.append(salary_min)
    if salary_max is not None:
        clauses.append("f.salary_min_yearly <= %s")
        args.append(salary_max)
    for skill in skills:
        clauses.append(f"exists (select 1 from {SCHEMA}.bridge_posting_skill b "
                       f"where b.job_id = f.job_id and b.skill_name = %s)")
        args.append(skill)
    return " and ".join(clauses), args


def phrase_pattern(role):
    """'data engineer' -> '%data engineer%': titles holding the words together rank above titles that merely
    contain both words somewhere. One word (or none) has no phrase to prefer, so it matches everything."""
    tokens = role_tokens(role)
    return f"%{' '.join(tokens)}%" if len(tokens) > 1 else "%"
