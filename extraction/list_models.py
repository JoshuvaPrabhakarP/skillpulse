"""List Together AI chat models with their prices and save the prices for the spending cap.

python -m extraction.list_models [search words]      needs TOGETHER_API_KEY in .env
"""
import json
import sys
from pathlib import Path

import httpx

from eval.run_eval import PRICES_PATH, _env, load_prices


def main(words):
    key = _env().get("TOGETHER_API_KEY")
    if not key:
        print("TOGETHER_API_KEY is not set (put it in .env)", file=sys.stderr)
        return 1
    resp = httpx.get("https://api.together.ai/v1/models", headers={"Authorization": f"Bearer {key}"}, timeout=60)
    if resp.status_code != 200:
        print(f"Together API returned {resp.status_code}", file=sys.stderr)
        return 1
    listing = resp.json()
    listing = listing if isinstance(listing, list) else listing.get("data", [])
    PRICES_PATH.parent.mkdir(parents=True, exist_ok=True)
    PRICES_PATH.write_text(json.dumps(listing))
    for model_id, (p_in, p_out) in sorted(load_prices(listing).items()):
        if all(w.lower() in model_id.lower() for w in words):
            print(f"{model_id:60s} in ${p_in:<6} out ${p_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
