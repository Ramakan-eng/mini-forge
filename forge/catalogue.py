"""Agent catalogue: only agents pre-approved in config/agents.yaml may run."""
from pathlib import Path

import yaml

REQUIRED_KEYS = ("allowed_tools", "max_steps", "max_tokens_per_run", "max_cost_usd_per_run")


class UnknownAgent(Exception):
    pass


def load_agent(name, path="config/agents.yaml"):
    agents = yaml.safe_load(Path(path).read_text(encoding="utf-8")).get("agents", {})
    if name not in agents:
        raise UnknownAgent(f"Agent '{name}' is not in the catalogue. Allowed: {sorted(agents)}")
    cfg = agents[name]
    missing = [k for k in REQUIRED_KEYS if k not in cfg]
    if missing:
        raise UnknownAgent(f"Agent '{name}' is missing required settings: {missing}")
    return {"name": name, **cfg}