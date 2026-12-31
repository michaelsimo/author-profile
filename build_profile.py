#!/usr/bin/env python3
"""Build an OpenAlex author profile (two self-contained web pages) from one OpenAlex author record.

Usage:
    export OPENALEX_API_KEY=your_key        # free key: https://openalex.org/settings/api
    python3 build_profile.py

The settings below say which OpenAlex author record to use. Only works in that
record are counted. Command-line flag --author overrides it.

Writes, next to this script (or into --out):
    data.json               the data the profile page reads
    profile.html            index.html with the data embedded; publish it as index.html
    detailed-analysis.html  detailed.html with its data embedded: box plots by field,
                            most cited papers, and citations over time
    selection/              selection.html and its list of papers
    cv/                     the CVs as PDF

Colours, tables and other parts that both pages use live in index.html between
"shared:NAME" and "end:NAME"; detailed.html takes them from there with "use:NAME".

Needs only the Python standard library. The API key is used here only and is
never written to the output.
"""
import argparse
import datetime as dt
import json
import os
import re
import shutil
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
OPEN_SCIENCE_SOURCES = ["S4306400562"]  # Zenodo (data, protocols): listed under Open Science, not among the publications
IGNORED_SOURCES = ["S4377196282", "S4363604615"]  # Figshare (supplementary files), Publons (author responses): never shown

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
TOP_TYPES = ("article", "review")  # OpenAlex types in the box plots and the list of most cited papers
# Items OpenAlex types as articles but that are not journal papers: Zenodo deposits
# (protocols, instruments). They don't count as "articles and reviews" anywhere
# (box plots, most cited papers, the detailed page's filter).
NOT_ARTICLE_SOURCES = {"https://openalex.org/S4306400562"}   # Zenodo


def is_article(w):
    """An article or review that is not a Zenodo deposit."""
    src = ((w.get("primary_location") or {}).get("source") or {}).get("id")
    return w.get("type") in TOP_TYPES and src not in NOT_ARTICLE_SOURCES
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


# Journals OpenAlex is missing for some papers (reported to OpenAlex, not fixed yet).
# The page shows these names and treats them as journals; citations and FWCI are unchanged.
VENUE_FIX = {
    "https://openalex.org/W43409131": "SJWEH Supplements",       # job strain paper, 2008
    "https://openalex.org/W109200012": "La Medicina del Lavoro",  # NEXT paper, 2006
}


def subfield_label(w):
    """Field and subfield of the main topic, such as "Nursing: Research and Theory"."""
    t = w.get("primary_topic") or {}
    return ": ".join(x for x in ((t.get("field") or {}).get("display_name"), (t.get("subfield") or {}).get("display_name")) if x)


def work_row(w, me=frozenset()):
    src = ((w.get("primary_location") or {}).get("source") or {})
    row = {
        "title": w.get("title") or w.get("display_name") or "(untitled)",
        "year": w.get("publication_year"),
        "date": w.get("publication_date"),
        "venue": VENUE_FIX.get(w.get("id")) or clean_venue(src.get("display_name")),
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


def author_position(w, me):
    """'first', 'last' (a study group listed after them is ignored) or 'co'. A sole author is 'first'."""
    au = w.get("authorships") or []
    idx = [i for i, x in enumerate(au) if (x.get("author") or {}).get("id") == me]
    if not idx:
        return "co"
    i = idx[0]
    if i == 0:
        return "first"
    if all(GROUP.search((x.get("author") or {}).get("display_name") or "") for x in au[i + 1:]):
        return "last"
    return "co"


def author_role(w, me):
    """'fl' if the author is first or last, else 'co'."""
    return "co" if author_position(w, me) == "co" else "fl"


def per_year(w):
    """Citations divided by the years since publication."""
    age = (dt.date.today() - dt.date.fromisoformat(w["publication_date"])).days / 365.25
    return w["cited_by_count"] / max(age, 1)


def source_id(w):
    return short_id(((w.get("primary_location") or {}).get("source") or {}).get("id"))


def all_works(flt, select, key):
    """Every work matching flt except those from IGNORED_SOURCES, using cursor paging
    (needs an API key past the first page).

    include_xpac adds works from repositories that OpenAlex leaves out of its lists
    by default, although the author record counts their citations.
    """
    out, cursor = [], "*"
    while cursor:
        res = get("works", {"filter": flt, "per_page": 200, "cursor": cursor, "select": select,
                            "include_xpac": "true"}, key)
        out += [w for w in res["results"] if source_id(w) not in IGNORED_SOURCES]
        cursor = res["meta"].get("next_cursor") if res["results"] else None
    return out


def complete_authors(w, key):
    """Lists stop at 100 authors; the single record has them all."""
    if len(w["authorships"]) >= 100:
        w["authorships"] = get(f"works/{short_id(w['id'])}", {"select": "authorships"}, key)["authorships"]


PARTICLES = {"de", "van", "der", "von", "den", "dos", "da"}


def short_labels(works):
    """Work ID -> "Surname Year" of the first author; a, b, c ... where several works share a label."""
    labels = {}
    for w in works:
        names = [(x.get("author") or {}).get("display_name") or "" for x in w["authorships"][:1]]
        parts = (names[0] if names else "").split() or ["Unknown"]
        i = len(parts) - 1
        while i > 1 and parts[i - 1].lower() in PARTICLES:
            i -= 1
        labels[w["id"]] = f"{' '.join(parts[i:])} {w['publication_year']}"
    total, seen = Counter(labels.values()), Counter()
    for wid, label in labels.items():
        if total[label] > 1:
            n, suffix = seen[label], ""
            seen[label] += 1
            while n >= 0:
                suffix = chr(97 + n % 26) + suffix
                n = n // 26 - 1
            labels[wid] = label + suffix
    return labels


def detailed_rows(works, me):
    """One row per work for both pages: what the tables show plus what the filters need."""
    rows = []
    works = sorted(works, key=lambda w: w.get("cited_by_count") or 0, reverse=True)
    labels = short_labels(works)
    for w in works:
        src = (w.get("primary_location") or {}).get("source") or {}
        own = [x for x in w["authorships"] if (x.get("author") or {}).get("id") == me]
        years = {c["year"]: c["cited_by_count"] for c in w.get("counts_by_year") or [] if c["cited_by_count"]}
        cited = w.get("cited_by_count") or 0
        rows.append(dict(
            work_row(w, {me}),
            label=labels[w["id"]],
            position=author_position(w, me),
            per_year=round(per_year(w), 2) if w.get("publication_date") else None,
            affiliations=sorted({i["display_name"] for x in own for i in x.get("institutions") or []}),
            journal=src.get("type") == "journal" or w["id"] in VENUE_FIX,
            ar=is_article(w),
            themes=sorted({t for t in (theme_of(kw["display_name"]) for kw in w.get("keywords") or []) if t}),
            top10=bool((w.get("citation_normalized_percentile") or {}).get("is_in_top_10_percent")),
            by_year=years,
            before=max(0, cited - sum(years.values())),  # older than OpenAlex's yearly counts
        ))
    return rows


def added_rows(added, works, name):
    """Rows for the works in additions.json, which OpenAlex does not have. A work is
    left out as soon as the record lists one with the same title. "group" names the
    entry in "authors" that stands for the author, when the byline names only a group."""
    squash = lambda t: re.sub(r"[\W_]", "", t.lower())
    listed, themes = {squash(w["title"]) for w in works}, {t for t, _ in THEMES}
    rows = []
    for w in added:
        if squash(w["title"]) in listed:
            continue
        me = w.get("group", name)
        if me not in w["authors"] or not set(w["themes"]) <= themes:
            sys.exit(f"additions.json: check the authors and themes of {w['title']!r}")
        i = w["authors"].index(me)
        rows.append({
            "title": w["title"], "year": int(w["date"][:4]), "date": w["date"], "venue": w["venue"],
            "type": w["type"], "fwci": None, "cited_by": None, "doi": w.get("doi", ""), "id": w["link"],
            "authors": [{"name": a, "me": a == me} for a in w["authors"]],
            "position": "co" if "group" in w else "first" if i == 0 else "last" if i == len(w["authors"]) - 1 else "co",
            "per_year": None, "affiliations": w["affiliations"], "journal": False,
            "ar": w["type"] in ("article", "review"), "themes": w["themes"], "top10": False,
        })
    return rows


def initials(name):
    """"Ann-Kathrin M. Gerber" -> "Gerber, A.-K. M.", as APA prints it."""
    parts = name.split()
    i = len(parts) - 1
    while i > 1 and parts[i - 1].lower() in PARTICLES:
        i -= 1
    given = " ".join("-".join(p[0].upper() + "." for p in part.split("-") if p) for part in parts[:i])
    return f"{' '.join(parts[i:])}, {given}" if given else " ".join(parts[i:])


def with_new_works(listed, works, me):
    """The list for selection.html: selection.json, made by the CV repository, plus
    journal articles and Zenodo works that OpenAlex has and that list does not know."""
    squash = lambda t: re.sub(r"[\W_]", "", t.lower())
    known, titles = set(listed["known"]), {squash(w["title"]) for w in listed["works"]}
    keys = {title: key for key, title in listed["themes"].items()}
    new = []
    for w in works:
        wid, doi = short_id(w["id"]), (w.get("doi") or "").replace("https://doi.org/", "").lower()
        src = (w.get("primary_location") or {}).get("source") or {}
        zenodo = src.get("id") in NOT_ARTICLE_SOURCES
        if not (zenodo or (is_article(w) and src.get("type") == "journal" and doi)):
            continue
        title = re.sub(r"<[^>]+>", "", w.get("title") or "")
        if wid in known or doi in known or squash(title) in titles:
            continue
        b = w.get("biblio") or {}
        names = [initials((x.get("author") or {}).get("display_name") or "Unknown") for x in w["authorships"]]
        if len(names) > 20:
            names = names[:19] + ["… " + names[-1]]
        elif len(names) > 1:
            names[-1] = "& " + names[-1]
        first, last = b.get("first_page"), b.get("last_page")
        new.append({
            "key": wid, "id": wid, "fresh": True, "year": w["publication_year"], "date": w.get("publication_date") or "",
            "kind": "open" if zenodo else "article", "lead": author_position(w, me) != "co",
            "themes": sorted({keys[t] for t in (theme_of(kw["display_name"]) for kw in w.get("keywords") or []) if t in keys}),
            "authors": ", ".join(names), "title": title, "source": clean_venue(src.get("display_name")),
            "volume": (b.get("volume") or "") + (f"({b['issue']})" if b.get("issue") else ""),
            "pages": f"{first}–{last}" if first and last and first != last else first or "",
            "link": f"https://doi.org/{doi}" if doi else w["id"],
        })
    # the page needs no "known"
    return {"latest": listed["latest"], "themes": listed["themes"],
            "works": sorted(new + listed["works"], key=lambda w: (-w["year"], w["authors"].lower()))}


def with_shared(page, source):
    """Fill "use:NAME" in page with the part of source marked "shared:NAME" ... "end:NAME"."""
    def part(m):
        found = re.search(rf"(?:<!--|/\*)shared:{m[1]}(?:-->|\*/)(.*?)(?:<!--|/\*)end:{m[1]}(?:-->|\*/)", source, re.S)
        if not found:
            sys.exit(f"index.html has no shared part named {m[1]}")
        return found[1]
    return re.sub(r"(?:<!--|/\*)use:(\w+)(?:-->|\*/)", part, page)


def write_page(path, html, data):
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    with open(path, "w", encoding="utf-8") as f:
        f.write(html.replace("/*DATA*/", blob, 1))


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

    # 2. Tables: last 12 months (publication types only, without
    #    preprints and Zenodo items)
    since = (today - dt.timedelta(days=365)).isoformat()
    theme_since = (today - dt.timedelta(days=round(THEME_MONTHS * 365 / 12))).isoformat()
    period = all_works(f"{wf},from_publication_date:{min(since, theme_since)}", SEL + ",authorships,keywords", k)
    recent = [w for w in period if (w.get("publication_date") or "") >= since]
    recent.sort(key=lambda w: w.get("publication_date") or "", reverse=True)

    def is_os(w):
        return w.get("type") == "preprint" or source_id(w) in OPEN_SCIENCE_SOURCES

    latest = [w for w in recent if not is_os(w) and w.get("type") in PUB_TYPES.split("|")]

    # 3. FWCI and citation percentile per work, by field (two box plots on the detailed page).
    #    Only articles and reviews at least two years old, so citations have had time to accrue.
    try:
        cutoff = today.replace(year=today.year - 2).isoformat()
    except ValueError:  # 29 February
        cutoff = (today - dt.timedelta(days=730)).isoformat()
    pool = all_works(f"{wf},type:{'|'.join(TOP_TYPES)},to_publication_date:{cutoff}", "id,type,fwci,citation_normalized_percentile,primary_topic,primary_location", k)
    pool = [w for w in pool if is_article(w)]
    byf = {}
    for w in pool:
        if w.get("fwci") is None:
            continue
        f = (((w.get("primary_topic") or {}).get("field")) or {}).get("display_name") or "No field"
        pct = (w.get("citation_normalized_percentile") or {}).get("value")
        byf.setdefault(f, []).append((w["fwci"], pct))
    big = [f for f, v in sorted(byf.items(), key=lambda x: -len(x[1])) if len(v) >= MIN_FIELD_WORKS][:4]
    groups = [("All papers", [x for v in byf.values() for x in v])] + [(f, byf[f]) for f in big]
    dist = [{"name": n, "fwci": [x[0] for x in v], "pct": [x[1] for x in v]} for n, v in groups]

    # 4. Most cited papers: articles and reviews among the 10% most cited of
    #    their subfield, year and type. All of them are listed; the page orders
    #    them by date, citations per year, citations or FWCI. Covers everything
    #    from the first article or review up to the cutoff.
    eligible = all_works(f"{wf},type:{'|'.join(TOP_TYPES)},to_publication_date:{cutoff}",
                         SEL + ",authorships,citation_normalized_percentile,primary_topic", k)
    eligible = [w for w in eligible if is_article(w)]
    top_since = min((w["publication_date"] for w in eligible), default=cutoff)
    top10pct = [w for w in eligible if (w.get("citation_normalized_percentile") or {}).get("is_in_top_10_percent")]
    top10pct.sort(key=lambda w: w["publication_date"], reverse=True)
    peers = {}  # (subfield, year, type) -> number of works worldwide; each paper is compared with these
    for w in top10pct:
        complete_authors(w, k)
        sub = ((w.get("primary_topic") or {}).get("subfield") or {}).get("id")
        group = (short_id(sub or ""), w.get("publication_year"), w.get("type"))
        if sub and group not in peers:
            res = get("works", {"filter": f"primary_topic.subfield.id:{group[0]},publication_year:{group[1]},type:{group[2]}",
                                "per_page": 1, "select": "id"}, k)
            peers[group] = res["meta"]["count"]
        w["_peers"] = peers.get(group)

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
        "dist_cutoff": cutoff,
    }

    # 6. Both pages: every work in the record. Those in OPEN_SCIENCE_SOURCES are
    #    listed under Open Science only, preprints there and among the publications.
    everything = all_works(wf, SEL + ",authorships,citation_normalized_percentile,keywords,counts_by_year,biblio", k)
    for w in everything:
        complete_authors(w, k)
    data["open_science"] = [work_row(w, me_ids) for w in everything if is_os(w)]
    works = detailed_rows([w for w in everything if source_id(w) not in OPEN_SCIENCE_SOURCES], rec["id"])
    # Both pages count works and citations from this list, so that their totals agree
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "additions.json"), encoding="utf-8") as f:
        added = added_rows(json.load(f), works, rec["display_name"])
    data["totals"].update(works=len(works) + len(added), citations=sum(w["cited_by"] or 0 for w in works))
    per_year_works = Counter(w["year"] for w in works + added)
    for y in by_year:
        y["works"] = per_year_works[y["year"]]
    # The profile page lists all publications with filters, but needs no yearly citation counts
    data["works"] = [{k: v for k, v in w.items() if k not in ("by_year", "before", "label")} for w in works] + added
    data["added"] = len(added)
    detailed = {**{x: data[x] for x in ("generated", "author_id", "orcid", "name", "institution")},
                "counts_from": min((y for w in works for y in w["by_year"]), default=today.year), "dist_cutoff": cutoff, "dist": dist,
                "top10pct": [dict(work_row(w, me_ids), role=author_role(w, rec["id"]), per_year=round(per_year(w), 2),
                                  subfield=subfield_label(w), peers=w["_peers"]) for w in top10pct],
                "top_since": top_since, "works": works}

    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "index.html"), encoding="utf-8") as f:
        profile = f.read()
    with open(os.path.join(here, "detailed.html"), encoding="utf-8") as f:
        detail = with_shared(f.read(), profile)
    write_page(os.path.join(a.out, "profile.html"), profile, data)
    write_page(os.path.join(a.out, "detailed-analysis.html"), detail, detailed)
    # 7. The page where papers for the short CV are ticked
    with open(os.path.join(here, "selection.json"), encoding="utf-8") as f:
        choice = with_new_works(json.load(f), everything, rec["id"])
    os.makedirs(os.path.join(a.out, "selection"), exist_ok=True)
    with open(os.path.join(a.out, "selection", "selection.json"), "w", encoding="utf-8") as f:
        json.dump(choice, f, ensure_ascii=False)
    shutil.copytree(os.path.join(here, "cv"), os.path.join(a.out, "cv"), dirs_exist_ok=True)
    # links from before the CVs were renamed keep working
    for old, new in (("cv-short", "msimon-cv-short-public"), ("cv-full", "msimon-cv-long-public")):
        shutil.copy(os.path.join(here, "cv", f"{new}.pdf"), os.path.join(a.out, "cv", f"{old}.pdf"))
    shutil.copy(os.path.join(here, "selection.html"), os.path.join(a.out, "selection", "index.html"))
    print(f"Wrote data.json, profile.html, detailed-analysis.html and selection/ to {a.out}")
    t = data["totals"]
    print(f"{aid} · {t['works']} works · {t['citations']} citations · h={t['h_index']} · i10={t['i10_index']}")


if __name__ == "__main__":
    main()
