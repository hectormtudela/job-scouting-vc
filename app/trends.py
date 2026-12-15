"""History, trends, closed-offer check and followed companies for Job Scout. Pure local files, no AI.

Files (all gitignored, next to the app): history.json, seen.json, links.json, follow.json
"""

import datetime
import ipaddress
import json
import os
import random
import re
import socket
import statistics
import time
import unicodedata
import urllib.parse
from collections import Counter
from pathlib import Path
from typing import Dict, Iterable, List, Optional

ROOT = Path(__file__).resolve().parent
HISTORY, SEEN, LINKS, FOLLOW = (ROOT / n for n in ("history.json", "seen.json", "links.json", "follow.json"))
_ISO = "%Y-%m-%dT%H:%M:%S"


def _load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _save(path: Path, obj) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _now() -> str:
    return datetime.datetime.now().strftime(_ISO)


def _days(a: str, b: str) -> float:
    try:
        return (datetime.datetime.strptime(b, _ISO) - datetime.datetime.strptime(a, _ISO)).total_seconds() / 86400
    except ValueError:
        return 0.0


# ------------------------------------------------------------------------------------------ followed companies
def _norm(name: str) -> str:
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(s\.?l\.?u?\.?|s\.?a\.?u?\.?|inc\.?|ltd\.?|llc|gmbh|group|grupo|consulting|corp\.?|company|an ibm|spain|espa[nñ]a)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def load_follow() -> List[str]:
    data = _load(FOLLOW, {})
    return [str(x) for x in (data.get("companies") or []) if str(x).strip()]


def save_follow(names: Iterable[str]) -> List[str]:
    clean, seen = [], set()
    for n in names:
        n = re.sub(r"\s+", " ", str(n)).strip()[:60]
        if n and _norm(n) and _norm(n) not in seen:
            seen.add(_norm(n))
            clean.append(n)
    if len(clean) > 200:
        raise ValueError("Máximo 200 empresas.")
    _save(FOLLOW, {"companies": clean})
    return clean


def is_followed(company: str, follow: Optional[List[str]] = None) -> bool:
    c = _norm(company)
    if len(c) < 3:
        return False
    for f in (load_follow() if follow is None else follow):
        n = _norm(f)
        if len(n) >= 3 and (n == c or (len(n) >= 4 and (n in c.split() or c in n.split())) or n in c and len(n) >= 5):
            return True
    return False


# ------------------------------------------------------------------------------------------ history & seen
def record(data: dict) -> dict:
    """Stores one snapshot of this search (counts, tech frequency) and updates first/last seen per offer."""
    jobs = (data.get("jobs") or []) + (data.get("local_jobs") or [])
    now = _now()
    seen = _load(SEEN, {})
    meta = seen.setdefault("_meta", {"since": now})
    offers = seen.setdefault("offers", {})
    new = 0
    for j in jobs:
        u = j.get("url")
        if not u:
            continue
        o = offers.get(u)
        if not o:
            o = offers[u] = {"first": now, "company": j.get("company", ""), "title": j.get("title", ""), "source": j.get("source", "")}
            new += 1
        o["last"] = now
    cutoff = (datetime.datetime.now() - datetime.timedelta(days=200)).strftime(_ISO)
    for u in [u for u, o in offers.items() if o.get("last", now) < cutoff]:
        del offers[u]
    _save(SEEN, seen)
    terms = Counter()
    for j in jobs:
        sk = j.get("skills") or {}
        for t in set((sk.get("req") or []) + (sk.get("nice") or [])):
            terms[t] += 1
    hist = _load(HISTORY, [])
    scores = [j.get("match_score") or 0 for j in jobs]
    snap = {
        "at": now, "total": len(jobs), "new": new if meta["since"] != now else 0,
        "high": sum(1 for s in scores if s >= 8), "avg": round(sum(scores) / len(scores), 2) if scores else 0,
        "remote": sum(1 for j in jobs if re.search(r"remot", (j.get("location") or "") + (j.get("title") or ""), re.I)),
        "junior": sum(1 for j in jobs if j.get("level") == "Junior"),
        "terms": dict(terms.most_common(40)),
    }
    hist.append(snap)
    _save(HISTORY, hist[-500:])
    return snap


def first_seen_map() -> Dict[str, str]:
    seen = _load(SEEN, {})
    since = (seen.get("_meta") or {}).get("since", "")
    return {u: o["first"] for u, o in (seen.get("offers") or {}).items() if o.get("first") and o["first"] != since}


def summary(followed: Optional[List[str]] = None) -> dict:
    hist = _load(HISTORY, [])
    seen = _load(SEEN, {})
    offers = seen.get("offers") or {}
    since = (seen.get("_meta") or {}).get("since", "")
    last_at = hist[-1]["at"] if hist else ""
    alive = [_days(o["first"], o["last"]) for o in offers.values() if o.get("last", "") < last_at and o["first"] != since]
    comp = Counter(o.get("company", "") for o in offers.values() if o.get("company"))
    follow = load_follow() if followed is None else followed
    top = [{"company": c, "offers": n, "followed": is_followed(c, follow)} for c, n in comp.most_common(15)]
    rising = falling = []
    if len(hist) >= 2:
        base = next((h for h in hist if _days(h["at"], hist[-1]["at"]) >= 6), hist[0])
        if base is not hist[-1]:
            cur, old = hist[-1], base
            delta = []
            for t in set(cur["terms"]) | set(old["terms"]):
                a = old["terms"].get(t, 0) / max(1, old["total"]) * 100
                b = cur["terms"].get(t, 0) / max(1, cur["total"]) * 100
                delta.append((round(b - a, 1), t, round(b)))
            delta.sort(reverse=True)
            rising = [{"term": t, "delta": d, "share": s} for d, t, s in delta[:6] if d > 0.5]
            falling = [{"term": t, "delta": d, "share": s} for d, t, s in sorted(delta)[:6] if d < -0.5]
    return {
        "history": [{k: h[k] for k in ("at", "total", "new", "high", "avg", "remote", "junior")} for h in hist[-120:]],
        "runs": len(hist), "since": since, "median_days_alive": round(statistics.median(alive), 1) if len(alive) >= 3 else None,
        "closed_samples": len(alive), "top_companies": top, "rising": rising, "falling": falling,
    }


# ------------------------------------------------------------------------------------------ closed offers
_CLOSED_TXT = re.compile(
    r"no longer accepting|job (?:is )?no longer|this job (?:has )?(?:expired|closed)|position has been filled|job not found|"
    r"posting (?:has )?(?:expired|closed)|no longer available|has expired|oferta (?:ya )?no (?:est[aá] )?disponible|oferta (?:cerrada|caducada|finalizada)|"
    r"ha caducado|ya no est[aá] disponible|vacante cubierta|no (?:se )?encuentra disponible|this position is closed|the job you are looking for", re.I)
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) JobScout/1.0 (personal link check)"


def _safe_url(url: str) -> bool:
    try:
        u = urllib.parse.urlparse(url)
        if u.scheme not in ("http", "https") or not u.hostname:
            return False
        for info in socket.getaddrinfo(u.hostname, None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                return False
        return True
    except (OSError, ValueError):
        return False


def link_status_map() -> Dict[str, dict]:
    return _load(LINKS, {})


def check_links(jobs: List[dict], limit: int = 80, max_age_days: float = 2.0, progress=None) -> dict:
    """Looks up each offer URL (not LinkedIn, to avoid its rate limits) and records open / closed. Polite: 0.5-1.2 s between requests."""
    import requests

    links = _load(LINKS, {})
    now = _now()
    todo = []
    for j in jobs:
        u = j.get("url") or ""
        if not u or "linkedin.com" in u.lower():
            continue
        st = links.get(u)
        if st and _days(st.get("at", "2000-01-01T00:00:00"), now) < max_age_days:
            continue
        todo.append(u)
    todo = todo[:limit]
    closed = opened = unknown = 0
    sess = requests.Session()
    sess.headers["User-Agent"] = _UA
    for i, u in enumerate(todo):
        if progress:
            progress(i, len(todo))
        status = "unknown"
        if _safe_url(u):
            try:
                r = sess.get(u, timeout=(8, 12), allow_redirects=True)
                final = r.url or u
                if r.status_code in (404, 410):
                    status = "closed"
                elif r.status_code == 200:
                    text = r.text[:250000]
                    if "error=true" in final or _CLOSED_TXT.search(text):
                        status = "closed"
                    else:
                        status = "open"
            except requests.RequestException:
                status = "unknown"
        links[u] = {"status": status, "at": _now()}
        closed += status == "closed"
        opened += status == "open"
        unknown += status == "unknown"
        time.sleep(random.uniform(0.5, 1.2))
    _save(LINKS, links)
    return {"checked": len(todo), "closed": closed, "open": opened, "unknown": unknown, "skipped_linkedin": sum(1 for j in jobs if "linkedin.com" in (j.get("url") or "").lower())}
