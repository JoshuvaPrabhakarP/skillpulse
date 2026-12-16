"""Label schema, validation and a crash-safe store for the hand-labeled evaluation set."""
import json
import os
import re
import time
from pathlib import Path

from extraction.schema import MAX_SKILL_CHARS, MAX_SKILL_WORDS, PERIODS, ROLE_FAMILIES, normalize_salary as _salary  # noqa: E402,F401


def _clean(skill):
    return re.sub(r"\s+", " ", skill).strip()


def parse_skills(raw):
    """One skill per line (commas also split). Case-insensitive duplicates keep the first spelling."""
    seen, out = set(), []
    for part in re.split(r"[\n,]", raw):
        skill = _clean(part)
        if skill and skill.casefold() not in seen:
            seen.add(skill.casefold())
            out.append(skill)
    return out


def validate_label(raw):
    if raw.get("role_family") not in ROLE_FAMILIES:
        raise ValueError(f"role_family must be one of the {len(ROLE_FAMILIES)} known families")
    skills = parse_skills(raw["skills"]) if isinstance(raw.get("skills"), str) else parse_skills("\n".join(raw.get("skills", [])))
    for skill in skills:  # a skill is a short named thing; a pasted sentence is almost always a mistake
        if len(skill) > MAX_SKILL_CHARS or len(skill.split()) > MAX_SKILL_WORDS:
            raise ValueError(f"skill looks like a sentence, not a named skill: '{skill[:50]}...'")
    return dict(job_id=int(raw["job_id"]), skills=skills, role_family=raw["role_family"],
                salary=_salary(raw.get("salary")), notes=(raw.get("notes") or "").strip(),
                assisted=bool(raw.get("assisted", False)))


class LabelStore:
    """Append-only JSON lines; the latest line per job_id wins, so corrections never lose history."""

    def __init__(self, path):
        self.path = Path(path)
        self._latest = {}
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                if line.strip():
                    rec = json.loads(line)
                    self._latest[rec["job_id"]] = rec

    def save(self, label):
        rec = {**label, "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())  # a crash or closed laptop must never lose a label
        self._latest[rec["job_id"]] = rec

    def labeled_order(self):
        """Labeled job_ids in the order they were first saved."""
        return list(self._latest)

    def labeled_ids(self):
        return set(self._latest)

    def get(self, job_id):
        return self._latest.get(job_id)

    def next_item(self, sample):
        """Dev postings first (they are needed to tune the extractor), then test; sample order within each."""
        for split in ("dev", "test"):
            for item in sample:
                if item["split"] == split and item["job_id"] not in self._latest:
                    return item
        return None

    def progress(self, sample):
        dev = [i for i in sample if i["split"] == "dev"]
        return dict(done=sum(i["job_id"] in self._latest for i in sample), total=len(sample),
                    dev_done=sum(i["job_id"] in self._latest for i in dev), dev_total=len(dev))
