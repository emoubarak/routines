"""Ordered model chains, one per kind of work, set on the Settings page and read by your own engines and scripts.

config.toml declares them; nothing is shown without it:
    [chains.video]
    label = "Video"
    detail = "Nightly video tasks."
    [chain_models."provider/model"]
    label = "Model"
    group = "Provider"
    levels = ["low", "high"]     # reasoning levels, optional
    join = "#"                   # entry with a level: provider/model#high
    default = ""                 # level of a newly added entry
The choice is saved in settings.json: {"chains": {"video": "provider/model#high, other/model"}}.
"""
from __future__ import annotations

from . import config, engines


def categories() -> dict:
    return config.TABLES.get("chains", {})


def models() -> dict:
    return config.TABLES.get("chain_models", {})


def entries(key: str) -> list[str]:
    raw = engines.load_settings().get("chains", {}).get(key, "")
    return [x.strip() for x in str(raw).split(",") if x.strip()]


def page() -> dict:
    return {"categories": [{"key": k, "label": v.get("label", k), "detail": v.get("detail", ""), "entries": entries(k)}
                           for k, v in categories().items()],
            "models": [{"id": k, "label": v.get("label", k), "group": v.get("group", ""), "levels": v.get("levels", []),
                        "join": v.get("join", "#"), "default": v.get("default", "")} for k, v in models().items()]}


def _known(entry: str) -> bool:
    return any(entry == base or any(entry == f"{base}{m.get('join', '#')}{level}" for level in m.get("levels", []))
               for base, m in models().items())


def save(changes: dict) -> None:
    """{category: [entry, ...]}. An entry must come from the catalog, or already be in that chain (written by hand):
    these strings end up on command lines."""
    if not isinstance(changes, dict):
        raise ValueError("chains must be an object")
    stored = dict(engines.load_settings().get("chains", {}))
    for key, wanted in changes.items():
        if key not in categories() or not isinstance(wanted, list):
            raise ValueError(f"unknown chain: {key}")
        kept = set(entries(key))
        for entry in wanted:
            if not isinstance(entry, str) or "," in entry or not (entry in kept or _known(entry)):
                raise ValueError(f"unknown model: {entry}")
        stored[key] = ", ".join(wanted)
    engines.write_settings({"chains": stored})
