import json

from agent.run import DEFAULT_MODEL, load_agent_prices


def test_the_default_agent_model_is_priced_even_with_no_price_file(tmp_path):
    prices = load_agent_prices(tmp_path / "missing.json")
    assert DEFAULT_MODEL in prices and all(p > 0 for p in prices[DEFAULT_MODEL])      # a deployed container has no data/ folder


def test_a_price_file_adds_models_without_removing_the_defaults(tmp_path):
    f = tmp_path / "prices.json"
    f.write_text(json.dumps([dict(id="other/chat", type="chat", pricing=dict(input=1.0, output=2.0))]))
    prices = load_agent_prices(f)
    assert prices["other/chat"] == (1.0, 2.0) and DEFAULT_MODEL in prices
