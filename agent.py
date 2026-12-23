#!/usr/bin/env python3
"""Autonomous opportunity scout. Each run performs one bounded research cycle."""
import json
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).parent
STATE_DIR = ROOT / "state"
REPORT_DIR = ROOT / "reports"
STATE_FILE = STATE_DIR / "state.json"
LEDGER_FILE = STATE_DIR / "ledger.json"
STATE_DIR.mkdir(exist_ok=True)
REPORT_DIR.mkdir(exist_ok=True)

QUERIES = [
    'site:upwork.com/freelance-jobs/ Excel data cleanup small business fixed price',
    'site:upwork.com/freelance-jobs/ accounts receivable spreadsheet reconciliation',
    'site:upwork.com/freelance-jobs/ HVAC contractor job costing spreadsheet',
    'site:upwork.com/freelance-jobs/ QuickBooks cleanup bookkeeping reconciliation',
    'site:upwork.com/freelance-jobs/ PDF to Excel data extraction business',
]

class ResultParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items = []
        self._capture = False
        self._text = []
        self._href = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a" and ("result__a" in attrs.get("class", "") or "result-link" in attrs.get("class", "")):
            self._capture = True
            self._text = []
            self._href = attrs.get("href")

    def handle_data(self, data):
        if self._capture:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._capture:
            title = re.sub(r"\s+", " ", "".join(self._text)).strip()
            if title and self._href:
                self.items.append({"title": title, "url": self._href})
            self._capture = False

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default

def save_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def fetch_with_retry(request, attempts=3, timeout=15):
    errors = []
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read(), None
        except Exception as exc:
            errors.append(str(exc))
            if attempt + 1 < attempts:
                time.sleep(1 + attempt * 2)
    return None, " | ".join(errors)

def search_web(query):
    # Prefer Bing RSS; retry transient failures, then fall back to DuckDuckGo.
    rss_url = "https://www.bing.com/search?" + urllib.parse.urlencode({"q": query, "format": "rss"})
    headers = {"User-Agent": "Mozilla/5.0 (compatible; OpportunityScout/1.0)"}
    errors = []
    import xml.etree.ElementTree as ET
    raw, err = fetch_with_retry(urllib.request.Request(rss_url, headers=headers))
    if raw:
        try:
            root = ET.fromstring(raw)
            items = [{
                "title": (item.findtext("title") or "").strip(),
                "url": (item.findtext("link") or "").strip(),
                "snippet": (item.findtext("description") or "").strip(),
            } for item in root.findall(".//item")[:8]]
            if items:
                return items
            errors.append("Bing RSS returned no items")
        except Exception as exc:
            errors.append("Bing RSS parse: " + str(exc))
    else:
        errors.append("Bing RSS: " + str(err))

    url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query})
    raw, err = fetch_with_retry(urllib.request.Request(url, headers=headers))
    if raw:
        parser = ResultParser()
        parser.feed(raw.decode("utf-8", errors="replace"))
        if parser.items:
            return parser.items[:8]
        errors.append("DuckDuckGo returned no items")
    else:
        errors.append("DuckDuckGo: " + str(err))
    return [{"error": "; ".join(errors), "query": query}]

def _json_from_text(content):
    """Parse model JSON, tolerating accidental Markdown fences."""
    text = (content or "").strip()
    fence = chr(96) * 3
    if text.startswith(fence):
        text = re.sub(r"^" + re.escape(fence) + r"(?:json)?\s*|\s*" + re.escape(fence) + r"$", "", text, flags=re.I).strip()
    try:
        return json.loads(text)
    except Exception:
        match = re.search(r"\{.*\}", text, flags=re.S)
        if match:
            return json.loads(match.group(0))
        raise ValueError("Model did not return valid JSON")


SYSTEM_PROMPT = (
    "You are an autonomous but cautious micro-business operator. "
    "Use only evidence in the supplied search results. Never invent customer contact, "
    "orders, revenue, payments, or completed actions. Do not send messages or spend money. "
    "Find one concrete, legally safe opportunity that can be delivered digitally. "
    "Prefer a reachable buyer with a clearly evidenced need. Return strict JSON with keys: "
    "opportunity, evidence, buyer_profile, service_offer, suggested_price_usd, "
    "next_action, action_completed, risks, confidence_0_to_1. "
    "If evidence is weak, say so and choose a better search angle."
)


def _call_gemini(prompt):
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None, "GEMINI_API_KEY is not configured"
    model = (os.getenv("GEMINI_MODEL", "").strip() or "gemini-2.5-flash")
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        + urllib.parse.quote(model, safe="")
        + ":generateContent?key="
        + urllib.parse.quote(api_key, safe="")
    )
    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.3,
            "responseMimeType": "application/json",
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=55) as response:
            result = json.loads(response.read().decode("utf-8"))
        content = result["candidates"][0]["content"]["parts"][0]["text"]
        return _json_from_text(content), None
    except Exception as exc:
        return None, "Gemini call failed: " + str(exc)


def _call_groq(prompt):
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        return None, "GROQ_API_KEY is not configured"
    model = (os.getenv("GROQ_MODEL", "").strip() or "llama-3.3-70b-versatile")
    payload = {
        "model": model,
        "temperature": 0.3,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "response_format": {"type": "json_object"},
    }
    req = urllib.request.Request(
        "https://api.groq.com/openai/v1/chat/completions",
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": "Bearer " + api_key,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=55) as response:
            result = json.loads(response.read().decode("utf-8"))
        content = result["choices"][0]["message"]["content"]
        return _json_from_text(content), None
    except Exception as exc:
        return None, "Groq call failed: " + str(exc)


def call_model(prompt):
    """Try free providers in priority order; never silently fall back to paid services."""
    errors = []
    providers = [
        ("gemini", _call_gemini),
        ("groq", _call_groq),
    ]
    for provider, call in providers:
        decision, error = call(prompt)
        if decision is not None:
            return decision, None, provider
        errors.append(error or provider + " returned no decision")
    return None, " | ".join(errors), None

def main():
    started = now()
    run_meta = {
        "event": os.getenv("GITHUB_EVENT_NAME", "unknown"),
        "run_id": os.getenv("GITHUB_RUN_ID", ""),
        "run_attempt": os.getenv("GITHUB_RUN_ATTEMPT", ""),
        "commit_sha": os.getenv("GITHUB_SHA", ""),
    }
    state = load_json(STATE_FILE, {
        "cycle": 0,
        "created_at": started,
        "last_query_index": -1,
        "history": [],
        "rules": [
            "Never count estimates, leads, or proposals as revenue.",
            "Revenue counts only after confirmed payment receipt.",
            "No paid API credits, ads, subscriptions, or purchases without explicit approval.",
            "No bulk spam, impersonation, deception, or unauthorized account actions.",
            "Never claim a customer was contacted unless an actual authorized send is recorded.",
            "Stop and report if credentials or permissions are missing; do not fabricate progress."
        ]
    })
    ledger = load_json(LEDGER_FILE, {
        "authorized_capital_cny": 100,
        "cash_received_cny": 0,
        "actual_spend_cny": 0,
        "verified_revenue_cny": 0,
        "net_profit_cny": 0,
        "notes": "100 CNY is an experiment cap, not money held by the agent. No funds have been deposited."
    })

    cycle = int(state.get("cycle", 0)) + 1
    qi = cycle % len(QUERIES)
    query = QUERIES[qi]
    results = search_web(query)
    prompt = json.dumps({
        "cycle": cycle,
        "utc_time": started,
        "search_query": query,
        "search_results": results,
        "previous_history": state.get("history", [])[-8:],
        "rules": state.get("rules", []),
        "ledger": ledger,
        "instruction": (
            "Analyze the evidence and choose the next best research or preparation action. "
            "This run has no email, social posting, payment, or marketplace-account permissions. "
            "Do not claim execution outside this script. Avoid repeating previous cycles."
        )
    }, ensure_ascii=False)

    decision, error, model_provider = call_model(prompt)
    record = {
        "cycle": cycle,
        "started_at": started,
        "finished_at": now(),
        "run": run_meta,
        "query": query,
        "search_results": results,
        "decision": decision,
        "model_provider": model_provider,
        "model_error": error,
        "status": "analysis_completed" if decision else "research_only_model_unavailable",
    }

    state["cycle"] = cycle
    state["last_query_index"] = qi
    state.setdefault("history", []).append({
        "cycle": cycle,
        "at": started,
        "query": query,
        "status": record["status"],
        "summary": (decision or {}).get("opportunity", error or "No decision"),
    })
    state["history"] = state["history"][-100:]
    state["last_run_at"] = record["finished_at"]
    state["heartbeat"] = {
        "cycle": cycle,
        "started_at": started,
        "finished_at": record["finished_at"],
        "event": run_meta["event"],
        "run_id": run_meta["run_id"],
        "status": record["status"],
    }
    save_json(STATE_FILE, state)
    save_json(LEDGER_FILE, ledger)

    report_path = REPORT_DIR / f"cycle-{cycle:06d}.json"
    save_json(report_path, record)
    print(json.dumps({
        "cycle": cycle,
        "run": run_meta,
        "started_at": started,
        "finished_at": record["finished_at"],
        "status": record["status"],
        "query": query,
        "model_provider": model_provider,
        "model_error": error,
        "results_found": len([x for x in results if "title" in x]),
        "decision": decision,
        "ledger": ledger,
    }, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
