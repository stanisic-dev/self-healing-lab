"""Optional, off by default: ask a model for a three-sentence summary of a closed incident.

Bring your own key (`SHL_LLM_API_KEY`) and any OpenAI-compatible endpoint
(`SHL_LLM_BASE_URL`, `SHL_LLM_MODEL`). The model only ever sees the incident timeline, only
after the incident is closed, and its answer is printed as advisory text in the postmortem.
It never chooses or runs an action.
"""

from __future__ import annotations

import json
import os

import httpx

from .incident import Incident

PROMPT = (
    "You write incident summaries for an SRE team. In at most three plain sentences say what "
    "broke, what the automation did and whether it was verified. Do not speculate beyond the "
    "timeline. Timeline JSON follows."
)


def enabled() -> bool:
    return bool(os.environ.get("SHL_LLM_API_KEY"))


def summarise(inc: Incident, client: httpx.Client | None = None) -> str | None:
    key = os.environ.get("SHL_LLM_API_KEY")
    if not key:
        return None
    base = os.environ.get("SHL_LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("SHL_LLM_MODEL", "gpt-4o-mini")
    body = {
        "model": model,
        "max_tokens": 200,
        "messages": [
            {"role": "system", "content": PROMPT},
            {"role": "user", "content": json.dumps(inc.to_dict()["timeline"])[:8000]},
        ],
    }
    c = client or httpx.Client(timeout=20)
    try:
        r = c.post(
            f"{base}/chat/completions", json=body, headers={"authorization": f"Bearer {key}"}
        )
        r.raise_for_status()
        return str(r.json()["choices"][0]["message"]["content"]).strip()
    except (httpx.HTTPError, KeyError, IndexError, ValueError):
        return None
