# Labeling guidelines

Ground truth for measuring the extractor: 200 postings, each drafted by a model and corrected by hand. The tool shows the draft as removable skill chips with the role family and salary already filled in; your job is to review every field, not to write from scratch.
About 50 are a **dev** set used to tune the extraction prompt; the other ~150 are a **test** set that is not looked at until the final measurement.

Label each posting with three things: skills, role family, salary.

## 1. Skills

The draft is a starting point, not an answer: remove every chip that is not a skill under the rules below, and add what is missing (type it and press Enter, or select text in the posting and press **Alt+A**).

A skill is a **named, specific, learnable thing** the posting asks for or prefers: a technology, tool, programming language, framework, platform, method, certification, license or named domain knowledge.

Include (examples):
- Tech: `Python`, `SQL`, `Apache Kafka`, `AWS`, `Docker`, `React`, `Tableau`
- Methods: `Agile`, `CI/CD`, `Six Sigma`
- Certifications and licenses: `PMP`, `CPA`, `RN license`, `BLS`, `CDL Class A`
- Named domain knowledge: `GAAP`, `HIPAA`, `ICD-10`, `forklift operation`, `QuickBooks`

Exclude:
- Soft skills and traits (communication, teamwork, "self-starter", "detail oriented")
- Generic duties ("answer phones", "lift 50 lbs", "manage a team")
- Degrees, years of experience, seniority
- Benefits, company facts, and anything about the employer rather than the candidate

Rules for consistency:
1. **Required and preferred both count.** Do not label the same thing twice.
2. **Shortest common name.** `Python`, not `Python programming`; `SQL`, not `SQL queries`.
3. **No versions**: `Python 3` becomes `Python`; `Java 11` becomes `Java`.
4. **Split lists**: `AWS/Azure` is two skills; `Tableau or Power BI` is two skills.
5. **Use the common form of the name**: `JavaScript`, `PostgreSQL`, `Node.js`.
6. **Do not infer.** If "ETL" is not in the text, do not add `Informatica` because it is typical for the role.
7. If the posting names no skills at all, leave the box empty: that is a valid answer.

## 2. Role family

Pick the one family that best describes **what the person will do** (read the description, not only the title). Use `Other` only when none fits.

Tech: Machine Learning / AI, Data Engineering, Data Science, Data Analytics / BI, DevOps / Cloud / SRE, Security, QA / Test Automation, Software Engineering.
Non-tech: Healthcare, Sales, Customer Service, Retail & Food Service, Management & Operations, Finance & Accounting, Trades & Logistics, Other.

Ties: choose the family of the main day-to-day work. A "Software Sales Executive" sells, so Sales. A "Salesforce Developer" builds software, so Software Engineering.

## 3. Salary

Only if a pay figure is **written in the description text**. Never infer or look it up.
- Tick "Salary stated", then enter min, max, period and currency.
- One figure ("$25 an hour"): put it in both min and max.
- Several ranges (by location or level): use the one that matches this posting's location; if none does, take the lowest min and the highest max.
- Ignore bonuses, commissions, equity and benefits values.
- Period is what the text says (hourly, yearly, ...); do not convert. The tool shows the yearly equivalent underneath, and the extractor is scored on yearly equivalents.

## Pace and hygiene
- Label in sittings of 20-30 postings, so quality does not fade.
- Do the dev set first; it is served first.
- If a label turns out wrong, open the posting again with "Edit previous"; corrections are kept, history is not lost.
- Do not trust the draft: it is written by a model and is often over-inclusive (generic duties, domain words like "SaaS"). Judge each chip against the rules above.
- The labels record which model drafted them and whether you changed anything; that model is left out of the scoring so it is not graded against its own errors.
