"""Long-term memory: a small JSON file of facts that Jarvis reads at the start of every session.

Saving a fact needs your approval. A malicious email that convinced the model to "remember" an
instruction would otherwise poison every future session (a persistent prompt injection).
"""
import datetime as dt
import json
import os

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _path() -> str:
    return os.getenv("JARVIS_MEMORY_FILE", os.path.join(HERE, "memory.json"))


def _load() -> list[dict]:
    if not os.path.exists(_path()):
        return []
    with open(_path()) as f:
        return json.load(f)


def _store(facts: list[dict]) -> None:
    with open(_path(), "w") as f:
        json.dump(facts, f, indent=1)


def list_facts() -> list[dict]:
    return _load()


def save_fact(fact: str) -> dict:
    facts = _load()
    new_id = max((f["id"] for f in facts), default=0) + 1
    facts.append({"id": new_id, "fact": fact.strip(), "saved": dt.date.today().isoformat()})
    _store(facts)
    return {"id": new_id, "status": "saved"}


def forget_fact(fact_id: int) -> dict:
    facts = _load()
    kept = [f for f in facts if f["id"] != fact_id]
    if len(kept) == len(facts):
        raise ValueError(f"No fact with id {fact_id}")
    _store(kept)
    return {"status": f"forgot fact {fact_id}"}
