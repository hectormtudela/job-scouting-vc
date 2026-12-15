"""Builds a draft profile from the text of a CV. Pure rules (regex + counts): no network, no AI.

analyze(text)  -> what was understood from the CV (name, skills, languages, years, roles, summary).
build_profile(analysis, answers) -> a full profile.json structure ready to save.
Everything it returns is only a first draft: the interface lets the user edit every field.
"""

import datetime
import re
import unicodedata
from collections import Counter
from typing import Dict, List, Optional, Tuple

import insights

# ----------------------------------------------------------------------------- languages
# canonical (stored) name -> (Spanish label shown in the UI, regex found in a CV)
LANGS = {
    "Spanish": ("Español", r"espa[nñ]ol|castellano|spanish"),
    "English": ("Inglés", r"ingl[eé]s|english"),
    "German": ("Alemán", r"alem[aá]n|german|deutsch"),
    "Italian": ("Italiano", r"italiano|italian"),
    "French": ("Francés", r"franc[eé]s|french"),
    "Catalan": ("Catalán", r"catal[aá]n|catalan"),
    "Portuguese": ("Portugués", r"portugu[eé]s|portuguese"),
    "Galician": ("Gallego", r"gallego|galician"),
    "Basque": ("Euskera", r"euskera|vasco|basque"),
}
LEVELS = ["Nativo", "C2", "C1", "B2", "B1", "A2", "A1"]
# names used by insights.languages() when an offer asks for another language
DETECTOR_NAME = {"German": "Alemán", "French": "Francés", "Italian": "Italiano", "Catalan": "Catalán",
                 "Portuguese": "Portugués"}

_LEVEL_WORDS = [
    (re.compile(r"nativ|materno|native|biling|biling", re.I), "Nativo"),
    (re.compile(r"\bC2\b|proficiency|maestr[ií]a", re.I), "C2"),
    (re.compile(r"\bC1\b|advanced|avanzad|alto\b|fluent|fluido|profesional", re.I), "C1"),
    (re.compile(r"\bB2\b|first\b|upper|medio[\s-]alto", re.I), "B2"),
    (re.compile(r"\bB1\b|intermedi|medio\b|preliminary", re.I), "B1"),
    (re.compile(r"\bA2\b|element|b[aá]sico|basic", re.I), "A2"),
    (re.compile(r"\bA1\b|principiante|beginner", re.I), "A1"),
]


def _level_near(text: str) -> Optional[str]:
    for rx, lv in _LEVEL_WORDS:
        if rx.search(text):
            return lv
    return None


def detect_languages(text: str) -> List[Dict]:
    """Languages mentioned with a level next to them (same line). Spanish is assumed native if nothing else says so."""
    found: Dict[str, str] = {}
    for line in text.splitlines():
        if len(line) > 200:
            continue
        for key, (_, rx) in LANGS.items():
            m = re.search(rf"(?<![a-záéíóúñ]){rx}(?![a-záéíóúñ])", line, re.I)
            if not m:
                continue
            ctx = line[m.start(): m.end() + 45]
            lv = _level_near(ctx) or _level_near(line[max(0, m.start() - 25): m.start()])
            if lv and (key not in found or LEVELS.index(lv) < LEVELS.index(found[key])):
                found[key] = lv
    return [{"name": k, "level": v} for k, v in sorted(found.items(), key=lambda kv: LEVELS.index(kv[1]))]


# ----------------------------------------------------------------------------- years of experience
_MON = {"ene": 1, "jan": 1, "feb": 2, "mar": 3, "abr": 4, "apr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8, "aug": 8,
        "sep": 9, "oct": 10, "nov": 11, "dic": 12, "dec": 12}
_MTOK = (r"(?:(?P<{p}n>\d{{1,2}})\s*[/.\-]\s*|(?P<{p}w>ene|jan|feb|mar|abr|apr|may|jun|jul|ago|aug|sept?|oct|nov|dic|dec)"
         r"[a-z]*\.?\s*(?:de\s+)?)?")
_RANGE = re.compile(_MTOK.format(p="a") + r"(?P<y1>19\d\d|20\d\d)\s*(?:-|–|—|a|to|hasta)\s*(?:" + _MTOK.format(p="b")
                    + r"(?P<y2>19\d\d|20\d\d)|(?P<now>actualidad|presente|actual|present|current|hoy|now))", re.I)
_EDU_LINE = re.compile(r"m[aá]ster|master|grado|bachelor|educaci|t[eé]cnico superior|ciclo|certific|curso|universidad|"
                       r"bachillerato|formaci|\bFP\b|\bDAM\b|\bDAW\b|\bASIR\b", re.I)
_TECH_JOB = re.compile(r"developer|desarroll|software|\bIT\b|inform[aá]tic|program|ingenier|engineer|analista|analyst|"
                       r"\bdatos\b|\bdata\b|devops|\bQA\b|tester|becari|\bintern\b|sistemas|soporte t[eé]cnico", re.I)


def _month(m, p: str, default: int) -> int:
    if m.group(p + "n"):
        v = int(m.group(p + "n"))
        return v if 1 <= v <= 12 else default
    if m.group(p + "w"):
        return _MON.get(m.group(p + "w").lower()[:3], default)
    return default


def estimate_years(text: str, today: Optional[datetime.date] = None) -> Optional[float]:
    """Sums the date ranges that look like tech work (not studies, not unrelated jobs). A draft: the user edits it."""
    today = today or datetime.date.today()
    now = today.year * 12 + today.month - 1
    lines = text.splitlines()
    spans: List[Tuple[int, int]] = []
    for i, ln in enumerate(lines):
        for m in _RANGE.finditer(ln):
            if _EDU_LINE.search(ln):
                continue
            ctx = " ".join(lines[max(0, i - 3): i + 3])
            if not (_TECH_JOB.search(ctx) or find_terms_fast(ctx)):
                continue
            a = int(m.group("y1")) * 12 + _month(m, "a", 1) - 1
            b = now if m.group("now") else int(m.group("y2")) * 12 + _month(m, "b", 12) - 1
            b = min(b, now)
            if b >= a:
                spans.append((a, b + 1))
    if not spans:
        return None
    spans.sort()
    total, cur_a, cur_b = 0, spans[0][0], spans[0][1]
    for a, b in spans[1:]:
        if a <= cur_b:
            cur_b = max(cur_b, b)
        else:
            total += cur_b - cur_a
            cur_a, cur_b = a, b
    total += cur_b - cur_a
    return round(min(total, 600) / 12 * 2) / 2  # to the nearest half year


def find_terms_fast(text: str) -> bool:
    return any(rx.search(text) for k, rx in insights._RX.items() if k not in _GENERIC_PRE)


_GENERIC_PRE = {"Excel", "Scrum", "Jira", "Git", "Linux"}


# ----------------------------------------------------------------------------- skills and roles
_EXTRA = {"Swift": r"swift(?:ui)?", "Android": r"android", "iOS": r"\bios\b", "Flutter": r"flutter",
          "React Native": r"react\s?native", "Unity": r"unity", "Ruby": r"ruby", "HTML": r"html5?", "CSS": r"css3?",
          "Figma": r"figma", "Postman": r"postman", "Hibernate": r"hibernate", "Maven": r"maven"}
_EXTRA_RX = {k: re.compile(r"(?<![A-Za-z0-9+#])(?:%s)(?![A-Za-z0-9+#])" % v, re.I) for k, v in _EXTRA.items()}
_GENERIC = {"Scrum", "Jira", "Excel", "Git", "Linux", "Bash", "Testing", "REST", "CI/CD"}

# category -> (skills that vote for it, tier1, tier2, tier3, spanish queries)
CATS: Dict[str, Tuple[set, List[str], List[str], List[str], List[str]]] = {
    "Data": ({"SQL", "SQL Server", "Power BI", "Tableau", "ETL", "Spark", "PySpark", "Databricks", "Pandas", "Data Factory",
              "Snowflake", "BigQuery", "Airflow", "dbt", "Data Warehouse", "Data Lake", "Hadoop", "Kafka", "SSIS", "Synapse",
              "Fabric", "Delta Lake", "Redshift", "Looker", "Qlik", "Excel"},
             ["Data Engineer", "Data Analyst", "SQL Developer"], ["BI Developer", "Analytics Engineer", "Database Developer"],
             ["Data Scientist", "Python Developer"], ["Ingeniero de Datos", "Analista de Datos", "Desarrollador SQL"]),
    "AI": ({"Machine Learning", "Deep Learning", "TensorFlow", "PyTorch", "Scikit-learn", "NLP", "LLM", "RAG", "IA generativa",
            "MLOps", "NumPy"},
           ["AI Engineer", "Machine Learning Engineer", "Data Scientist"], ["NLP Engineer", "MLOps Engineer", "Python Developer"],
           ["Data Engineer", "Software Engineer"], ["Ingeniero de IA", "Ingeniero de Machine Learning", "Científico de Datos"]),
    "Backend": ({"Java", "Spring", "C#", ".NET", "Python", "Django", "Flask", "FastAPI", "Node.js", "Go", "PHP", "Kotlin",
                 "Entity Framework", "Microservicios", "GraphQL", "PostgreSQL", "MySQL", "Hibernate", "Maven", "Ruby", "Rust"},
                ["Backend Developer", "Software Engineer", "Software Developer"], ["API Developer", "Full Stack Developer"],
                ["Python Developer", "Java Developer", ".NET Developer"],
                ["Desarrollador Backend", "Programador", "Desarrollador de Software"]),
    "Frontend": ({"React", "Angular", "Vue", "JavaScript", "TypeScript", "HTML", "CSS", "Figma"},
                 ["Frontend Developer", "Web Developer", "React Developer"], ["UI Developer", "JavaScript Developer"],
                 ["Full Stack Developer", "Software Engineer"],
                 ["Desarrollador Frontend", "Desarrollador Web", "Programador Web"]),
    "DevOps": ({"Docker", "Kubernetes", "Terraform", "Jenkins", "Ansible", "Grafana", "Azure DevOps", "AWS", "GCP", "Azure"},
               ["DevOps Engineer", "Cloud Engineer", "Site Reliability Engineer"], ["Platform Engineer", "Systems Engineer"],
               ["Cloud Architect", "Backend Developer"], ["Ingeniero DevOps", "Ingeniero Cloud", "Administrador de Sistemas"]),
    "Mobile": ({"Swift", "Android", "iOS", "Flutter", "React Native", "Kotlin"},
               ["Mobile Developer", "Android Developer", "iOS Developer"], ["Flutter Developer", "React Native Developer"],
               ["Software Engineer"], ["Desarrollador Móvil", "Desarrollador Android", "Desarrollador iOS"]),
    "QA": ({"Selenium", "Testing", "Postman"},
           ["QA Engineer", "Test Automation Engineer", "QA Analyst"], ["Software Tester", "SDET"],
           ["Software Engineer"], ["Ingeniero QA", "Tester de Software", "Analista QA"]),
}
_LANG_ROLE = {"Python": "Python Developer", "Java": "Java Developer", "C#": ".NET Developer", ".NET": ".NET Developer",
              "JavaScript": "JavaScript Developer", "PHP": "PHP Developer", "Go": "Go Developer", "Kotlin": "Kotlin Developer"}
_LANG_ROLE_ES = {"Python": "Desarrollador Python", "Java": "Desarrollador Java", "C#": "Desarrollador .NET",
                 ".NET": "Desarrollador .NET", "JavaScript": "Desarrollador JavaScript", "PHP": "Desarrollador PHP"}


def find_skills(text: str) -> List[str]:
    """Skills ordered by how often they appear (ties by first position)."""
    hits: List[Tuple[int, int, str]] = []
    for name, rx in list(insights._RX.items()) + list(_EXTRA_RX.items()):
        ms = list(rx.finditer(text))
        if ms:
            hits.append((-len(ms), ms[0].start(), name))
    hits.sort()
    out = [n for _, _, n in hits]
    if "SQL Server" in out and "SQL" in out:
        pass  # both are useful: "SQL" for generic offers, "SQL Server" for specific ones
    return out


_CAT_WORDS = {
    "Data": r"\bdatos\b|\bdata\b|big data|anal[ií]tica|business intelligence|\bBI\b|base de datos|database",
    "AI": r"inteligencia artificial|\bIA\b|\bAI\b|machine learning|aprendizaje autom",
    "Backend": r"backend|back-end|servidor|\bAPI\b",
    "Frontend": r"frontend|front-end|interfaz|\bUI\b|\bUX\b|dise[nñ]o web",
    "DevOps": r"devops|cloud|infraestructura|sysadmin|administrador de sistemas",
    "Mobile": r"m[oó]vil|mobile|android|\bios\b|multiplataforma",
    "QA": r"\bQA\b|calidad de software|testing|pruebas",
}


def pick_category(skills: List[str], text: str = "") -> str:
    score: Counter = Counter()
    for cat, rx in _CAT_WORDS.items():
        score[cat] += min(len(re.findall(rx, text, re.I)), 6) * 1.5
    for rank, s in enumerate(skills):
        w = 3 if rank < 6 else 2 if rank < 14 else 1
        for cat, (votes, *_rest) in CATS.items():
            if s in votes:
                score[cat] += w
    return score.most_common(1)[0][0] if score else "Backend"


def seniority(years: Optional[float]) -> str:
    if years is None or years < 2:
        return "junior"
    return "mid" if years < 5 else "senior"


def _titles(base: List[str], level: str) -> List[str]:
    if level == "junior":
        return [f"Junior {t}" for t in base]
    if level == "senior":
        return [f"Senior {t}" for t in base]
    return list(base)


def _titles_es(base: List[str], level: str) -> List[str]:
    if level == "junior":
        return [f"{t} Junior" for t in base]
    if level == "senior":
        return [f"{t} Senior" for t in base]
    return list(base)


def roles_for(category: str, skills: List[str], years: Optional[float]) -> Dict:
    _, t1, t2, t3, es = CATS[category]
    lvl = seniority(years)
    t1, t2, t3 = list(t1), list(t2), list(t3)
    top_lang = next((s for s in skills if s in _LANG_ROLE), None)
    if top_lang and category in ("Backend", "Data", "AI") and _LANG_ROLE[top_lang] not in t1 + t2 + t3:
        t2.append(_LANG_ROLE[top_lang])
    es = list(es) + ([_LANG_ROLE_ES[top_lang]] if top_lang in _LANG_ROLE_ES else [])
    return {"tier1": _titles(t1, lvl), "tier2": _titles(t2[:3], lvl), "tier3": t3[:3] and _titles(t3[:3], lvl),
            "es": _titles_es(es, lvl)}


# ----------------------------------------------------------------------------- name, education, summary
_NOT_NAME = re.compile(r"curr[ií]culum|resume|\bcv\b|@|http|www\.|\d|linkedin|github|perfil|profile|datos|contacto", re.I)


def guess_name(text: str) -> str:
    for ln in text.splitlines()[:12]:
        s = re.sub(r"\s+", " ", ln).strip(" |·•-–—")
        words = s.split()
        if 2 <= len(words) <= 5 and len(s) <= 50 and not _NOT_NAME.search(s) and all(w[:1].isalpha() for w in words):
            if sum(w[:1].isupper() for w in words) >= 2:
                return s.title() if s.isupper() else s
    return ""


_EDU = re.compile(r"(m[aá]ster[^\n]{0,70}|grado[^\n]{0,70}|ingenier[ií]a[^\n]{0,60}|t[eé]cnico superior[^\n]{0,70}|"
                  r"bachelor[^\n]{0,60}|master[^\n]{0,60}|licenciatura[^\n]{0,60}|ciclo formativo[^\n]{0,60})", re.I)


def find_education(text: str) -> List[str]:
    out: List[str] = []
    for m in _EDU.finditer(text):
        s = re.sub(r"\s+", " ", m.group(1)).strip(" ,;:-–—|")
        s = re.split(r"\s(?:19|20)\d\d", s)[0].strip(" ,;:-–—|(")
        if 6 <= len(s) <= 80 and s.lower() not in (o.lower() for o in out):
            out.append(s)
        if len(out) == 2:
            break
    return out


_ROLE_ES = {"Data": "datos", "AI": "inteligencia artificial", "Backend": "desarrollo backend", "Frontend": "desarrollo frontend",
            "DevOps": "cloud y DevOps", "Mobile": "desarrollo móvil", "QA": "calidad de software (QA)"}


def make_summary(category: str, years: Optional[float], skills: List[str], languages: List[Dict], education: List[str]) -> str:
    lvl = seniority(years)
    head = {"junior": "Perfil junior", "mid": "Profesional", "senior": "Profesional senior"}[lvl] + f" orientado a {_ROLE_ES[category]}"
    if years:
        head += f", con aproximadamente {years:g} {'año' if years == 1 else 'años'} de experiencia"
    parts = [head + "."]
    core = [s for s in skills if s not in _GENERIC][:8]
    if core:
        parts.append("Tecnologías: " + ", ".join(core) + ".")
    if education:
        parts.append("Formación: " + "; ".join(education) + ".")
    langs = [f"{LANGS[l['name']][0]} ({l['level']})" for l in languages if l["name"] in LANGS]
    if langs:
        parts.append("Idiomas: " + ", ".join(langs) + ".")
    return " ".join(parts)


# ----------------------------------------------------------------------------- public API
def analyze(text: str) -> Dict:
    text = text or ""
    skills = find_skills(text)
    years = estimate_years(text)
    langs = detect_languages(text)
    if not any(l["name"] == "Spanish" for l in langs) and re.search(r"[áéíóúñ¿¡]", text):
        langs.insert(0, {"name": "Spanish", "level": "Nativo"})  # a CV written in Spanish: a sensible default, editable
    category = pick_category(skills, text)
    roles = roles_for(category, skills, years)
    core = [s for s in skills if s not in _GENERIC][:8]
    bonus = [s for s in skills if s not in core][:10]
    edu = find_education(text)
    return {"name": guess_name(text), "skills": skills, "core_skills": core, "bonus_skills": bonus,
            "languages": langs, "years_experience": years, "category": category, "roles": roles,
            "education": edu, "summary": make_summary(category, years, skills, langs, edu),
            "chars": len(text), "found": bool(skills or langs or years is not None)}


COUNTRIES = {  # label shown -> (country, code, remote regions)
    "España": ("Spain", "ES", ["Spain", "España", "European Union", "EU", "EMEA", "Europe", "Worldwide", "Anywhere", "Global"]),
    "Portugal": ("Portugal", "PT", ["Portugal", "European Union", "EU", "EMEA", "Europe", "Worldwide", "Anywhere", "Global"]),
    "Francia": ("France", "FR", ["France", "European Union", "EU", "EMEA", "Europe", "Worldwide", "Anywhere", "Global"]),
    "Alemania": ("Germany", "DE", ["Germany", "European Union", "EU", "EMEA", "Europe", "Worldwide", "Anywhere", "Global"]),
    "Italia": ("Italy", "IT", ["Italy", "European Union", "EU", "EMEA", "Europe", "Worldwide", "Anywhere", "Global"]),
    "Irlanda": ("Ireland", "IE", ["Ireland", "European Union", "EU", "EMEA", "Europe", "Worldwide", "Anywhere", "Global"]),
    "Reino Unido": ("United Kingdom", "GB", ["United Kingdom", "UK", "EMEA", "Europe", "Worldwide", "Anywhere", "Global"]),
    "México": ("Mexico", "MX", ["Mexico", "LATAM", "Latin America", "Worldwide", "Anywhere", "Global"]),
    "Argentina": ("Argentina", "AR", ["Argentina", "LATAM", "Latin America", "Worldwide", "Anywhere", "Global"]),
    "Colombia": ("Colombia", "CO", ["Colombia", "LATAM", "Latin America", "Worldwide", "Anywhere", "Global"]),
    "Chile": ("Chile", "CL", ["Chile", "LATAM", "Latin America", "Worldwide", "Anywhere", "Global"]),
    "Estados Unidos": ("United States", "US", ["United States", "USA", "US", "North America", "Worldwide", "Anywhere", "Global"]),
}


def _fold(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s or "") if unicodedata.category(c) != "Mn").lower()


def country_info(label_or_name: str) -> Tuple[str, str, List[str]]:
    f = _fold(label_or_name)
    for label, (name, code, regions) in COUNTRIES.items():
        if f in (_fold(label), _fold(name)):
            return name, code, list(regions)
    return label_or_name or "Spain", "", [label_or_name or "Worldwide", "Worldwide", "Anywhere", "Global"]


def build_profile(a: Dict, cv_path: str = "", country: str = "España", city: str = "",
                  remote: bool = True, hybrid: bool = True, onsite: bool = False) -> Dict:
    """A complete profile.json from an analysis plus a few answers."""
    cname, code, regions = country_info(country)
    r = a.get("roles") or {}
    levels = {l["name"]: l["level"] for l in a.get("languages") or []}
    en = levels.get("English")
    en = "C2" if en == "Nativo" else en if en in ("A2", "B1", "B2", "C1", "C2") else ("A2" if en == "A1" else "")
    es = r.get("es") or []
    queries = {"EN": _chunk(r.get("tier1", []) + r.get("tier2", []) + r.get("tier3", []))}
    if code in ("ES", "MX", "AR", "CO", "CL") and es:
        queries["ES"] = _chunk(es)
    category = a.get("category") or "Backend"
    return {
        "candidate": {
            "name": a.get("name") or "", "cv_path": cv_path, "cv_summary": a.get("summary") or "",
            "languages": [l["name"] for l in a.get("languages") or []], "language_levels": levels,
            "former_employers": [], "years_experience": a.get("years_experience"), "english_level": en,
            "skills": a.get("bonus_skills") or [],
        },
        "location": {"country": cname, "country_code": code or "ES", "city": city, "extra_cities": [],
                     "city_aliases": [city] if city else [], "blocked_nearby_towns": [], "remote_regions": regions},
        "work_model": {"remote": remote, "hybrid": hybrid, "onsite": onsite, "hybrid_onsite_city_only": True,
                       "allow_freelance": False},
        "targeting": {
            "primary_category": category,
            "primary_category_keywords": [s.lower() for s in (a.get("core_skills") or [])[:8]],
            "target_roles": {"tier1": r.get("tier1", []), "tier2": r.get("tier2", []), "tier3": r.get("tier3", [])},
            "linkedin_queries": queries,
            "core_skills": [s.lower() for s in a.get("core_skills") or []],
            "bonus_skills": [s.lower() for s in a.get("bonus_skills") or []],
            "reject_title_keywords": ["marketing manager", "sales manager", "sales representative", "counsel", "lawyer",
                                      "attorney", "talent community", "partnerships", "rater"],
            "exclude_senior_generic_product": False, "include_all_tech_fields": False,
            "allow_junior": seniority(a.get("years_experience")) == "junior", "min_salary": None, "min_match_score": 3,
            "currency": "EUR" if code in ("ES", "PT", "FR", "DE", "IT", "IE") else "USD", "hide_senior": False,
        },
        "gmail": {"lookback_days": 60, "extra_ignored_company_keys": []},
        "features": {"gmail_sync": False, "ai_review": False, "ai_gmail": False, "local_city_tab": True,
                     "parttime_tab": False, "spain_boards": code == "ES"},
    }


def _chunk(items: List[str], size: int = 4) -> List[str]:
    out = []
    for i in range(0, len(items), size):
        c = [f'"{x}"' for x in items[i:i + size] if x]
        if c:
            out.append(" OR ".join(c))
    return out
