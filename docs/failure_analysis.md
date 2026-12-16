# Failure analysis (Phase 2)

What was measured, where it fell short, and what each shortfall taught. Numbers come from `data/eval/runs/` and were
produced by `python -m eval.retrieval_eval run` and `python -m eval.agent_eval` on 2026-12-16.

**Not covered yet: skill extraction accuracy.** That needs the 200 hand-labeled postings; the labeling tool and the
evaluation harness are built and tested, but the labels are not done, so there is no accuracy number and no extraction
failure analysis. Nothing below should be read as one.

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
