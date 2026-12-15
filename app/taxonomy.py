#!/usr/bin/env python3
"""Field tags + seniority level classification for job postings.

Tech tags (tech profiles only): Android, iOS, Cross-platform, AI, Backend, Full-stack,
QA, DevOps, Product, Solutions, GameDev.
Business tags (non-tech profiles): Finance, Accounting, Legal, Operations, Marketing, Sales, HR, Data.
Level: Junior | Mid | Senior | Unknown (from title first, then description years-of-experience).
"""

import re
from typing import Optional, Dict, List

TAG_RULES = [
    ("Android", r"android|jetpack|\bkmp\b|(?<!java or )(?<!java/)\bkotlin\b(?!\s+backend)"),
    ("iOS", r"\bios\b|\bswift\b|swiftui"),
    ("Cross-platform", r"flutter|react native|kotlin multiplatform|multiplatform|\bkmp\b|xamarin|\.net maui|ionic|cross[- ]platform|\bmobile (engineer|developer|desarrollador|tech lead|platform)|desarrollador(a)? (mobile|m[oó]vil)|ingeniero (mobile|m[oó]vil)"),
    ("AI", r"\bai\b|\bia\b|\bllm\b|genai|machine learning|\bml\b|prompt engineer|inteligencia artificial"),
    ("Frontend", r"front[- ]?end|\bweb\s+(?:developer|engineer|dev)\b|\bui\s+(?:engineer|developer)\b|\breact(?:\.?js)?\b(?!\s+native)|\bnext\.?js\b|\bvue(?:\.?js)?\b|\bangular\b|\bsvelte\b|\btypescript\b"),
    ("Backend", r"backend|back-end|back end|server[- ]side|\bapi (engineer|developer)|java developer|java engineer|kotlin backend|python (developer|engineer)|\.net (developer|engineer)|node\.?js|golang|\bgo (developer|engineer)|desarrollador(a)? java|desarrollador(a)? python"),
    ("Full-stack", r"full[- ]?stack"),
    ("QA", r"\bqa\b|automation engineer|\bsdet\b|quality assurance|test automation|automation tester|tester|calidad"),
    ("DevOps", r"devops|\bsre\b|site reliability|platform engineer|build engineer|release engineer|developer experience|\bdevex\b|ci/cd"),
    ("Product", r"product owner|product manager|product engineer|ingeniero de producto|technical product|delivery manager|project manager|scrum master"),
    ("Solutions", r"solutions? (engineer|architect|consultant)|sales engineer|technical account|forward deployed|customer engineer|support engineer|pre-?sales|implementation engineer|ingeniero de soluciones|arquitecto de soluciones"),
    ("GameDev", r"\bunity\b|\bunreal\b|\bgodot\b|game (developer|engineer|programmer)|gameplay|desarrollador(a)? de videojuegos|videojuegos"),
]
_TAG_RES = [(tag, re.compile(rx, re.IGNORECASE)) for tag, rx in TAG_RULES]

_TECH_CATEGORIES = {
    "android", "ios", "crossplatform", "ai", "ml", "machinelearning", "backend", "frontend",
    "fullstack", "web", "webdev", "webdevelopment", "qa", "devops", "sre", "cloud", "data",
    "datascience", "dataengineering", "gamedev", "mobile", "software", "softwareengineer",
    "softwareengineering", "engineering", "developer", "security", "cybersecurity", "embedded",
    "platform", "it", "tech",
}
_TECH_SKILL_HINTS = {
    "python", "javascript", "typescript", "java", "kotlin", "swift", "react", "next.js",
    "vue", "angular", "node.js", "golang", "go", "rust", "c++", "c#", ".net", "php",
    "ruby", "docker", "kubernetes", "aws", "gcp", "azure", "postgresql", "mysql", "mongodb",
    "graphql", "django", "fastapi", "spring", "flutter", "terraform", "sql",
}


def is_tech_profile(profile: Dict) -> bool:
    """True when the candidate targets software/IT work (gates IT-only boards and tech tags)."""
    targ = (profile or {}).get("targeting") or {}
    if targ.get("include_all_tech_fields", False):
        return True
    prim = re.sub(r"[\s\-_/]+", "", (targ.get("primary_category") or "").strip().lower())
    if prim in _TECH_CATEGORIES:
        return True
    skills = {str(s).strip().lower() for s in (targ.get("core_skills") or []) if s}
    return len(skills & _TECH_SKILL_HINTS) >= 2


BUSINESS_TAG_RULES = [
    ("Finance", r"financ|treasur|tesour|fp&a|controll?er|controlad|credit|cr[eé]dito|investment|banking|risk analyst|risco|audit"),
    ("Accounting", r"accountant|accounting|contab|bookkeep|payroll|accounts (payable|receivable)|\btax\b|fiscal|impost"),
    ("Legal", r"legal|compliance|counsel|jur[ií]dic|paralegal|\baml\b|\bkyc\b"),
    ("Operations", r"operations|opera[cç][oõ]es|supply chain|logistic|procurement|compras"),
    ("Marketing", r"marketing|brand|content (manager|specialist)|\bseo\b|growth"),
    ("Sales", r"sales|account (executive|manager)|business development|comercial|vendas"),
    ("HR", r"recruit|talent|people (partner|operations)|human resources|recursos humanos|\bhr\b"),
    ("Data", r"data (analyst|scientist|engineer)|business intelligence|\bbi (analyst|developer)|analytics|analista de dados"),
]
_BUSINESS_RES = [(tag, re.compile(rx, re.IGNORECASE)) for tag, rx in BUSINESS_TAG_RULES]

TAGS = [t for t, _ in TAG_RULES] + [t for t, _ in BUSINESS_TAG_RULES]

_JUNIOR_TITLE = re.compile(r"\b(junior|jr\.?|entry[- ]level|graduate|trainee|intern|estagi[aá]ri[oa]|est[aá]gio|werkstudent)\b", re.I)
_SENIOR_TITLE = re.compile(r"\b(senior|s[eé]nior|sr\.?|staff|principal|lead|l[ií]der|head|architect|arquitecto|manager|director|diretor|gestor)\b", re.I)
_MID_TITLE = re.compile(r"\b(mid|medior|semi[- ]?senior|ssr|intermediate|mid-level|ii)\b", re.I)
_YEARS = re.compile(r"(\d{1,2})\s*(?:\+|-\s*\d{1,2}\s*)?\s*(?:years?|a[nñ]os)", re.I)


def classify_tags(title: str, description: str = "", tech: bool = True) -> List[str]:
    """Title decides the tags; description only adds tags for keyword-strong cases (stack mentions).

    Non-tech profiles (tech=False) get business tags only, so e.g. a Treasury role is never tagged 'AI'.
    """
    title = title or ""
    if not tech:
        return [tag for tag, rx in _BUSINESS_RES if rx.search(title)][:3]
    tags = [tag for tag, rx in _TAG_RES if rx.search(title)]
    # Pure backend Kotlin roles (e.g. "Backend Developer (Java or Kotlin)") are Backend, not Android
    tl = title.lower()
    if "Android" in tags and "android" not in tl and "mobile" not in tl and "kmp" not in tl and any(
        w in tl for w in ("backend", "back-end", "back end", "spring", "server")
    ):
        tags = [t for t in tags if t != "Android"]
        if "Backend" not in tags:
            tags.append("Backend")
    # Fallback on description intro only for explicit platform/domain roles (avoid false 'AI' tags from company blurbs)
    if not tags and description:
        head = description[:600]
        tags = [tag for tag, rx in _TAG_RES if tag in ("Android", "iOS", "Cross-platform") and rx.search(head)][:2]
        if not tags and re.search(r"\b(?:ai|llm|genai|machine learning)\s+(?:engineer|developer|architect|scientist)\b", head, re.I):
            tags = ["AI"]
    return tags


# Required experience: "3+ years", "3-5 years", "entre 2 y 4 años", "al menos 1,5 años"
_REQ_YEARS = re.compile(
    r"(?<!\d)(?<!\d[.,])(\d{1,2}(?:[.,]5)?)\s*\+?\s*(?:(?:-|–|a|y|to|and)\s*\d{1,2}\s*\+?\s*)?(?:years?|yrs|años?)\b", re.I
)
_EXP_CONTEXT = re.compile(r"experien|background|years? (?:of|in|as|managing)|años? (?:de|en|como)", re.I)
# Company history, contracts or data retention: not a requirement
_NOT_REQ_BEFORE = re.compile(r"trayectoria|llevamos|over the past|we have|we've|somos|period|periodo|retain|durante los", re.I)
_NOT_REQ_AFTER = re.compile(r"^\s*(?:de trayectoria|acompañando|in the market|en el mercado|in business)", re.I)


def required_years(title: str, description: str = "") -> Optional[float]:
    """Minimum years of experience the offer asks for (highest of its requirements), or None."""
    text = f"{title or ''}. {description or ''}"
    found = []
    for m in _REQ_YEARS.finditer(text):
        value = float(m.group(1).replace(",", "."))
        before = text[max(0, m.start() - 50) : m.start()]
        window = text[max(0, m.start() - 80) : m.end() + 80]
        if value > 12 or _NOT_REQ_BEFORE.search(before) or _NOT_REQ_AFTER.search(text[m.end() : m.end() + 30]):
            continue
        if _EXP_CONTEXT.search(window):
            found.append(value)
    return max(found) if found else None


def classify_level(title: str, description: str = "") -> str:
    title = title or ""
    if _JUNIOR_TITLE.search(title):
        return "Junior"
    if _MID_TITLE.search(title):
        return "Mid"
    if _SENIOR_TITLE.search(title):
        return "Senior"
    years = [int(m.group(1)) for m in _YEARS.finditer((description or "")[:3000]) if int(m.group(1)) <= 20]
    if years:
        y = min(years)
        return "Junior" if y <= 1 else "Mid" if y <= 4 else "Senior"
    return "Unknown"


def annotate(job: Dict, tech: bool = True) -> Dict:
    job["tags"] = classify_tags(job.get("title", ""), job.get("description", ""), tech=tech)
    job["level"] = classify_level(job.get("title", ""), job.get("description", ""))
    return job


# --- Rule-based seniority estimate (no AI): used when an offer states no explicit years -------------
_EST_ENTRY = re.compile(
    r"(sin experiencia|no (?:previous |prior )?experience (?:is )?(?:required|needed)|without experience|"
    r"entry[- ]level|recién titulad|reci[eé]n graduad|primer empleo|first job|beca\b|becari|pr[aá]cticas|"
    r"formaci[oó]n en centros de trabajo|\bfct\b|apprentice|aprendiz|werkstudent|trainee|junior|recent graduate|new grad)", re.I)
_EST_SENIOR = re.compile(
    r"(amplia experiencia|s[oó]lida experiencia|extensa experiencia|extensive experience|proven (?:track record|experience)|"
    r"demonstrable experience|expert(?:o|ise)? in|experto en|lead(?:ing)? (?:a )?team|liderar (?:un )?equipo|"
    r"mentor|ownership of|architect|arquitectura de soluciones|staff engineer|principal engineer)", re.I)
_EST_PRIOR = re.compile(r"(experiencia (?:previa|demostrable|profesional|laboral)|previous experience|prior experience|work experience|relevant experience|experiencia en )", re.I)


def estimate_years(title: str, description: str = "") -> Optional[float]:
    """Best-effort guess of the years an offer expects when none is stated. Returns None if there is no signal.
    Conservative: entry-level words -> 0; senior/lead words -> 6; strong-experience phrases -> 4; vague prior-experience -> 2."""
    title = title or ""
    text = (description or "")[:4000]
    if _JUNIOR_TITLE.search(title) or _EST_ENTRY.search(title):
        return 0.0
    if _SENIOR_TITLE.search(title):
        return 6.0
    if _MID_TITLE.search(title):
        return 3.0
    entry = len(_EST_ENTRY.findall(text))
    senior = len(_EST_SENIOR.findall(text))
    if entry and entry >= senior:
        return 0.5
    if senior >= 2:
        return 5.0
    if senior == 1:
        return 3.0
    if _EST_PRIOR.search(text):
        return 2.0
    return None
