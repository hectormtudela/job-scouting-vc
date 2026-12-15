"""Offer analysis for the dashboard: skills found / missing, required vs nice-to-have, text similarity to your CV.

Pure Python, no network. Used by verify_jobs.score_job (split_requirements) and by app.py (enrich).
"""

import math
import re
from collections import Counter
from typing import Dict, Iterable, List, Optional, Set, Tuple

# canonical name -> regex (matched case-insensitively with token boundaries)
_TERMS = {
    "Python": r"python", "SQL": r"sql(?!\s?server)", "SQL Server": r"sql\s?server|t-?sql", "PostgreSQL": r"postgres(?:ql)?",
    "MySQL": r"mysql", "Oracle": r"oracle", "MongoDB": r"mongo(?:db)?", "Redis": r"redis", "NoSQL": r"nosql",
    "Java": r"java(?!\s?script)", "JavaScript": r"java\s?script|\bjs\b", "TypeScript": r"type\s?script", "C#": r"c#",
    ".NET": r"\.net|asp\.net|dotnet", "C++": r"c\+\+", "Scala": r"scala", "Go": r"golang", "Rust": r"rust", "PHP": r"php",
    "Kotlin": r"kotlin", "R": r"r\s(?:language|studio)|rstudio",
    "React": r"react(?:\.?js)?", "Angular": r"angular", "Vue": r"vue(?:\.?js)?", "Node.js": r"node(?:\.?js)?",
    "Django": r"django", "Flask": r"flask", "FastAPI": r"fastapi", "Spring": r"spring(?:\s?boot)?",
    "Spark": r"(?:apache\s)?spark", "PySpark": r"pyspark", "Databricks": r"databricks", "Hadoop": r"hadoop", "Kafka": r"kafka",
    "Airflow": r"airflow", "dbt": r"dbt", "Snowflake": r"snowflake", "BigQuery": r"big\s?query", "Redshift": r"redshift",
    "Synapse": r"synapse", "Fabric": r"(?:microsoft\s)?fabric", "Data Factory": r"data\s?factory|\badf\b", "Delta Lake": r"delta\s?lake",
    "ETL": r"etl|elt", "Data Warehouse": r"data\s?warehouse|\bdwh\b", "Data Lake": r"data\s?lake", "Pandas": r"pandas",
    "NumPy": r"numpy", "Scikit-learn": r"scikit-?learn|sklearn", "TensorFlow": r"tensorflow", "PyTorch": r"pytorch",
    "Machine Learning": r"machine\s?learning|aprendizaje\s?autom[aá]tico|\bml\b", "Deep Learning": r"deep\s?learning",
    "NLP": r"\bnlp\b", "LLM": r"\bllms?\b", "RAG": r"\brag\b", "IA generativa": r"gen(?:erative)?\s?ai|ia\s?generativa|genai",
    "MLOps": r"mlops", "Power BI": r"power\s?bi", "Tableau": r"tableau", "Looker": r"looker", "Qlik": r"qlik", "Excel": r"excel",
    "SSIS": r"ssis", "SSRS": r"ssrs", "SSAS": r"ssas", "Azure": r"azure", "AWS": r"aws|amazon\s?web", "GCP": r"gcp|google\s?cloud",
    "Docker": r"docker", "Kubernetes": r"kubernetes|k8s", "Terraform": r"terraform", "Jenkins": r"jenkins", "Git": r"git(?:hub|lab)?",
    "CI/CD": r"ci\s?/\s?cd|ci-cd", "Azure DevOps": r"azure\s?devops|\bado\b", "Linux": r"linux", "Bash": r"bash|shell\s?script",
    "REST": r"rest(?:ful)?(?:\sapis?)?|apis?\srest", "GraphQL": r"graphql", "Microservicios": r"microservic\w+|microservices",
    "Scrum": r"scrum|agile|[aá]giles?", "Jira": r"jira", "Power Automate": r"power\s?automate", "Power Apps": r"power\s?apps",
    "SAP": r"\bsap\b", "Salesforce": r"salesforce", "Entity Framework": r"entity\s?framework|\bef\s?core\b",
    "Testing": r"unit\s?test\w*|testing|pruebas\s?unitarias|pytest|junit", "Cobol": r"cobol", "Matlab": r"matlab",
    "Elasticsearch": r"elastic(?:search)?", "Cassandra": r"cassandra", "Neo4j": r"neo4j", "Streamlit": r"streamlit",
    "Selenium": r"selenium", "Ansible": r"ansible", "Grafana": r"grafana", "Splunk": r"splunk",
}
_RX = {k: re.compile(r"(?<![A-Za-z0-9+#])(?:%s)(?![A-Za-z0-9+#])" % v, re.I) for k, v in _TERMS.items()}

_NICE_HEAD = re.compile(r"valorab|deseab|se valorar|apreciad|\bplus\b|nice[\s-]to[\s-]have|preferred|opcional|adicional|ideal", re.I)
_REQ_HEAD = re.compile(
    r"requisit|requirement|qu[eé] buscamos|what you|you bring|imprescindib|necesari|se requiere|perfil|qualification|"
    r"must|who you are|about you|funciones|responsab|responsibilit|ofrecemos|we offer|beneficio|benefit|condiciones|modalidad",
    re.I,
)
_NICE_INLINE = re.compile(r"\(valorable\)|es un plus|se valorar[aá]|valorable:|nice[\s-]to[\s-]have|is a plus|a plus\b|deseable", re.I)


def split_requirements(description: str) -> Tuple[str, str]:
    """Splits an offer into (required text, nice-to-have text). Together they cover the whole description."""
    req, nice, mode = [], [], "req"
    for line in (description or "").splitlines():
        s = line.strip()
        if not s:
            continue
        is_head = len(s) <= 70 and not s.endswith(".") and not s.startswith(("-", "•", "*"))
        if is_head and _NICE_HEAD.search(s):
            mode = "nice"
            nice.append(s)
            continue
        if is_head and _REQ_HEAD.search(s):
            mode = "req"
            req.append(s)
            continue
        (nice if (mode == "nice" or _NICE_INLINE.search(s)) else req).append(s)
    return "\n".join(req), "\n".join(nice)


def find_terms(text: str) -> Set[str]:
    return {name for name, rx in _RX.items() if rx.search(text or "")}


def user_terms(profile: Dict, cv_text: str = "") -> Set[str]:
    """Technologies the candidate has: from skills lists, extra skills, summary and CV text."""
    cand, targ = profile.get("candidate") or {}, profile.get("targeting") or {}
    parts: List[str] = list(targ.get("core_skills") or []) + list(targ.get("bonus_skills") or []) + list(cand.get("skills") or [])
    parts += [cand.get("cv_summary") or "", cv_text or ""]
    return find_terms("\n".join(parts))


def analyze(job: Dict) -> Dict:
    """Technologies the offer asks for (required) and values (nice-to-have)."""
    req_txt, nice_txt = split_requirements(job.get("description") or "")
    req = find_terms(f"{job.get('title', '')}\n{req_txt}")
    nice = find_terms(nice_txt) - req
    return {"req": sorted(req), "nice": sorted(nice)}


# --- text similarity (TF-IDF cosine). Lexical, not semantic: shared vocabulary between CV and offer. ---
_STOP = set(
    "de la el en y a los las del que con por para un una se su al lo como más mas o es este esta son sus ser "
    "the and of to in for with a an on as is are or you your we our will be at by from that this it their have has "
    "experiencia años trabajo equipo empresa buscamos oferta puesto profesional años years experience work team company".split()
)
_TOK = re.compile(r"[a-záéíóúñü#+.]{3,}|\.net|c#|c\+\+", re.I)


def _tokens(text: str) -> List[str]:
    return [t.strip(".").lower() for t in _TOK.findall(text or "") if t.strip(".").lower() not in _STOP]


def similarities(cv_text: str, jobs: List[Dict]) -> List[Optional[int]]:
    """0-100 affinity of each job to the CV, relative to the other offers in the list (None if no CV text)."""
    if not (cv_text or "").strip() or not jobs:
        return [None] * len(jobs)
    docs = [Counter(_tokens(f"{j.get('title', '')} {j.get('description', '')}")) for j in jobs]
    n = len(docs)
    df = Counter(t for d in docs for t in d)
    idf = {t: math.log((1 + n) / (1 + c)) + 1 for t, c in df.items()}
    cv = Counter(t for t in _tokens(cv_text) if t in idf)
    cv_vec = {t: c * idf[t] for t, c in cv.items()}
    cv_norm = math.sqrt(sum(v * v for v in cv_vec.values())) or 1.0
    raw = []
    for d in docs:
        vec = {t: c * idf[t] for t, c in d.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        raw.append(sum(v * vec.get(t, 0.0) for t, v in cv_vec.items()) / (cv_norm * norm))
    lo, hi = min(raw), max(raw)
    return [round(100 * (r - lo) / (hi - lo)) if hi > lo else 50 for r in raw]


# =====================================================================================================
# "Remote with a catch" detector, languages asked, salary normalisation. Pure rules, no network, no AI.
# =====================================================================================================
def _clip(s: str, n: int = 140) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


# regions that are NOT the candidate's (case-insensitive part, case-sensitive part)
_BAD_REGIONS = {
    "EE. UU.": (r"united states|estados unidos|ee\.?\s?uu\.?|\bamericas?\b", r"\bU\.?S\.?A?\b"),
    "Reino Unido": (r"united kingdom|great britain|reino unido|\bengland\b|\bscotland\b", r"\bU\.?K\.?\b"),
    "Canadá": (r"\bcanad(?:a|ian)\b|canad[aá]", r"(?!x)x"),
    "LATAM": (r"latin america|latam|latinoam[eé]rica|\bbrazil\b|\bbrasil\b|\bmexico\b|\bm[eé]xico\b|\bargentina\b|\bcolombia\b|\bchile\b|\bperu\b", r"(?!x)x"),
    "India": (r"\bindia\b", r"(?!x)x"),
    "Australia / NZ": (r"australia|new zealand|nueva zelanda|\banz\b", r"(?!x)x"),
    "Asia": (r"singapore|philippines|filipinas|\bapac\b|\bjapan\b|\bchina\b|hong kong", r"(?!x)x"),
    "África / Oriente Medio": (r"\bafrica\b|\bnigeria\b|\bkenya\b|\bsouth africa\b|\bmena\b|\bdubai\b|\buae\b", r"(?!x)x"),
}
_BAD_RX = {k: (re.compile(a, re.I), re.compile(b)) for k, (a, b) in _BAD_REGIONS.items()}
_OK_RX = re.compile(
    r"worldwide|anywhere|global(?:ly)?|any country|todo el mundo|cualquier (?:pa[ií]s|lugar)|european union|\bEU\b|europe|europa|europea|\bEMEA\b|"
    r"schengen|\bEEA\b|spain|espa[nñ]a|espa[nñ]ol|madrid|barcelona|iberia|\bCET\b|\bUTC\+[01]\b", re.I)

_TRIG_EN = re.compile(
    r"(?:(?:must|should|need to|required to|have to|able to)\s+)?(?:reside|live|be\s+(?:located|based|resident|physically\s+(?:located|based))|"
    r"be\s+a\s+resident|work(?:ing)?\s+from|based)\s+(?:in|within|from)\s+([^.;\n]{0,90})", re.I)
_TRIG_AUTH = re.compile(
    r"(?:authori[sz]ed|eligible|legally\s+(?:entitled|able|allowed)|right)\s+to\s+work\s+(?:in|within)\s+(?:the\s+)?([^.;\n]{0,70})", re.I)
_TRIG_CIT = re.compile(r"((?:U\.?S\.?A?|UK|Canadian|American|British)\s+(?:citizens?|residents?|work\s+authori[sz]ation))", re.I)
_TRIG_ES = re.compile(
    r"(?:residir|residencia|residentes?|vivir|estar\s+ubicad[oa]s?|ubicad[oa]s?|domiciliad[oa]s?)\s+(?:fiscal\s+)?(?:en|dentro de)\s+([^.;\n]{0,80})|"
    r"permiso\s+de\s+trabajo\s+(?:en|para)\s+([^.;\n]{0,60})|solo\s+(?:para\s+)?residentes\s+(?:en\s+)?([^.;\n]{0,60})", re.I)
_TRIG_LOC = re.compile(r"remote[\s\-–—:(,/]+(?:\w+\s+)?\(?(?:only\s+)?([A-Za-z.\s]{2,30})\)?", re.I)
_TZ = re.compile(
    r"(?:overlap|working\s+hours|core\s+hours|business\s+hours|time\s*zones?|horario)[^.;\n]{0,90}?"
    r"(?:\b(?:EST|EDT|PST|PDT|CST|CDT|MST|ET|PT|CT)\b|Eastern|Pacific|Central\s+time|Mountain\s+time|US\s+(?:time|hours)|UTC\s?-\s?\d|EE\.?\s?UU)", re.I)
_OFFICE = re.compile(
    r"(\d\s*(?:-\s*\d\s*)?(?:days?|d[ií]as?)\s*(?:a\s+week\s+|per\s+week\s+|a\s+la\s+semana\s+|/\s*week\s+|al\s+mes\s+)?(?:in|en)(?:\s|-)?(?:the\s+)?(?:office|oficina)|"
    r"(?:on-?site|presencial(?:es)?|in-?office|en\s+oficina)\s+(?:\d|dos|tres|cuatro|two|three|four)\s*(?:days?|d[ií]as?)|"
    r"(?:\d|dos|tres|cuatro|two|three|four)\s*(?:days?|d[ií]as?)\s+(?:on-?site|presenciales?)|"
    r"mandatory\s+(?:office|on-?site)|requires?\s+(?:to\s+)?(?:be\s+)?(?:in|at)\s+the\s+office)", re.I)


def _regions_in(text: str) -> Tuple[Set[str], bool]:
    bad = {k for k, (ci, cs) in _BAD_RX.items() if ci.search(text) or cs.search(text)}
    return bad, bool(_OK_RX.search(text))


def remote_trap(job: Dict, profile: Optional[Dict] = None) -> Dict:
    """Flags offers that look remote but have a catch for you: country/residency limits, US time-zone overlap, office days."""
    desc = job.get("description") or ""
    loc = job.get("location") or ""
    title = job.get("title") or ""
    is_remote = bool(re.search(r"remot|teletrabajo|anywhere|work from home|distributed", f"{loc} {title}", re.I)) or "Remote work model" in (job.get("fit_summary") or "")
    out = {"level": "ok", "labels": [], "evidence": []}
    if not is_remote and not re.search(r"remote|remot|teletrabajo", desc[:1500], re.I):
        return out
    user_rx = None
    if profile:
        names = [str(x) for x in ((profile.get("location") or {}).get("remote_regions") or [])] + [str((profile.get("location") or {}).get("country") or "")]
        names = [re.escape(n) for n in names if n.strip()]
        if names:
            user_rx = re.compile("|".join(names), re.I)
    blocked: Dict[str, str] = {}

    def consider(clause: str, whole: str):
        bad, ok = _regions_in(clause)
        if user_rx and user_rx.search(clause):
            ok = True
        if bad and not ok:
            for b in bad:
                blocked.setdefault(b, _clip(whole))

    for rx in (_TRIG_EN, _TRIG_AUTH):
        for m in rx.finditer(desc):
            consider(m.group(1), m.group(0))
    for m in _TRIG_ES.finditer(desc):
        cl = next((g for g in m.groups() if g), "")
        consider(cl, m.group(0))
    for m in _TRIG_CIT.finditer(desc):
        bad, _ = _regions_in(m.group(1))
        for b in bad:
            blocked.setdefault(b, _clip(m.group(0)))
    # location / title such as "Remote - US", "Remote (Canada)", "United States (remote)"
    loc_bad, loc_ok = _regions_in(loc)
    if user_rx and user_rx.search(loc):
        loc_ok = True
    if loc_bad and not loc_ok:
        for b in loc_bad:
            blocked.setdefault(b, _clip(f"Ubicación: {loc}"))
    for m in _TRIG_LOC.finditer(f"{title} | {loc}"):
        bad, ok = _regions_in(m.group(1))
        if bad and not ok:
            for b in bad:
                blocked.setdefault(b, _clip(m.group(0)))
    if blocked and loc_ok and not loc_bad:
        # the posting lists a location that works for you (e.g. Spain) next to a residency clause: ambiguous, so only warn
        out["level"] = "check"
        out["labels"].append("Menciona residir en " + ", ".join(sorted(blocked)) + " (la ubicación incluye tu zona: revísalo)")
        out["evidence"] += list(blocked.values())[:3]
    elif blocked:
        out["level"] = "blocked"
        out["labels"].append("Remoto solo para residentes / autorizados en " + ", ".join(sorted(blocked)))
        out["evidence"] += list(blocked.values())[:3]
    tz = _TZ.search(desc)
    if tz:
        if out["level"] == "ok":
            out["level"] = "check"
        out["labels"].append("Pide solapar horario con zona horaria de EE. UU. (en España suele ser por la tarde)")
        out["evidence"].append(_clip(tz.group(0)))
    off = _OFFICE.search(desc) if is_remote else None
    if off:
        if out["level"] == "ok":
            out["level"] = "check"
        out["labels"].append("Menciona oficina / modelo híbrido")
        out["evidence"].append(_clip(desc[max(0, off.start() - 60): off.end() + 60]))
    return out


# ---------------------------------------------------------------------------------------- languages
_LV = {"A1": 1, "A2": 1, "B1": 2, "B2": 3, "C1": 4, "C2": 5}
_LABEL = {1: "A2", 2: "B1", 3: "B2", 4: "C1", 5: "C2"}
_ADJ = {  # adjective -> rank (approximate CEFR)
    "basic": 1, "básico": 1, "basico": 1, "elemental": 1,
    "intermediate": 2, "intermedio": 2, "medio": 2, "working": 2, "conversational": 2, "conversacional": 2,
    "good": 3, "professional": 3, "business": 3, "strong": 3, "upper-intermediate": 3, "upper intermediate": 3, "medio-alto": 3, "bueno": 3,
    "fluent": 4, "advanced": 4, "proficient": 4, "excellent": 4, "excelente": 4, "alto": 4, "avanzado": 4, "fluido": 4, "full": 4,
    "native": 5, "bilingual": 5, "bilingüe": 5, "bilingue": 5, "nativo": 5,
}
_ADJ_RX = "|".join(sorted((re.escape(a) for a in _ADJ), key=len, reverse=True))
_EN_NAME = r"(?:english|ingl[eé]s)"
_EN_PATTERNS = [
    re.compile(rf"{_EN_NAME}[^.\n]{{0,45}}?\b([ABC][12])\b", re.I),
    re.compile(rf"\b([ABC][12])\b[^.\n]{{0,30}}?{_EN_NAME}", re.I),
    re.compile(rf"\b({_ADJ_RX})\b(?:[\s-]+level)?(?:\s+(?:of|in|command of|knowledge of|spoken and written))?\s+{_EN_NAME}", re.I),
    re.compile(rf"{_EN_NAME}\s*(?:\(|:|-|–)?\s*(?:nivel\s+)?\b({_ADJ_RX})\b", re.I),
    re.compile(rf"nivel\s+\b({_ADJ_RX})\b\s+de\s+{_EN_NAME}", re.I),
]
_EN_REQ = re.compile(rf"{_EN_NAME}[^.\n]{{0,25}}?(?:required|mandatory|a must|essential|imprescindible|obligatorio|necesario|requerido)|"
                     rf"(?:required|mandatory|essential|imprescindible|necesario)[^.\n]{{0,20}}?{_EN_NAME}", re.I)
_EN_ANY = re.compile(_EN_NAME, re.I)
_OTHER_LANGS = {
    "Alemán": r"german|alem[aá]n|deutsch", "Francés": r"french|franc[eé]s", "Portugués": r"portuguese|portugu[eé]s",
    "Italiano": r"italian[oa]?\b", "Neerlandés": r"dutch|neerland[eé]s|holand[eé]s", "Catalán": r"catal[aá]n",
    "Polaco": r"polish|polaco", "Sueco": r"swedish|sueco", "Chino": r"chinese|mandarin|chino",
}
_LANG_CTX = r"(?:fluent|native|proficien\w*|speak\w*|knowledge|level|language|idioma|nivel|hablar|dominio|requerid\w*|imprescindible|mandatory|required|C1|C2|B2|B1)"


def languages(job: Dict) -> Dict:
    """English level and other languages the offer asks for, split into required / nice-to-have."""
    desc = job.get("description") or ""
    title = job.get("title") or ""
    req_txt, nice_txt = split_requirements(desc)
    req_txt = f"{title}\n{req_txt}"

    def best(text: str) -> Tuple[Optional[int], str]:
        rank, how = None, ""
        for rx in _EN_PATTERNS:
            for m in rx.finditer(text):
                g = m.group(1).lower() if m.group(1) else ""
                r = _LV.get(g.upper()) if g.upper() in _LV else _ADJ.get(g)
                if r and (rank is None or r > rank):
                    rank, how = r, m.group(0)
        return rank, how

    r_req, how_req = best(req_txt)
    r_nice, how_nice = best(nice_txt)
    en = None
    if r_req is not None:
        en = {"rank": r_req, "label": _LABEL[r_req], "need": "requerido", "evidence": _clip(how_req)}
    elif r_nice is not None:
        en = {"rank": r_nice, "label": _LABEL[r_nice], "need": "valorado", "evidence": _clip(how_nice)}
    elif _EN_REQ.search(req_txt):
        en = {"rank": None, "label": "", "need": "requerido", "evidence": _clip(_EN_REQ.search(req_txt).group(0))}
    elif _EN_ANY.search(desc):
        en = {"rank": None, "label": "", "need": "mencionado", "evidence": ""}
    elif (job.get("language") or "").upper().startswith("EN"):
        en = {"rank": None, "label": "", "need": "oferta en inglés", "evidence": ""}
    other = []
    for name, pat in _OTHER_LANGS.items():
        rx = re.compile(rf"(?:\b(?:{pat})\b[^.\n]{{0,40}}{_LANG_CTX}|{_LANG_CTX}[^.\n]{{0,40}}\b(?:{pat})\b)", re.I)
        if rx.search(f"{title}\n{req_txt}"):
            other.append({"name": name, "need": "requerido"})
        elif rx.search(nice_txt):
            other.append({"name": name, "need": "valorado"})
    return {"en": en, "other": other}


# ---------------------------------------------------------------------------------------- salary
_RATES = {"EUR": 1.0, "USD": 0.92, "GBP": 1.17, "CHF": 1.05}
_CUR_SYM = {"€": "EUR", "$": "USD", "£": "GBP"}
_NUM = r"\d{1,3}(?:[.,\s]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?"
_AMT = rf"(?:[€$£]\s?|(?:EUR|USD|GBP)\s?)?(?:{_NUM})\s?[kK]?(?:\s?(?:[€$£]|EUR|USD|GBP|euros?))?"
_RANGE = re.compile(rf"({_AMT})(?:\s*(?:-|–|—|to|a|y|and|hasta)\s*({_AMT}))?", re.I)
_CTX = re.compile(r"(salary|salario|sueldo|compensation|retribuci[oó]n|remuneraci[oó]n|\bpay\b|base\s+pay|brutos?|gross|per\s+year|anuales?|/\s?year|al\s+a[nñ]o)", re.I)


def _to_float(s: str) -> Optional[float]:
    s = re.sub(r"[€$£\s]|EUR|USD|GBP|euros?", "", s, flags=re.I)
    k = s.lower().endswith("k")
    s = s.rstrip("kK")
    if not s:
        return None
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", s):
        s = re.sub(r"[.,]", "", s)
    else:
        s = s.replace(",", ".")
    try:
        v = float(s)
    except ValueError:
        return None
    return v * 1000 if k else v


def _fmt(n: float) -> str:
    return f"{int(round(n)):,}".replace(",", ".")


def _parse_salary(text: str, language: str = "") -> Optional[Dict]:
    t = text or ""
    if not t.strip() or t.strip().lower() in ("not listed", "n/a", "-"):
        return None
    cur = None
    for sym, c in _CUR_SYM.items():
        if sym in t:
            cur = c
            break
    if cur is None:
        m = re.search(r"\b(EUR|USD|GBP|CHF)\b|euros?", t, re.I)
        if m:
            cur = (m.group(1) or "EUR").upper()
    lower = t.lower()
    period = "year"
    if re.search(r"hour|hora|/\s?h\b|hourly", lower):
        period = "hour"
    elif re.search(r"month|mes\b|mensual|monthly|/\s?mo\b", lower):
        period = "month"
    elif re.search(r"\bday\b|d[ií]a|daily|diario", lower):
        period = "day"
    m = _RANGE.search(t)
    if not m:
        return None
    a, b = _to_float(m.group(1)), _to_float(m.group(2)) if m.group(2) else None
    if a is None:
        return None
    if b is not None and b < a and b < 1000 and a > 1000:
        b = None
    lo, hi = (a, b if b is not None else a)
    if lo > hi:
        lo, hi = hi, lo
    unit_mult = {"year": 1, "month": 12, "day": 220, "hour": 1800}[period]
    approx = cur not in (None, "EUR") or period in ("hour", "day")
    if cur is None:
        cur = "EUR"
        approx = True
    eur_lo, eur_hi = lo * unit_mult * _RATES.get(cur, 1.0), hi * unit_mult * _RATES.get(cur, 1.0)
    if not (9000 <= eur_lo <= 400000 and eur_hi <= 600000):
        return None
    sym = {"EUR": "€", "USD": "$", "GBP": "£", "CHF": "CHF"}.get(cur, cur)
    per = {"year": "año", "month": "mes", "day": "día", "hour": "hora"}[period]
    orig = f"{_fmt(lo)}–{_fmt(hi)} {sym}/{per}" if hi != lo else f"{_fmt(lo)} {sym}/{per}"
    norm = f"{_fmt(eur_lo)}–{_fmt(eur_hi)} €/año" if eur_hi != eur_lo else f"{_fmt(eur_lo)} €/año"
    return {"min": round(eur_lo), "max": round(eur_hi), "text": norm, "original": orig, "approx": approx}


def salary_info(job: Dict) -> Optional[Dict]:
    """Normalises the offer's salary to euros per year. Uses the salary field, then conservative patterns in the description."""
    info = _parse_salary(str(job.get("salary") or ""), job.get("language") or "")
    if info:
        info["src"] = "oferta"
        return info
    desc = job.get("description") or ""
    for m in re.finditer(r"[^\n]{0,60}" + _AMT + r"(?:\s*(?:-|–|—|to|a|y|and)\s*" + _AMT + r")?[^\n]{0,40}", desc):
        seg = m.group(0)
        if not _CTX.search(seg) or re.search(r"million|billion|millones|funding|revenue|raised|series\s+[a-f]", seg, re.I):
            continue
        if not re.search(r"[€$£kK]|EUR|USD|GBP|euros?", seg):
            continue
        info = _parse_salary(seg, job.get("language") or "")
        if info:
            info["src"] = "descripción"
            return info
    return None
