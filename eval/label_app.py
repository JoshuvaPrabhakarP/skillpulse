"""Local labeling tool, in review mode. Run: .venv/bin/uvicorn eval.label_app:app --port 8100  ->  http://localhost:8100

Each posting comes with a draft written by a model (eval.make_drafts); the human corrects it instead of writing from scratch.
Because a draft nudges the person correcting it, every label records which model drafted it and whether it was changed, and
the model that wrote the drafts must be left out of the scoring (eval.run_eval refuses to score it).
"""
import json
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from eval.labels import ROLE_FAMILIES, LabelStore, validate_label
from eval.metrics import skill_key
from eval.sampling import SAMPLE_PATH
from extraction.baseline import find_skills

LABELS_PATH = "data/eval/labels.jsonl"
DRAFTS_PATH = "data/eval/drafts.jsonl"
PAGE_PATH = Path(__file__).with_name("label.html")
HIDDEN = {"role_family"}          # the sample's stratum is a rule-based guess: never shown


class Salary(BaseModel):
    min: float
    max: float
    period: str
    currency: str


class LabelIn(BaseModel):
    job_id: int
    skills: str
    role_family: str
    salary: Salary | None = None
    notes: str = ""
    assisted: bool = False


def _same(draft, label):
    """Did the human leave the draft exactly as it was (spelling and case of skills aside)?"""
    return ({skill_key(s) for s in draft["skills"]} == {skill_key(s) for s in label["skills"]}
            and draft["role_family"] == label["role_family"] and draft["salary"] == label["salary"])


def create_app(sample_path=SAMPLE_PATH, labels_path=LABELS_PATH, assist_splits=None, drafts_path=DRAFTS_PATH):
    # Without a draft, the keyword dictionary can still suggest skills; on the test split that is off by default.
    if assist_splits is None:
        assist_splits = tuple(os.getenv("LABEL_ASSIST_SPLITS", "dev").split(","))
    sample = [json.loads(line) for line in Path(sample_path).read_text().splitlines() if line.strip()]
    store = LabelStore(labels_path)
    by_id = {r["job_id"]: r for r in sample}
    drafts = {}
    if drafts_path and Path(drafts_path).exists():
        for line in Path(drafts_path).read_text().splitlines():
            d = json.loads(line) if line.strip() else None
            if d and d.get("ok"):                       # a draft that failed to parse is just not offered
                drafts[d["job_id"]] = dict(model=d["model"], skills=d["skills"], role_family=d["role_family"], salary=d["salary"])

    def view(r):
        out = {k: v for k, v in r.items() if k not in HIDDEN}
        out["suggestions"] = find_skills(r["description"]) if r["split"] in assist_splits else None
        out["draft"] = drafts.get(r["job_id"])
        return out

    app = FastAPI(title="SkillPulse labeling tool")

    @app.get("/api/item")
    def item(job_id: int | None = None):
        if job_id is not None:
            if job_id not in by_id:
                raise HTTPException(404, f"no such posting {job_id}")
            return {**view(by_id[job_id]), "label": store.get(job_id), "progress": store.progress(sample)}
        nxt = store.next_item(sample)
        return dict(done=True) if nxt is None else {**view(nxt), "label": None, "progress": store.progress(sample)}

    @app.post("/api/label")
    def label(body: LabelIn):
        if body.job_id not in by_id:
            raise HTTPException(404, f"no such posting {body.job_id}")
        try:
            clean = validate_label(body.model_dump())
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        draft = drafts.get(body.job_id)
        if draft:                                       # reviewed from a draft: record whose, and whether it was changed
            clean.update(assisted=True, draft_model=draft["model"], edited=not _same(draft, clean))
        store.save(clean)
        return dict(saved=body.job_id, progress=store.progress(sample))

    @app.get("/api/labeled")
    def labeled():
        """Everything already saved, so a past label can be reopened and corrected."""
        return [dict(job_id=j, title=by_id[j]["title"], split=by_id[j]["split"], skills=len(store.get(j)["skills"]))
                for j in store.labeled_order() if j in by_id]

    @app.get("/api/progress")
    def progress():
        return store.progress(sample)

    @app.get("/", response_class=HTMLResponse)
    def page():
        return PAGE_PATH.read_text().replace("__FAMILIES__", json.dumps(ROLE_FAMILIES))

    return app


def __getattr__(name):
    if name == "app":
        return create_app()
    raise AttributeError(name)
