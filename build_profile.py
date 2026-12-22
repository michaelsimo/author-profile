#!/usr/bin/env python3
"""Build an OpenAlex author profile (data.json + self-contained profile.html) from one OpenAlex author record.

Usage:
    export OPENALEX_API_KEY=your_key        # free key: https://openalex.org/settings/api
    python3 build_profile.py

The settings below say which OpenAlex author record to use. Only works in that
record are counted. Command-line flag --author overrides it.

Writes, next to this script (or into --out):
    data.json      the data the page reads
    profile.html   index.html with the data embedded (one file, upload anywhere)

Needs only the Python standard library. The API key is used here only and is
never written to the output.
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter

# ---- Your settings ---------------------------------------------------------
AUTHOR_ID = "A5070201115"   # the one OpenAlex author record to use
MIN_FIELD_WORKS = 10        # fields with fewer works get no box of their own
MAX_THEMES = 40             # words in the theme cloud
THEME_MONTHS = 24           # the theme cloud covers this many months
OPEN_SCIENCE_SOURCES = ["S4306400562"]  # Zenodo: these go to the Open Science section, as do all preprints

# Themes for the word cloud: (theme, pattern). OpenAlex keywords matching a pattern
# are grouped under its theme; the first match wins, so order matters. Edit freely.
# Keywords without a theme appear under their own name if several works share them.
THEMES = [
    ("Psychiatric care", r"psychiatr|mental health|health of the nation|coercive|seclusion|aggressi|de-escalation|suicid"),
    ("Maternity care", r"obstetric|postpartum|postnatal|maternity|midwi|labou?r (pain|ward)|intrapartum|normal delivery|birth"),
    ("Palliative care", r"palliative|bereave|advance care|end-of-life"),
    ("Stem cell transplantation", r"stem cell|post-transplant|relapse"),
    ("Emergency care", r"emergency|triage|disaster"),
    ("Home care", r"home care|homecare|home health"),
    ("Data & digital health", r"electronic health record|routine data|data quality|e-?health\b|digital|remote|artificial intelligence|decision support|gradient boosting|machine learning|telemedicine|prediction|model reliability|data leakage|label quality|ground truth|time series|stress detection"),
    ("Statistical methods", r"causal|acyclic|propensity|inverse probability|target trial|treatment effect|observational stud|network analysis|correlation network|missing data|multilevel|regression"),
    ("Surveys & instruments", r"validity|psychometric|questionnaire|instrument|translation|adaptation|survey|delphi|discrete choice|kidscreen|reliability"),
    ("Implementation science", r"implementation|barriers and|intervention mapping|mechanisms of change|process evaluation|program theory|fidelity|scale-up|complex intervention|trainer|feedback|behaviou?r change|design thinking|co-design|feasibility"),
    ("Health economics", r"\bcosts?\b|cost-|econom|care utili[sz]ation|resource|tariff"),
    ("Patient safety", r"safety|harm\b|teamwork climate|adverse event|medication error|\bfalls?\b|restraint|infection|pressure ulcer|trigger tool|preventab|incident|underreporting"),
    ("Quality of care", r"quality (of care|improvement|indicator|practice|certification)|care quality|missed nursing|rationing|donabedian|hospital performance|person-cent|patient-cent"),
    ("Staffing & workload", r"staffing|workforce|registered nurse|temporary nurs|overtime|workload|roster|skill mix|nurse-to-patient|\bshift\b|schedul|shortage|staff absence|nursing assistant|practical nurse|nasa-tlx|unit size|capacity|supply and demand|acuity|patient turnover|full-time|nursing shortage"),
    ("Work environment", r"work environment|work arrangement|job |turnover|retention|well-being of nurses|nurse well-being|burnout|exhaustion|presenteeism|\bpay\b|remuneration|wage|leadership|managers|organi[sz]ation|nurses' perceptions|occupational health|employ|back pain|nurses' health|role (clarity|conflict)|work-life|work-related|social support|teamwork"),
    ("New care models", r"nurse-led|advanced practice|nurse practitioner|physician assistant|task (sharing|shifting)|scope of practice|professional regulation|integrated care|interprofessional|care transition|home transition|readmission|care coordination|self-management|chronic care model"),
    ("Long-term care", r"long-term|nursing home|geriatr|older adult|elderly|frail|dementia|residents"),
    ("Care needs", r"care needs|needs assessment|care complexity"),
    ("Acute care", r"acute care|intensive care|internal medicine|medical-surgical|abcdef|mortality|hospital stay"),
    ("Patient outcomes", r"quality of life|satisfaction|patient experience|patient outcome|discharge outcome|symptom|psychological well-being|family functioning"),
]
# Places are not themes: keywords matching this never appear under their own name.
IGNORED_KEYWORDS = r"switzerland|swiss|germany|austria|sweden|\biran\b|europe|countries"
# ----------------------------------------------------------------------------

API = "https://api.openalex.org"
PUB_TYPES = "article|review|book-chapter|book|letter|editorial"
YEARS_SHOWN = 15
TOP_TYPES = ("article", "review")  # OpenAlex types in the list of most cited papers
TOP_YEARS = 10  # that list covers this many years, ending 24 months ago
SEL = "id,doi,title,display_name,publication_year,publication_date,type,fwci,cited_by_count,primary_location"


def get(path, params, key):
    params = dict(params)
    if key:
        params["api_key"] = key
    url = f"{API}/{path}?{urllib.parse.urlencode(params, safe=':|,>!')}"
    for attempt in range(5):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and attempt < 4:
                time.sleep(2 ** attempt)
                continue
            body = e.read().decode("utf-8", "replace")[:300]
            sys.exit(f"OpenAlex error {e.code} for {path}: {body}")
        except urllib.error.URLError as e:
            if attempt < 4:
                time.sleep(2 ** attempt)
                continue
            sys.exit(f"Network error: {e}")


def short_id(url):
    return (url or "").rsplit("/", 1)[-1]


def clean_venue(name):
    return re.sub(r"\s*\(CERN European Organization for Nuclear Research\)", "", name or "")


def work_row(w, me=frozenset()):
    src = ((w.get("primary_location") or {}).get("source") or {})
    row = {
        "title": w.get("title") or w.get("display_name") or "(untitled)",
        "year": w.get("publication_year"),
        "date": w.get("publication_date"),
        "venue": clean_venue(src.get("display_name")),
        "type": w.get("type"),
        "fwci": w.get("fwci"),
        "cited_by": w.get("cited_by_count"),
        "doi": (w.get("doi") or "").replace("https://doi.org/", ""),
        "id": w.get("id"),
    }
    if "authorships" in w:
        row["authors"] = [{"name": (au.get("author") or {}).get("display_name") or "",
                           "me": (au.get("author") or {}).get("id") in me} for au in w["authorships"]]
    return row


GROUP = re.compile(r"group|team|consortium|collaborat|investigators|network|study", re.I)


def theme_of(keyword):
    """Name of the first theme whose pattern matches the keyword, or None."""
    return next((name for name, pattern in THEMES if re.search(pattern, keyword, re.I)), None)


def author_role(w, me):
    """'fl' if the author is first or last (a study group listed after them is ignored), else 'co'."""
    au = w.get("authorships") or []
    idx = [i for i, x in enumerate(au) if (x.get("author") or {}).get("id") == me]
    if not idx:
        return "co"
    i = idx[0]
    if i == 0 or all(GROUP.search((x.get("author") or {}).get("display_name") or "") for x in au[i + 1:]):
        return "fl"
    return "co"


def per_year(w):
    """Citations divided by the years since publication."""
    age = (dt.date.today() - dt.date.fromisoformat(w["publication_date"])).days / 365.25
    return w["cited_by_count"] / max(age, 1)


def all_works(flt, select, key):
    """Every work matching flt, using cursor paging (needs an API key past the first page)."""
    out, cursor = [], "*"
    while cursor:
        res = get("works", {"filter": flt, "per_page": 200, "cursor": cursor, "select": select}, key)
        out += res["results"]
        cursor = res["meta"].get("next_cursor") if res["results"] else None
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--author", default=AUTHOR_ID, help="OpenAlex author ID (default: %(default)s)")
    ap.add_argument("--api-key", default=os.environ.get("OPENALEX_API_KEY"), help="defaults to $OPENALEX_API_KEY")
    ap.add_argument("--out", default=os.path.dirname(os.path.abspath(__file__)))
    a = ap.parse_args()
    if not a.api_key:
        print("Warning: no API key set; OpenAlex allows only a tiny daily budget without one.", file=sys.stderr)

    aid = short_id(a.author.strip())
    k = a.api_key
    wf = f"authorships.author.id:{aid}"
    today = dt.date.today()

    # 1. The author record: name, totals, citations and works per year
    rec = get(f"authors/{aid}", {}, k)
    me_ids = frozenset({rec["id"]})
    li = rec.get("last_known_institutions") or []
    stats = rec.get("summary_stats") or {}
    cy = {c["year"]: c for c in rec.get("counts_by_year", [])}
    by_year = [{"year": y, "works": cy.get(y, {}).get("works_count", 0), "citations": cy.get(y, {}).get("cited_by_count", 0)}
               for y in range(today.year - YEARS_SHOWN + 1, today.year + 1)]

    # 2. Tables: last 12 months (publication types only; preprints from any
    #    source and Zenodo items of any type go into Open Science)
    since = (today - dt.timedelta(days=365)).isoformat()
    theme_since = (today - dt.timedelta(days=round(THEME_MONTHS * 365 / 12))).isoformat()
    period = all_works(f"{wf},from_publication_date:{min(since, theme_since)}", SEL + ",authorships,keywords", k)
    recent = [w for w in period if (w.get("publication_date") or "") >= since]
    recent.sort(key=lambda w: w.get("publication_date") or "", reverse=True)
    os_ids = {f"https://openalex.org/{x}" for x in OPEN_SCIENCE_SOURCES}

    def is_os(w):
        src = ((w.get("primary_location") or {}).get("source") or {}).get("id")
        return w.get("type") == "preprint" or src in os_ids

    open_sci = [w for w in recent if is_os(w)]
    latest = [w for w in recent if not is_os(w) and w.get("type") in PUB_TYPES.split("|")]

    # 3. FWCI and citation percentile per work, by field (box plots).
    #    Only works at least two years old, so citations have had time to accrue.
    try:
        cutoff = today.replace(year=today.year - 2).isoformat()
    except ValueError:  # 29 February
        cutoff = (today - dt.timedelta(days=730)).isoformat()
    pool = all_works(f"{wf},to_publication_date:{cutoff}", "id,fwci,citation_normalized_percentile,primary_topic", k)
    byf = {}
    for w in pool:
        if w.get("fwci") is None:
            continue
        f = (((w.get("primary_topic") or {}).get("field")) or {}).get("display_name") or "No field"
        pct = (w.get("citation_normalized_percentile") or {}).get("value")
        byf.setdefault(f, []).append((w["fwci"], pct))
    big = [f for f, v in sorted(byf.items(), key=lambda x: -len(x[1])) if len(v) >= MIN_FIELD_WORKS][:4]
    groups = [("All works", [x for v in byf.values() for x in v])] + [(f, byf[f]) for f in big]
    dist = [{"name": n, "fwci": [x[0] for x in v], "pct": [x[1] for x in v]} for n, v in groups]

    # 4. Most cited papers: articles and reviews among the 10% most cited of
    #    their subfield, year and type. All of them are listed; the page orders
    #    them by date, citations per year, citations or FWCI.
    top_since = f"{int(cutoff[:4]) - TOP_YEARS}{cutoff[4:]}"
    eligible = all_works(f"{wf},type:{'|'.join(TOP_TYPES)},from_publication_date:{top_since},to_publication_date:{cutoff}",
                         SEL + ",authorships,citation_normalized_percentile", k)
    top10pct = [w for w in eligible if (w.get("citation_normalized_percentile") or {}).get("is_in_top_10_percent")]
    top10pct.sort(key=lambda w: w["publication_date"], reverse=True)
    for w in top10pct:
        if len(w["authorships"]) >= 100:  # lists stop at 100 authors; the single record has them all
            w["authorships"] = get(f"works/{short_id(w['id'])}", {"select": "authorships"}, k)["authorships"]

    # 5. Themes for the word cloud, from the same kinds of works as the two lists
    #    above (publications, preprints, Zenodo items) but over THEME_MONTHS months.
    #    A work counts once per theme, however many of its keywords belong to it.
    works_in, terms = Counter(), {}
    theme_pool = [w for w in period if (w.get("publication_date") or "") >= theme_since
                  and (is_os(w) or w.get("type") in PUB_TYPES.split("|"))]
    for w in theme_pool:
        found = {}
        for kw in w.get("keywords") or []:
            name = kw.get("display_name")
            theme = name and (theme_of(name) or (None if re.search(IGNORED_KEYWORDS, name, re.I) else name))
            if theme:
                found.setdefault(theme, set()).add(name)
        for theme, names in found.items():
            works_in[theme] += 1
            terms.setdefault(theme, Counter()).update(names)
    known = {name for name, _ in THEMES}
    themes = [{"name": t, "count": c,
               "terms": [k for k, _ in sorted(terms[t].items(), key=lambda x: (-x[1], x[0].lower()))]}
              for t, c in works_in.items() if t in known or c > 1]
    themes.sort(key=lambda t: (-t["count"], t["name"].lower()))
    themes = themes[:MAX_THEMES]

    data = {
        "generated": today.isoformat(),
        "author_id": aid,
        "orcid": (rec.get("orcid") or "").replace("https://orcid.org/", ""),
        "name": rec.get("display_name"),
        "institution": li[0]["display_name"] if li else "",
        "type_filter": PUB_TYPES,
        "totals": {"works": rec.get("works_count", 0), "citations": rec.get("cited_by_count", 0),
                   "h_index": stats.get("h_index"), "i10_index": stats.get("i10_index")},
        "by_year": by_year,
        "themes": themes,
        "theme_months": THEME_MONTHS,
        "theme_works": len(theme_pool),
        "latest_since": since,
        "latest": [work_row(w, me_ids) for w in latest],
        "open_science": [work_row(w, me_ids) for w in open_sci],
        "top10pct": [dict(work_row(w, me_ids), role=author_role(w, rec["id"]), per_year=round(per_year(w), 2)) for w in top10pct],
        "top_since": top_since,
        "dist_cutoff": cutoff,
        "dist": dist,
    }

    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    tpl = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")
    if os.path.exists(tpl):
        html = open(tpl, encoding="utf-8").read()
        blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
        with open(os.path.join(a.out, "profile.html"), "w", encoding="utf-8") as f:
            f.write(html.replace("/*DATA*/", blob, 1))
        print(f"Wrote data.json and profile.html to {a.out}")
    else:
        print(f"Wrote data.json to {a.out} (index.html not found, so no profile.html)")
    t = data["totals"]
    print(f"{aid} · {t['works']} works · {t['citations']} citations · h={t['h_index']} · i10={t['i10_index']}")


if __name__ == "__main__":
    main()
