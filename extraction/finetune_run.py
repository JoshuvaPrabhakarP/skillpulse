"""Thin client for Together's fine-tuning API (plain httpx, like the chat client): upload, create, status.

python -m extraction.finetune_run upload data/finetune/train.jsonl data/finetune/valid.jsonl
python -m extraction.finetune_run create --train FILE_ID --valid FILE_ID --model Qwen/Qwen3.5-9B
python -m extraction.finetune_run status JOB_ID
"""
import argparse
import json
import sys
from pathlib import Path

import httpx

from eval.run_eval import _env

BASE_URL = "https://api.together.ai/v1"


class FineTuneError(Exception):
    pass


def job_body(training_file, validation_file, model, suffix="skillpulse", epochs=3, learning_rate=1e-4,
             batch_size=16, lora_r=16, lora_alpha=32):
    """LoRA settings go inside `training_type`; loss is computed on the assistant's answer only."""
    if len(suffix) > 64:
        raise ValueError("suffix is limited to 64 characters")
    return dict(training_file=training_file, validation_file=validation_file, model=model, suffix=suffix,
                n_epochs=epochs, n_evals=5, n_checkpoints=1, learning_rate=learning_rate, batch_size=batch_size,
                training_type=dict(type="Lora", lora_r=lora_r, lora_alpha=lora_alpha, lora_dropout=0.05,
                                   lora_trainable_modules="all-linear"),
                training_method=dict(method="sft", train_on_inputs=False))


class FineTuneClient:
    def __init__(self, api_key, base_url=BASE_URL, transport=None, timeout=300):
        self._key = api_key
        self._http = httpx.Client(base_url=base_url, transport=transport, timeout=timeout,
                                  headers={"Authorization": f"Bearer {api_key}"})

    def _check(self, resp):
        if resp.status_code >= 300:
            try:
                detail = resp.json().get("error", resp.text)
                detail = detail.get("message", detail) if isinstance(detail, dict) else detail
            except ValueError:
                detail = resp.text
            raise FineTuneError(f"HTTP {resp.status_code}: {str(detail)[:400]}".replace(self._key, "***"))
        return resp.json()

    def upload(self, path):
        path = Path(path)
        with open(path, "rb") as f:
            resp = self._http.post("/files/upload", data={"purpose": "fine-tune", "file_name": path.name, "file_type": "jsonl"},
                                   files={"file": (path.name, f, "application/jsonl")})
        return self._check(resp)["id"]

    def create(self, body):
        return self._check(self._http.post("/fine-tunes", json=body))

    def status(self, job_id):
        return self._check(self._http.get(f"/fine-tunes/{job_id}"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    up = sub.add_parser("upload")
    up.add_argument("files", nargs="+")
    cr = sub.add_parser("create")
    cr.add_argument("--train", required=True)
    cr.add_argument("--valid", required=True)
    cr.add_argument("--model", required=True)
    cr.add_argument("--epochs", type=int, default=3)
    cr.add_argument("--learning-rate", type=float, default=1e-4)
    cr.add_argument("--batch-size", type=int, default=16)
    st = sub.add_parser("status")
    st.add_argument("job_id")
    args = ap.parse_args(argv)

    key = _env().get("TOGETHER_API_KEY")
    if not key:
        print("TOGETHER_API_KEY is not set (put it in .env)", file=sys.stderr)
        return 1
    api = FineTuneClient(key)
    try:
        if args.cmd == "upload":
            for f in args.files:
                print(f"{f} -> {api.upload(f)}")
        elif args.cmd == "create":
            body = job_body(args.train, args.valid, args.model, epochs=args.epochs, learning_rate=args.learning_rate,
                            batch_size=args.batch_size)
            job = api.create(body)
            print(json.dumps({k: job.get(k) for k in ("id", "status", "model_output_name")}))
        else:
            job = api.status(args.job_id)
            print(json.dumps({k: job.get(k) for k in ("id", "status", "model_output_name", "total_price", "token_count")}))
    except FineTuneError as e:
        print(f"Together refused: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
