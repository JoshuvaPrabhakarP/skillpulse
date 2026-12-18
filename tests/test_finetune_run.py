import json

import httpx
import pytest

from extraction.finetune_run import FineTuneClient, FineTuneError, job_body


def client(handler):
    return FineTuneClient("secret-key", transport=httpx.MockTransport(handler))


def test_the_job_body_asks_for_lora_with_loss_only_on_the_answer():
    body = job_body("file-a", "file-b", "Qwen/Qwen3.5-9B", suffix="skillpulse")
    assert body["training_file"] == "file-a" and body["validation_file"] == "file-b" and body["model"] == "Qwen/Qwen3.5-9B"
    assert body["training_type"]["type"] == "Lora" and body["training_type"]["lora_r"] == 16
    assert body["training_method"] == {"method": "sft", "train_on_inputs": False}
    assert body["learning_rate"] >= 1e-5 and body["n_epochs"] == 3
    assert "lora" not in body and "lora_r" not in body            # the API takes these inside training_type only


def test_a_suffix_longer_than_the_api_allows_is_rejected_early():
    with pytest.raises(ValueError):
        job_body("a", "b", "m", suffix="x" * 65)


def test_upload_sends_the_file_as_fine_tune_data_and_returns_its_id(tmp_path):
    f = tmp_path / "train.jsonl"
    f.write_text('{"messages": []}\n')
    seen = {}

    def handler(req):
        seen["auth"], seen["path"], seen["body"] = req.headers["authorization"], req.url.path, req.content
        return httpx.Response(200, json={"id": "file-123"})

    assert client(handler).upload(f) == "file-123"
    assert seen["auth"] == "Bearer secret-key" and seen["path"].endswith("/files/upload")
    assert b"fine-tune" in seen["body"] and b"jsonl" in seen["body"] and b'{"messages": []}' in seen["body"]


def test_create_posts_the_body_and_returns_the_job():
    def handler(req):
        assert req.url.path.endswith("/fine-tunes") and json.loads(req.content)["model"] == "m"
        return httpx.Response(200, json={"id": "ft-1", "status": "pending"})

    assert client(handler).create({"model": "m"}) == {"id": "ft-1", "status": "pending"}


def test_an_api_error_never_leaks_the_key_and_says_what_went_wrong():
    def handler(req):
        return httpx.Response(400, json={"error": {"message": "model not supported for fine-tuning"}})

    with pytest.raises(FineTuneError) as e:
        client(handler).create({"model": "m"})
    assert "not supported" in str(e.value) and "secret-key" not in str(e.value)


def test_status_returns_the_job_record():
    def handler(req):
        assert req.url.path.endswith("/fine-tunes/ft-9")
        return httpx.Response(200, json={"id": "ft-9", "status": "running"})

    assert client(handler).status("ft-9")["status"] == "running"
