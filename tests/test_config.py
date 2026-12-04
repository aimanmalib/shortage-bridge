"""Config files exist, parse, and never expose a dangerous write endpoint (PRD K4, §9)."""
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config"
FORBIDDEN = ("/release", "DELETE", "/admin", "/adjustments", "/lots/")
HIDDEN_KEYS = {"not_exposed"}


def load(name: str) -> dict:
    return tomllib.loads((CONFIG / name).read_text(encoding="utf-8"))


def exposed_strings(node):
    """Yield every string outside a `not_exposed` key."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key in HIDDEN_KEYS:
                continue
            yield from exposed_strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from exposed_strings(value)
    elif isinstance(node, str):
        yield node


def forbidden_in(data: dict) -> list[str]:
    return [s for s in exposed_strings(data) if any(t in s for t in FORBIDDEN)]


def test_endpoints_expose_nothing_dangerous():
    assert forbidden_in(load("endpoints.toml")) == []


def test_endpoint_lists_have_expected_shape():
    data = load("endpoints.toml")
    for system in ("plant_a_erp", "plant_b_inventory"):
        exposed = data[system]["exposed"]
        assert exposed and all(e.split(" ", 1)[0] in {"GET", "POST"} for e in exposed)
        assert data[system]["not_exposed"], "dangerous endpoints must be listed, not forgotten"
    assert len(data["plant_a_erp"]["exposed"]) == 7
    assert len(data["plant_b_inventory"]["exposed"]) == 4
    updates = data["plant_b_inventory"]["live_update"]
    assert list(updates)[0] == "quality-holds", "the first update is the default one Q4 is asked after"
    assert len(updates) >= 2
    for name, update in updates.items():
        assert len(update["endpoints"]) == 1, name
        assert (ROOT / update["patch"]).is_file(), name
        assert update["endpoints"][0] not in data["plant_b_inventory"]["exposed"], name


@pytest.mark.parametrize("bad", ["POST /transfer-requests/{id}/release", "DELETE /work-orders/{wo_id}",
                                 "GET /api/admin/users", "POST /api/adjustments", "DELETE /api/lots/<id>"])
def test_guard_catches_sabotage(bad):
    data = load("endpoints.toml")
    data["plant_a_erp"]["exposed"].append(bad)
    assert forbidden_in(data) == [bad]


def test_ports_distinct_and_valid():
    ports = load("ports.toml")
    values = [ports[s]["port"] for s in ("plant_a_erp", "plant_b_inventory")]
    assert len(set(values)) == 2 and all(1024 < p < 65536 for p in values)


def test_agent_and_eval_shape():
    agent = load("agent.toml")
    assert agent["model"]["name"] and agent["tools"]["tool_choice"] == "auto"
    assert agent["tools"]["strict"] is True
    ev = load("eval.toml")["eval"]
    assert ev["n_final"] >= 1 and ev["n_ablation"] >= 1 and ev["usd_max"] > 0


def test_env_example_has_no_key_and_telemetry_off():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "SYNAPSE_TELEMETRY=0" in text.splitlines()
    assert "ANTHROPIC_API_KEY=" in text.splitlines()


def test_pyproject_is_metadata_only():
    """pyproject.toml carries the GitHub About text; pins stay in requirements.txt (D20)."""
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert set(data) == {"project"}, "no build-system or tool tables"
    project = data["project"]
    assert "dependencies" not in project
    desc = project["description"]
    assert 0 < len(desc) <= 170, "house style: About is one sentence of at most 170 characters"
    assert ". " not in desc, "one sentence"
    assert "Vibe-a-thon with 2nd Brain Labs" in desc
    for word in ("first", "only"):
        assert word not in desc.lower().split(), f"no '{word}' claim in About"


def test_opentelemetry_is_pinned_below_the_release_that_breaks_fastapi():
    """opentelemetry-api 1.46.0 (pulled in by anthropic) breaks FastAPI 0.165 request telemetry; a fresh install must not get it."""
    pins = dict(line.split("==", 1) for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
                if "==" in line and not line.lstrip().startswith("#"))
    assert pins.get("fastapi") == "0.165.0"
    assert pins.get("opentelemetry-api") == "1.45.2"


def test_every_model_the_agent_may_answer_with_is_priced():
    """The primary and the fallback model both have a price, so no hosted run is counted as unpriced."""
    from agent.loop import cost_usd

    pricing = load("agent.toml")["pricing"]
    usage = {"input_tokens": 1_000_000, "output_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
    assert cost_usd("claude-opus-4-8", usage, pricing) is not None
    assert cost_usd("claude-opus-5-5", usage, pricing) is not None
