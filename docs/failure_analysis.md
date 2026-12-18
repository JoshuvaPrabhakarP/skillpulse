# Failure analysis (Phase 2)

What was measured, where it fell short, and what each shortfall taught. Numbers come from `data/eval/runs/` and were
produced by `python -m eval.retrieval_eval run` and `python -m eval.agent_eval` on 2026-12-16.

Section 4 covers skill extraction (measured 2026-12-17). **Read its first paragraph before quoting any extraction number:** the
answer key was written by a reviewer model, not by hand.

## 1. Retrieval (keyword vs vector vs hybrid)

Setup: 200 postings sampled across all role families; for each, an LLM wrote the search a job seeker might type to find
it (rejecting any query that contained the exact title or the company name, which would let keyword search win by copying).
A search succeeds if the source posting is in the top 10. The hybrid weight was chosen on the first 100 queries; the headline
numbers below use the other 100.

| Mode | Hit@10 | MRR@10 | A posting with the same title in the top 10 | Share of the top 10 in the right role family |
|---|---|---|---|---|
| keyword (BM25) | 23.0% | 0.110 | 25.0% | 53.4% |
| vector (bge-small, local) | 29.0% | 0.152 | 38.0% | 61.3% |
| hybrid (keyword weight 0.3, vector 1.0) | 30.0% | 0.143 | 38.0% | 63.0% |

What the numbers do and do not say:
- **The strict metric understates quality.** Only the exact source posting counts, but the data holds many near-identical
  postings. For the query "functional QA automation SaaS agile" (source: a Senior QA Engineer posting) vector search returned
  "Automation Tester", "Senior Quality Assurance Automation..." and "Quality Assurance Automation Engineer": good results, scored
  as a miss. The soft columns (same title; same role family) show the gap.
- **Meaning beats keywords** on these natural-language queries, as expected: they use words the postings do not (for example "PT" for
  physical therapist).
- **Equal-weight fusion was worse than vector alone** (26% vs 29% Hit@10 on the held-out half): the weak keyword list dragged the
  fused ranking down. Down-weighting keywords to 0.3 recovered it. The hybrid gain over vector alone (30% vs 29%) is within noise at
  100 queries, so the honest summary is "vector and hybrid are similar, and both clearly beat keywords".
- **Limits:** one LLM wrote all queries from the posting text, so they share vocabulary with it (this flatters keyword search, which
  makes the vector advantage conservative); 100 held-out queries give roughly a 5-point margin of error; only 111,121 non-repost
  postings are searchable.

## 2. The agent (LangGraph + MCP tools)

19 questions in five kinds, with the expected answer computed from the data (for example the true top skills for each role).
Correctness is checked programmatically; faithfulness (is every claim supported by what the tools returned) is judged by RAGAS
with a different model family than the agent.

| Kind | Questions | Correct | Faithfulness (questions judged) |
|---|---|---|---|
| skills for a role | 6 | 1.00 | 0.83 (6) |
| skills with a salary filter | 4 | 1.00 | 0.89 (3) |
| comparison of two roles | 3 | 1.00 | 0.78 (3) |
| market overview (role families, companies) | 2 | 1.00 | 0.84 (2) |
| unanswerable (trends, opinions, forecasts) | 4 | 0.75 | 0.79 (4) |
| **all** | **19** | **0.95** | **0.82 (18 of 19)** |

The right tool was chosen for every question. Latency p50 3.1 s, p95 9.2 s. Agent cost 3.9 cents for all 19 questions.

Failures found, in the order they were found:
1. **An invented comparison.** Asked about high-paying data engineer roles, the agent wrote that AWS appears "more often than in the
   general market" while its own number (37%) was lower than the 43% it had seen for the whole role in another answer, and it had
   never retrieved a baseline for this question. Fix: an explicit prompt rule not to compare against anything it did not retrieve.
   This is the kind of error only a faithfulness check or a careful read catches.
2. **Unit conversions.** Tools returned fractions (0.6038) and the model reported percentages (60%); judges could not always
   verify the conversion and the model could slip. Fix: tools now return ready-to-quote percentages. Faithfulness rose from 0.75 to
   0.82 after this and the judge fix below, partly because more questions could be judged.
3. **An opinion beyond the data.** "What is the best programming language to learn first?" got a data-backed ranking (Python and SQL
   lead) followed by an argument for Python as a first language that the data cannot support. Scored as the one failure. The answer
   is useful but not faithful to its sources, and the agent's instructions do not yet draw the line between "most requested" and
   "best to learn".
4. **Lower faithfulness on table-heavy answers (0.65-0.72)**, for example the DevOps and software engineer skill tables. The numbers in
   the tables match the tool output, so part of this is the judge's strictness with long tables; this was not investigated further,
   so the 0.82 is a measurement of "agent plus judge", not a clean property of the agent.

Measurement caveats: the faithfulness judge is itself an LLM and two judges disagreed substantially at first (0.83 vs 0.35 on the same
answer) until the tool outputs and the dataset facts given to the judge were fixed; one question was not judged because the judge ran
out of output tokens; 19 questions is a small set; the questions were written by the same person who built the agent.

## 3. Infrastructure lessons that cost time

- **A listed price is not availability.** 78 chat models on the account had serverless prices; only 23 actually answered (the rest are
  dedicated-endpoint only), and no embedding model was serverless. Always probe before planning around a model.
- **Reasoning models spend their output budget thinking.** With a 40-token limit the visible reply was empty for 600 straight attempts
  (8 cents wasted); the fix was a larger limit and a circuit breaker that stops after 20 failed attempts with nothing kept.
- **Async lifetimes.** The MCP connection opened inside the first web request broke every later request ("attempted to exit a cancel
  scope that isn't the current task's"); it now lives in one dedicated owner task.

## 4. Skill extraction (2026-12-17)

### What the numbers are, and are not
The planned answer key was 200 hand-labeled postings. It was built differently, by the owner's decision: a model (`Step-5`)
drafted all 200 postings, and a stronger model (`Kimi K3.1 Pro`) reviewed each draft against the labeling rules and wrote the
final label. The owner reviewed 7 postings by hand (4 were accepted unchanged within seconds, so they are not independent checks).
**So every number below is agreement with a reviewer model's labels, not accuracy against human ground truth.** Neither the drafter
nor the reviewer is scored. The reviewer's own error rate against a human has not been measured.

The reviewer changed 159 of 193 drafts (82%): it removed vague items (for example "Healthcare regulations", "APTA-accredited physical
therapy education") and added missed ones, taking the average from 14.5 skills per draft to 12.7 per label.

### Model comparison on the 50 dev postings
Models were compared on dev only; the test set was not looked at until one model was chosen by a rule fixed beforehand (highest dev
skills F1).

| Extractor | Skills F1 | Precision | Recall | Role family | Failed | Cost / 50 | Latency |
|---|---|---|---|---|---|---|---|
| DeepSeek V4.1 Flash (1214) | **75.0%** | 70.7% | 79.8% | 82% | 4% | $0.049 | 2.9 s |
| GLM 5.3 Flash (6,000-token limit) | 74.4% | 87.6% | 64.6% | 80% | 0% | $0.037 | 4.3 s |
| MiniMax M3.1 Flash | 66.1% | 59.4% | 74.5% | 84% | 0% | $0.012 | 0.7 s |
| Qwen3.5 9B (6,000-token limit) | 63.1% | 81.3% | 51.6% | 72% | 18% | $0.141 | 50.2 s |
| Dictionary baseline | 39.6% | 94.3% | 25.0% | 70% | 0% | $0 | 0 |

GLM 5.3 Flash and Qwen3.5 9B are reasoning models: at the default 800-token output limit they failed on 38% and 100% of postings
because their thinking used the limit up. They were rerun with a larger limit so they were not scored on an artifact; the first
runs are kept in `data/eval/runs/`.

### Result on the 150 test postings
| Extractor | Skills F1 | Precision | Recall | Role family | Salary stated (P / R) | Salary value right | Failed | Cost |
|---|---|---|---|---|---|---|---|---|
| **DeepSeek V4.1 Flash (selected on dev)** | **78.6%** | 72.2% | 86.2% | **90.7%** | 98.3% / 98.3% | 96.6% of 58 | 0 | $0.166 |
| GLM 5.3 Flash | 77.0% | 87.2% | 69.0% | 86.7% | 98.3% / 98.3% | 96.6% of 58 | 0 | $0.115 |
| Dictionary baseline | 39.4% | 89.1% | 25.3% | 67.3% | 100% / 0% | n/a | 0 | $0 |

The selected model doubles the baseline's skills F1 (78.6% vs 39.4%) and finds a salary the baseline cannot read at all. By group,
on tech postings (71): F1 83.3%, role family 97.2%; on non-tech postings (79): F1 69.0%, role family 84.8%. DeepSeek and GLM are
within 1.6 points of each other on skills F1, which is inside the noise for this sample size; they differ in character: DeepSeek
finds more (recall 86%, precision 72%) and GLM is stricter (precision 87%, recall 69%).

### Where the selected model fails
Scored against the reviewer's labels, on 150 test postings: 1,673 matches, 644 extra skills (false positives), 267 missed (false negatives).
1. **Over-inclusion is the main error (precision 72%).** The extra skills are mostly generic duties and broad domain words that the
   reviewer pruned: "Automation", "Troubleshooting", "Inventory management", "Budget management", "Project management", "Reporting",
   "Customer Service", "Valid driver's license". Many are defensible, which says as much about the reviewer's strictness as about the
   extractor: the boundary between a named skill and a generic duty is judged, not defined.
2. **Non-tech postings are worse.** F1 is 69% (tech 83%), and Retail & Food Service (F1 0.48, 80 extra vs 41 matched) and Customer Service
   (0.53) are the weakest families: their postings are full of duties ("receiving", "shipping", "purchase orders") that read like skills.
   Four tech families score 0.87 and QA 0.85, but Security (0.77), Data Analytics / BI (0.75) and DevOps (0.80) are weaker.
3. **Misses are specific and unusual.** The 267 missed skills are mostly one-off, long-tail names ("Cisco MSO", "Multi-pod ACI", "NYS Pharmacist
   License", "GMP auditing", "JSEA") plus spelling variants the matcher counts as different ("Apache Spark" vs "Spark",
   "Amazon Redshift" vs "Redshift", "Data Analytics"): a share of the false positives and false negatives are the same skill
   under two names, so the real error is somewhat lower than the numbers say.
4. **Role family errors (9.3%)** are borderline cases: "Other" vs Healthcare, "Management & Operations" vs "Other", Retail vs Management.
5. **Salary is nearly solved**: both models read stated pay correctly in 96.6% of the 58 postings where both found one, and the stated-or-not
   decision is right 98.3% of the time. Only the dictionary baseline cannot do it.

### What this does not show
- No human check of the reviewer, so the true accuracy could be higher or lower. A 20-posting hand spot-check would put an error bar on it.
- The answer key and the best-scoring model both lean toward "include what looks like a skill"; a stricter or looser human could move
  precision and recall in either direction.
- 150 test postings is a small sample, and the differences between the top two models are within noise.
- The reviewer was chosen by reading output on 8 postings, not by a formal comparison.

### What it cost
The review was the expensive part: **$9.72** (295 calls), far above the $6-7 estimated. Kimi K3.1 Pro is a reasoning model that spends about
3,000 tokens thinking per posting. The first run used a 4,000-token limit, so 79 calls were cut off, failed, and were billed again on the
repair attempt. Lesson: measure a trial run's *completion-token* usage, not only the price per token, before sizing a batch. The model comparison
and test runs cost about $0.6 together. Total tracked model spend for the project: about $10.8 (RAGAS judge calls are not in that log).

## 5. The fine-tuned student (2026-12-17)

Qwen3.5-9B with a LoRA adapter trained on about 3,000 DeepSeek-labeled postings scored **69.4% skills F1 on the 150 test postings**
(precision 60.1%, recall 82.1%), against 78.6% for DeepSeek itself and 39.4% for the dictionary baseline. On the 50 dev postings it
scored 63.6% vs 63.1% for the same model untuned.

1. **It inherited and amplified the teacher's over-inclusion.** Precision fell from 81% (untuned) to 54% on dev while recall rose from 52% to 77%; net F1 barely moved. The training labels average 15.5 skills a posting, more than the reviewer keeps.
2. **Non-tech postings are the weak spot again:** F1 54.4% on 79 non-tech test postings vs 76.6% on 71 tech ones; role-family accuracy 74.7% vs 90.1%.
3. **8.7% of test extractions still failed** (6% on dev), down from 18% untuned: the model still sometimes runs out of output budget before producing the JSON.
4. **Latency stayed high (about 29 s a posting)**, so serving it is slow as well as costly (about $5.49 an hour for the GPU).

What would be tried next: train on the reviewer-corrected labels instead of the teacher's raw labels (the student would learn the pruned style); one learning-rate/epoch search; score with parallel workers. Not done.
