#!/usr/bin/env python3
"""Job Scout local app: dashboard + editable settings + application tracking, all from the browser.

    python app.py                 # http://127.0.0.1:8765
    python app.py --snapshot      # (used by run_daily.bat) remember the offers seen before a search
    python app.py --post-run      # (used by run_daily.bat) enrich data.js after a search

API (localhost only, same-origin only):
    GET/PUT  /api/profile         profile.json (previous version kept as profile.backup.json)
    GET/POST /api/profiles        list / create / switch search profiles (each has its own profile + offers)
    GET      /api/cvs             CV files in cv/        POST /api/cv?name=x   upload a CV (pdf, txt, md)
    POST     /api/rescore         re-score the offers already in data.js (no scraping)
    POST     /api/run             start a new search       GET /api/status   progress
    GET/PUT  /api/applications    your application tracking (applications.json)
    POST     /api/ai              CV tips or message draft for one offer (Gemini free tier, optional)
    GET/POST/DELETE /api/schedule daily automatic search (Windows scheduled task)
"""

import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
HOST, PORT = "127.0.0.1", 8765
PROFILE, EXAMPLE = ROOT / "profile.json", ROOT / "profile.example.json"
DATA_JS, LOG = ROOT / "data.js", ROOT / "run.log"
APPS = ROOT / "applications.json"
LAST_URLS = ROOT / "last_urls.json"
PROFILES_DIR = ROOT / "profiles"
CV_DIR = ROOT / "cv"
TASK_NAME = "JobScoutDiario"
STATIC = {"/": "index.html", "/index.html": "index.html", "/clasico": "index_clasico.html", "/data.js": "data.js",
          "/manifest.webmanifest": "manifest.webmanifest", "/icon.svg": "icon.svg", "/sw.js": "sw.js"}
MIME = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
        ".webmanifest": "application/manifest+json", ".svg": "image/svg+xml"}
STATUSES = ("saved", "applied", "interview", "offer", "rejected", "hidden")

_lock = threading.Lock()
_proc = {"p": None, "started": 0.0, "code": None, "post": False, "post_error": ""}


# ----------------------------------------------------------------------------- profile
def read_profile() -> dict:
    if PROFILE.exists():
        return json.loads(PROFILE.read_text(encoding="utf-8-sig"))
    if EXAMPLE.exists():
        return json.loads(EXAMPLE.read_text(encoding="utf-8-sig"))
    import cvprofile

    return cvprofile.build_profile({}, "", "España", "")


def _str_list(v):
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _num(v, lo, hi):
    return v is None or (not isinstance(v, bool) and isinstance(v, (int, float)) and lo <= v <= hi)


def validate(p) -> str:
    if not isinstance(p, dict):
        return "El perfil debe ser un objeto."
    for k in ("candidate", "location", "work_model", "targeting", "features"):
        if not isinstance(p.get(k), dict):
            return f"Falta la sección '{k}'."
    t, c, loc = p["targeting"], p["candidate"], p["location"]
    roles = t.get("target_roles")
    if not isinstance(roles, dict) or not all(_str_list(roles.get(k, [])) for k in ("tier1", "tier2", "tier3")):
        return "Los puestos deben ser listas de texto."
    for k in ("core_skills", "bonus_skills", "reject_title_keywords", "primary_category_keywords"):
        if k in t and not _str_list(t[k]):
            return f"'{k}' debe ser una lista de texto."
    for k in ("languages", "skills"):
        if k in c and not _str_list(c[k]):
            return f"'{k}' debe ser una lista de texto."
    for k in ("extra_cities", "remote_regions", "city_aliases", "blocked_nearby_towns"):
        if k in loc and not _str_list(loc[k]):
            return f"'{k}' debe ser una lista de texto."
    ll = c.get("language_levels")
    if ll is not None and not (isinstance(ll, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in ll.items())):
        return "Los niveles de idioma no son válidos."
    if c.get("english_level") not in (None, "", "A2", "B1", "B2", "C1", "C2"):
        return "El nivel de inglés debe ser A2, B1, B2, C1 o C2."
    if not _num(c.get("years_experience"), 0, 60):
        return "Los años de experiencia deben ser un número entre 0 y 60."
    if not _num(t.get("min_match_score"), 0, 10):
        return "La nota mínima debe estar entre 0 y 10."
    cv = c.get("cv_path")
    if cv and (not isinstance(cv, str) or ".." in cv or cv.startswith(("/", "\\")) or ":" in cv):
        return "El CV debe estar dentro de la carpeta cv."
    return ""


def save_profile(p: dict) -> None:
    from utils import atomic_write_json

    if PROFILE.exists():
        (ROOT / "profile.backup.json").write_text(PROFILE.read_text(encoding="utf-8-sig"), encoding="utf-8")
    atomic_write_json(PROFILE, p, indent=2, ensure_ascii=False)
    _reload_config()


def _reload_config():
    import config

    return config.load_profile(force_reload=True)


# ----------------------------------------------------------------------------- data.js
def load_data() -> dict:
    try:
        text = DATA_JS.read_text(encoding="utf-8-sig")
        return json.JSONDecoder().raw_decode(text[text.index("{"):])[0]
    except (OSError, ValueError):
        raise ValueError("Aún no hay ofertas en este perfil: lanza una búsqueda.") from None


def write_data(data: dict) -> None:
    from utils import atomic_write_text

    atomic_write_text(DATA_JS, "window.JOB_SCOUT_DATA = " + json.dumps(data, indent=2, ensure_ascii=False) + ";\n")


def cv_text(profile: dict) -> str:
    import config

    try:
        return config.extract_cv_text((profile.get("candidate") or {}).get("cv_path") or "", max_chars=8000)
    except Exception:  # noqa: BLE001
        return ""


def snapshot() -> None:
    """Remembers which offers exist now, so the next search can tell which ones are new."""
    urls = []
    if DATA_JS.exists():
        try:
            d = load_data()
            urls = [j.get("url") for k in ("jobs", "local_jobs") for j in d.get(k) or [] if j.get("url")]
        except (ValueError, OSError):
            pass
    LAST_URLS.write_text(json.dumps({"urls": urls, "at": datetime.datetime.now().isoformat(timespec="seconds")}), encoding="utf-8")


def enrich(data: dict, profile: dict, prev_urls=None) -> dict:
    """Adds skills, CV similarity, 'new' flags, remote catches, languages, salary, closed links and followed companies."""
    import insights
    import trends

    cvt = cv_text(profile)
    mine = insights.user_terms(profile, cvt)
    simtext = "\n".join([cvt, (profile.get("candidate") or {}).get("cv_summary") or ""])
    follow = trends.load_follow()
    firsts = trends.first_seen_map()
    links = trends.link_status_map()
    new_high = new_total = new_followed = 0
    for key in ("jobs", "local_jobs"):
        jobs = data.get(key) or []
        sims = insights.similarities(simtext, jobs)
        for j, sim in zip(jobs, sims):
            j["skills"] = insights.analyze(j)
            j["similarity"] = sim
            j["remote"] = insights.remote_trap(j, profile)
            j["langs"] = insights.languages(j)
            j["sal"] = insights.salary_info(j)
            j["followed"] = trends.is_followed(j.get("company", ""), follow)
            j["first_seen"] = firsts.get(j.get("url"))
            j["link_status"] = (links.get(j.get("url")) or {}).get("status")
            if prev_urls is not None:
                j["is_new"] = bool(j.get("url")) and j["url"] not in prev_urls
                new_total += j["is_new"]
                new_high += j["is_new"] and (j.get("match_score") or 0) >= 8
                new_followed += j["is_new"] and j["followed"]
    cfg = data.setdefault("config", {})
    cfg["my_skills"] = sorted(mine)
    cfg["cv_terms"] = sorted(insights.find_terms(cvt))
    cfg["has_cv"] = bool(cvt)
    cfg["followed"] = follow
    cfg["english_level"] = (profile.get("candidate") or {}).get("english_level") or ""
    cfg["my_languages"] = _my_languages(profile)
    if prev_urls is not None:
        data["meta"] = {"new_count": new_total, "new_high": new_high, "new_followed": new_followed,
                        "at": datetime.datetime.now().isoformat(timespec="seconds")}
    return data


def _my_languages(profile: dict) -> list:
    """Languages the user speaks, named like insights.languages() names them (Alemán, Francés...) plus the raw names."""
    import cvprofile

    out = set()
    for x in (profile.get("candidate") or {}).get("languages") or []:
        x = str(x).strip()
        out.add(x.lower())
        for key, (es, rx) in cvprofile.LANGS.items():
            if re.fullmatch(rx, x, re.I):
                out.add(cvprofile.DETECTOR_NAME.get(key, es).lower())
    return sorted(out)


def rescore(prev_urls=None) -> dict:
    """Re-scores the offers in data.js with the saved profile (no network) and enriches them."""
    from taxonomy import classify_level, estimate_years, required_years
    from verify_jobs import score_job

    os.chdir(ROOT)
    import config

    data = load_data()
    profile = _reload_config()
    n = 0
    for key in ("jobs", "local_jobs"):
        for j in data.get(key) or []:
            j["level"] = classify_level(j.get("title", ""), j.get("description", ""))
            j["required_years"] = required_years(j.get("title", ""), j.get("description", ""))
            j["est_years"] = None if j["required_years"] is not None else estimate_years(j.get("title", ""), j.get("description", ""))
            score, summary = score_job(j, profile)
            j["match_score"], j["fit_summary"] = score, summary
            j["score_display"] = f"{score}{'*' if j.get('needs_check') else ''}"
            n += 1
        (data.get(key) or []).sort(key=lambda x: -(x.get("match_score") or 0))
    base = config.get_dashboard_config(profile)
    base.update({k: v for k, v in (data.get("config") or {}).items() if k in ("my_skills", "has_cv", "cv_terms", "followed", "english_level", "my_languages")})
    data["config"] = base
    write_data(enrich(data, profile, prev_urls))
    return {"rescored": n}


def post_run(check_links: bool = True) -> dict:
    """After a search: check which offers closed, re-score/enrich, and store the history snapshot."""
    import trends

    prev = None
    if LAST_URLS.exists():
        try:
            prev = set(json.loads(LAST_URLS.read_text(encoding="utf-8")).get("urls") or [])
        except ValueError:
            prev = None
    if check_links:
        try:
            d = load_data()
            trends.check_links((d.get("jobs") or []) + (d.get("local_jobs") or []), limit=60)
        except Exception as e:  # never break the post-run because of a link check
            print("[links] omitido:", type(e).__name__)
    res = rescore(prev_urls=prev if prev is not None else set())
    try:
        trends.record(load_data())
    except Exception as e:
        print("[history] no se pudo guardar:", type(e).__name__)
    return res


# ----------------------------------------------------------------------------- trends / follow / link check
_links = {"running": False, "done": 0, "total": 0, "result": None, "error": ""}


def follow_get() -> dict:
    import trends

    return {"companies": trends.load_follow()}


def follow_put(body: dict) -> dict:
    import trends

    names = body.get("companies")
    if not isinstance(names, list) or not all(isinstance(x, str) for x in names):
        raise ValueError("Lista de empresas no válida.")
    saved = trends.save_follow(names)
    try:
        rescore()  # refresh the 'followed' flags
    except ValueError:
        pass
    return {"companies": saved}


def start_check_links() -> dict:
    import trends

    if _links["running"]:
        return {"started": False, "reason": "Ya se están comprobando los enlaces."}
    d = load_data()
    jobs = (d.get("jobs") or []) + (d.get("local_jobs") or [])

    def work():
        try:
            def prog(i, n):
                _links.update(done=i, total=n)
            _links["result"] = trends.check_links(jobs, limit=150, max_age_days=0.5, progress=prog)
            rescore()
            _links["error"] = ""
        except Exception as e:
            _links["error"] = f"{type(e).__name__}: {e}"
        finally:
            _links["running"] = False

    _links.update(running=True, done=0, total=0, result=None, error="")
    threading.Thread(target=work, daemon=True).start()
    return {"started": True}


def trends_get() -> dict:
    import trends

    return trends.summary()


# ----------------------------------------------------------------------------- search run
def _python() -> str:
    for rel in (".venv/Scripts/python.exe", ".venv/bin/python"):
        if (ROOT / rel).exists():
            return str(ROOT / rel)
    return sys.executable


def _watch(p):
    code = p.wait()
    _proc["code"] = code
    if code == 0:
        _proc["post"] = True
        try:
            post_run()
        except Exception as e:  # noqa: BLE001
            _proc["post_error"] = f"{type(e).__name__}: {e}"
        _proc["post"] = False


def start_run() -> dict:
    if not PROFILE.exists():
        return {"started": False, "reason": "Primero guarda tu perfil en Ajustes."}
    with _lock:
        if (_proc["p"] and _proc["p"].poll() is None) or _proc["post"]:
            return {"started": False, "reason": "Ya hay una búsqueda en marcha."}
        snapshot()
        log = open(LOG, "w", encoding="utf-8")
        p = subprocess.Popen([_python(), "-u", "job_scout.py"], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                             env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        _proc.update(p=p, started=time.time(), code=None, post_error="")
        threading.Thread(target=_watch, args=(p,), daemon=True).start()
    return {"started": True}


def status() -> dict:
    p = _proc["p"]
    running = bool(p and p.poll() is None) or _proc["post"]
    tail = ""
    if LOG.exists():
        tail = "\n".join(LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-12:])
    if _proc["post"]:
        tail += "\nAnalizando ofertas…"
    return {"running": running, "exit_code": None if running else _proc["code"], "started": _proc["started"],
            "log": tail, "error": _proc["post_error"]}


# ----------------------------------------------------------------------------- applications
def read_apps() -> dict:
    try:
        d = json.loads(APPS.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def update_app(body: dict) -> dict:
    url = body.get("url")
    if not isinstance(url, str) or not url.startswith(("http://", "https://")) or len(url) > 2000:
        raise ValueError("Falta la URL de la oferta.")
    apps = read_apps()
    st = body.get("status", "keep")
    if st is None:
        apps.pop(url, None)
    else:
        now = datetime.datetime.now().isoformat(timespec="seconds")
        rec = apps.get(url) or {"created": now}
        if st != "keep":
            if st not in STATUSES:
                raise ValueError("Estado no válido.")
            if st != rec.get("status"):
                rec["status"], rec["status_at"] = st, now
        for k in ("title", "company", "location", "score", "level"):
            if k in body and isinstance(body[k], (str, int, float)):
                rec[k] = body[k] if not isinstance(body[k], str) else body[k][:300]
        if "notes" in body:
            rec["notes"] = str(body["notes"])[:4000]
        rec["updated"] = now
        apps[url] = rec
    from utils import atomic_write_json

    atomic_write_json(APPS, apps, indent=2, ensure_ascii=False)
    return {"saved": True}


# ----------------------------------------------------------------------------- profiles / CVs
def _safe_name(name) -> str:
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9ÁÉÍÓÚáéíóúñÑ _-]{1,30}", name.strip()):
        raise ValueError("Nombre no válido (letras, números, espacio, - y _; máximo 30).")
    return name.strip()


def active_profile() -> str:
    f = PROFILES_DIR / "active.txt"
    return f.read_text(encoding="utf-8").strip() if f.exists() else "principal"


def list_profiles() -> dict:
    names = {active_profile()}
    if PROFILES_DIR.exists():
        names |= {d.name for d in PROFILES_DIR.iterdir() if d.is_dir()}
    return {"active": active_profile(), "profiles": sorted(names)}


def _stash(name: str) -> None:
    d = PROFILES_DIR / name
    d.mkdir(parents=True, exist_ok=True)
    for f in (PROFILE, DATA_JS):
        if f.exists():
            shutil.copyfile(f, d / f.name)


def profile_action(body: dict) -> dict:
    act, name = body.get("action"), _safe_name(body.get("name"))
    PROFILES_DIR.mkdir(exist_ok=True)
    cur = active_profile()
    if act == "create":
        if (PROFILES_DIR / name).exists() or name == cur:
            raise ValueError("Ya existe un perfil con ese nombre.")
        _stash(cur)
        d = PROFILES_DIR / name
        d.mkdir()
        if PROFILE.exists():
            shutil.copyfile(PROFILE, d / "profile.json")
        else:
            (d / "profile.json").write_text(json.dumps(read_profile(), ensure_ascii=False, indent=2), encoding="utf-8")
    elif act == "switch":
        if name != cur:
            if not (PROFILES_DIR / name).exists():
                raise ValueError("Ese perfil no existe.")
            _stash(cur)
            src = PROFILES_DIR / name
            if (src / "profile.json").exists():
                shutil.copyfile(src / "profile.json", PROFILE)
            if (src / "data.js").exists():
                shutil.copyfile(src / "data.js", DATA_JS)
            else:
                DATA_JS.write_text("window.JOB_SCOUT_DATA = null;\n", encoding="utf-8")
            (PROFILES_DIR / "active.txt").write_text(name, encoding="utf-8")
            _reload_config()
    else:
        raise ValueError("Acción no válida.")
    if act == "create":
        (PROFILES_DIR / "active.txt").write_text(cur, encoding="utf-8")
    return list_profiles()


def list_cvs() -> list:
    return sorted(f"cv/{f.name}" for f in CV_DIR.glob("*") if f.suffix.lower() in (".pdf", ".txt", ".md")) if CV_DIR.exists() else []


def _countries() -> list:
    import cvprofile

    return [{"label": k, "name": v[0], "code": v[1], "regions": v[2]} for k, v in cvprofile.COUNTRIES.items()]


def analyze_cv(body: dict) -> dict:
    """Reads a CV already uploaded to cv/ and returns a draft profile (rules only, nothing leaves this computer)."""
    import config
    import cvprofile

    rel = str((body or {}).get("cv_path") or "")
    if not rel or ".." in rel or rel.startswith(("/", "\\")) or ":" in rel or rel not in list_cvs():
        raise ValueError("Primero sube tu CV.")
    text = config.extract_cv_text(rel, max_chars=20000)
    if len(text.strip()) < 80:
        raise ValueError("No he podido leer texto de ese CV (¿es un PDF escaneado?). Prueba con otro PDF o un .txt.")
    a = cvprofile.analyze(text)
    country = str((body or {}).get("country") or "España")
    city = str((body or {}).get("city") or "")
    prof = cvprofile.build_profile(a, rel, country, city)
    return {"analysis": a, "profile": prof}


def save_cv(name: str, raw: bytes) -> dict:
    name = os.path.basename(name or "")
    if not re.fullmatch(r"[\w .()-]{1,80}\.(pdf|txt|md)", name, re.I) or not raw or len(raw) > 8_000_000:
        raise ValueError("Archivo no válido (PDF, TXT o MD, máximo 8 MB).")
    if name.lower().endswith(".pdf") and not raw.startswith(b"%PDF"):
        raise ValueError("Ese archivo no parece un PDF.")
    CV_DIR.mkdir(exist_ok=True)
    (CV_DIR / name).write_bytes(raw)
    return {"saved": f"cv/{name}", "cvs": list_cvs()}


# ----------------------------------------------------------------------------- AI (optional)
def ai_offer(body: dict) -> dict:
    """CV tips or a message draft for one offer. 100% local (rules + templates): nothing leaves your computer."""
    import insights

    kind, url = body.get("kind"), body.get("url")
    job = next((j for k in ("jobs", "local_jobs") for j in load_data().get(k) or [] if j.get("url") == url), None)
    if not job or kind not in ("cv", "message"):
        raise ValueError("Oferta o tipo no válidos.")
    profile = _reload_config()
    cand = profile.get("candidate") or {}
    cv = cv_text(profile) or cand.get("cv_summary") or ""
    if not cv:
        raise ValueError("No hay texto de CV: sube un CV en Ajustes o escribe el resumen.")
    mine = insights.user_terms(profile, cv)
    sk = insights.analyze(job)
    req, nice = sk.get("req", []), sk.get("nice", [])
    have = [t for t in req + nice if t in mine]
    gaps = [t for t in req if t not in mine]
    title, company = job.get("title") or "", job.get("company") or ""
    en = (job.get("language") or "").upper().startswith("EN")
    name = (cand.get("name") or "").strip()
    if kind == "cv":
        keep = [f"Pon al principio tu experiencia con {t}." for t in have[:5]] or ["Ninguna tecnología de la oferta aparece claramente en tu CV."]
        summary = (f"Perfil junior con base en {', '.join(have[:4])}, interesado en el puesto de {title} en {company}."
                   if have else f"Perfil junior interesado en el puesto de {title} en {company}.")
        return {"kind": kind, "result": {
            "keep": keep, "keywords": have[:10],
            "gaps": [f"{t}: no aparece en tu CV (si lo has usado, añádelo; si no, no lo pongas)." for t in gaps[:8]],
            "summary": summary + " (Plantilla local: revísala y ajústala con datos reales.)"}}
    top = have[:2]
    if en:
        match = " and ".join(top) if top else "the technologies you mention"
        body_txt = (f"Hello,\n\nI'm writing about the {title} position at {company}. My background includes hands-on work with {match}, "
                    f"which matches what you are looking for.\n\nI'd be glad to share my CV and talk about how I could contribute. "
                    f"Would you be available for a short call this week?\n\nBest regards,\n{name}")
        subj = f"Application: {title}"
    else:
        match = " y ".join(top) if top else "las tecnologías que mencionáis"
        body_txt = (f"Hola:\n\nOs escribo por la oferta de {title} en {company}. Tengo experiencia práctica con {match}, "
                    f"que encaja con lo que buscáis.\n\nMe encantaría enviaros mi CV y comentar cómo podría aportar al equipo. "
                    f"¿Tendríais disponibilidad para una breve llamada esta semana?\n\nUn saludo,\n{name}")
        subj = f"Candidatura: {title}"
    return {"kind": kind, "result": {"subject": subj, "body": body_txt}}


# ----------------------------------------------------------------------------- daily schedule (Windows)
def _schtasks(*args):
    return subprocess.run(["schtasks", *args], capture_output=True, text=True, timeout=30)


def schedule_info() -> dict:
    if sys.platform != "win32":
        return {"supported": False}
    r = _schtasks("/Query", "/TN", TASK_NAME, "/FO", "LIST", "/V")
    if r.returncode != 0:
        return {"supported": True, "enabled": False}
    m = re.search(r"(\d{1,2}:\d{2}(?::\d{2})?)", r.stdout.split("Next Run Time")[-1] if "Next Run Time" in r.stdout else r.stdout)
    return {"supported": True, "enabled": True, "next": m.group(1) if m else ""}


def schedule_set(time_str: str) -> dict:
    if sys.platform != "win32":
        raise ValueError("La búsqueda diaria automática solo está disponible en Windows.")
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", time_str or ""):
        raise ValueError("Hora no válida (usa HH:MM).")
    bat = ROOT / "run_daily.bat"
    bat.write_bytes(("\r\n".join([
        "@echo off", "cd /d %~dp0", "set PYTHONIOENCODING=utf-8",
        r".venv\Scripts\python app.py --snapshot",
        r".venv\Scripts\python -u job_scout.py > run.log 2>&1",
        r".venv\Scripts\python app.py --post-run >> run.log 2>&1", ""])).encode("utf-8"))
    r = _schtasks("/Create", "/SC", "DAILY", "/ST", time_str, "/TN", TASK_NAME, "/TR", f'"{bat}"', "/F")
    if r.returncode != 0:
        raise ValueError("No se pudo crear la tarea: " + (r.stderr or r.stdout).strip()[:300])
    # Laptop-friendly: run on battery, and run later if the PC was off/asleep at that time (best effort).
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"$t=Get-ScheduledTask -TaskName '{TASK_NAME}'; $t.Settings.StartWhenAvailable=$true; "
                        "$t.Settings.DisallowStartIfOnBatteries=$false; $t.Settings.StopIfGoingOnBatteries=$false; "
                        "$t.Settings.ExecutionTimeLimit='PT2H'; Set-ScheduledTask -InputObject $t | Out-Null"],
                       capture_output=True, text=True, timeout=40)
    except Exception:
        pass
    return schedule_info()


def notify(title: str, text: str) -> None:
    """Windows balloon notification (no extra modules). Silent no-op elsewhere or on error."""
    if sys.platform != "win32":
        return
    t, m = title.replace("'", " "), text.replace("'", " ")
    ps = ("Add-Type -AssemblyName System.Windows.Forms; Add-Type -AssemblyName System.Drawing; "
          "$n=New-Object System.Windows.Forms.NotifyIcon; $n.Icon=[System.Drawing.SystemIcons]::Information; $n.Visible=$true; "
          f"$n.ShowBalloonTip(8000,'{t}','{m}',[System.Windows.Forms.ToolTipIcon]::Info); Start-Sleep -Seconds 9; $n.Dispose()")
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps])
    except Exception:
        pass


def schedule_remove() -> dict:
    if sys.platform == "win32":
        _schtasks("/Delete", "/TN", TASK_NAME, "/F")
    return schedule_info()


# ----------------------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "JobScout"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        raw = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(raw)

    def _trusted(self) -> bool:
        host = (self.headers.get("Host") or "").lower()
        if host not in (f"{HOST}:{PORT}", f"localhost:{PORT}"):
            return False
        return self.headers.get("Origin") in (None, f"http://{HOST}:{PORT}", f"http://localhost:{PORT}")

    def _raw(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        if n > 9_000_000:
            raise ValueError("Petición demasiado grande")
        return self.rfile.read(n)

    def _json(self):
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            raise ValueError("Content-Type debe ser application/json")
        return json.loads(self._raw() or b"{}")

    def _run(self, fn):
        try:
            self._send(200, fn())
        except ValueError as e:
            self._send(400, {"error": str(e)})
        except Exception as e:  # noqa: BLE001
            self._send(500, {"error": f"{type(e).__name__}: {e}"})

    def do_GET(self):
        if not self._trusted():
            return self._send(403, {"error": "forbidden"})
        path = urlparse(self.path).path
        routes = {
            "/api/profile": lambda: {"profile": read_profile(), "exists": PROFILE.exists(), "countries": _countries()},
            "/api/profiles": list_profiles,
            "/api/status": status,
            "/api/applications": read_apps,
            "/api/cvs": lambda: {"cvs": list_cvs()},
            "/api/schedule": schedule_info,
            "/api/trends": trends_get,
            "/api/follow": follow_get,
            "/api/links_status": lambda: dict(_links),
        }
        if path in routes:
            return self._run(routes[path])
        name = STATIC.get(path)
        if not name or not (ROOT / name).exists():
            return self._send(404, {"error": "not found"})
        self._send(200, (ROOT / name).read_bytes(), MIME[Path(name).suffix])

    def do_PUT(self):
        if not self._trusted():
            return self._send(403, {"error": "forbidden"})
        if self.path == "/api/profile":
            def f():
                p = self._json()
                err = validate(p)
                if err:
                    raise ValueError(err)
                save_profile(p)
                return {"saved": True}
            return self._run(f)
        if self.path == "/api/applications":
            return self._run(lambda: update_app(self._json()))
        if self.path == "/api/follow":
            return self._run(lambda: follow_put(self._json()))
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._trusted():
            return self._send(403, {"error": "forbidden"})
        u = urlparse(self.path)
        if u.path == "/api/rescore":
            return self._run(rescore)
        if u.path == "/api/run":
            return self._run(start_run)
        if u.path == "/api/check_links":
            return self._run(start_check_links)
        if u.path == "/api/profiles":
            return self._run(lambda: profile_action(self._json()))
        if u.path == "/api/ai":
            return self._run(lambda: ai_offer(self._json()))
        if u.path == "/api/schedule":
            return self._run(lambda: schedule_set(self._json().get("time")))
        if u.path == "/api/analyze_cv":
            return self._run(lambda: analyze_cv(self._json()))
        if u.path == "/api/cv":
            if self.headers.get("X-Upload") != "1":
                return self._send(403, {"error": "forbidden"})
            return self._run(lambda: save_cv(parse_qs(u.query).get("name", [""])[0], self._raw()))
        self._send(404, {"error": "not found"})

    def do_DELETE(self):
        if not self._trusted():
            return self._send(403, {"error": "forbidden"})
        if self.path == "/api/schedule":
            return self._run(schedule_remove)
        self._send(404, {"error": "not found"})


def main():
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    if "--snapshot" in sys.argv:
        return snapshot()
    if "--post-run" in sys.argv:
        res = post_run()
        print(res)
        try:
            meta = (load_data().get("meta") or {})
            if meta.get("new_followed"):
                notify("Job Scout", f"{meta['new_followed']} ofertas nuevas de empresas que sigues. Abre iniciar.bat para verlas.")
            elif meta.get("new_high"):
                notify("Job Scout", f"{meta['new_high']} ofertas nuevas con nota 8 o más. Abre iniciar.bat para verlas.")
        except Exception:
            pass
        return
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    url = f"http://{HOST}:{PORT}/"
    print(f"Job Scout en {url}  (Ctrl+C para cerrar)")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
