"""Validate a Storyline spec: JSON Schema + cross-reference QA rules from docs/principles.md.

Usage: python check.py <spec.json> [--schema docs/spec/storyline.schema.json]
Exit code 1 if any rule fails. Warnings do not fail.
"""
import argparse, functools, graphlib, json, math, re, sys, pathlib
from decimal import Decimal

ap = argparse.ArgumentParser()
ap.add_argument("spec")
_here = pathlib.Path(__file__).resolve().parent
_candidates = [_here / "storyline.schema.json"] + [p / "docs/spec/storyline.schema.json" for p in _here.parents]
ap.add_argument("--schema", default=str(next((c for c in _candidates if c.exists()), _candidates[0])),
                help="defaults to storyline.schema.json next to this script (skill build) or docs/spec/ in the repo")
a = ap.parse_args()
spec = json.load(open(a.spec))
results = []
def out(rule, status, detail, slide=None):
    results.append((rule, status, slide, detail))

def failures(e):
    """The lines for one schema error, each with the path and the reason. For a body, jsonschema says only that none of the
    forms fits, so these are the failures of the form that has the `kind` of the body."""
    at = "/".join(map(str, e.absolute_path))
    if e.validator == "oneOf" and at.endswith("body") and isinstance(e.instance, dict):
        kind, kinds = e.instance.get("kind"), [form["$ref"].split("/body_")[1] for form in e.validator_value]
        return ([line for c in e.context if kinds[c.schema_path[0]] == kind for line in failures(c)]
                or [f"{at}/kind: {kind!r} is not one of {kinds}"])
    text = " or ".join(c.message for c in e.context) if e.validator == "anyOf" else e.message
    return [f"{at}: {text if len(text) <= 160 else text[:75] + ' ... ' + text[-80:]}"]  # the reason comes after the value

# 1. schema
try:
    import jsonschema
    v = jsonschema.Draft202012Validator(json.load(open(a.schema)))
    errs = [line for e in sorted(v.iter_errors(spec), key=lambda e: list(e.path)) for line in failures(e)]
    for line in errs:
        print(f"[FAIL] schema  {line}")
    if errs:  # the other checks read the fields of a valid spec
        print(f"\n{len(errs)} fail; correct these first, because the other checks need a spec that fits the schema")
        sys.exit(1)
    out("schema", "pass", "valid")
except ImportError:
    out("schema", "warn", "jsonschema not installed; schema not checked")

slides = {s["id"]: s for s in spec["slides"]}
dps = {d["id"]: d for d in spec.get("data_points", [])}
srcs = {s["id"]: s for s in spec.get("sources", [])}
content = [s for s in spec["slides"] if s["role"] == "content"]

def points(o):
    """Yield every point object inside a body/layout."""
    if isinstance(o, dict):
        if "data_ref" in o or "placeholder" in o:
            if set(o) <= {"data_ref", "placeholder", "label"}:
                yield o
        for v in o.values():
            yield from points(v)
    elif isinstance(o, list):
        for v in o:
            yield from points(v)

def collect_labels(o):
    """Headers, labels, ids and codes of body elements (callout targets)."""
    out = []
    if isinstance(o, dict):
        for k in ("header", "label", "id", "code"):
            if isinstance(o.get(k), str):
                out.append(o[k])
        for v in o.values():
            out += collect_labels(v)
    elif isinstance(o, list):
        for v in o:
            out += collect_labels(v)
    return out


def collect_data_refs(o):
    if isinstance(o, dict):
        return ([o["data_ref"]] if "data_ref" in o else []) + [r for v in o.values() for r in collect_data_refs(v)]
    if isinstance(o, list):
        return [r for v in o for r in collect_data_refs(v)]
    return []


SKIP_KEYS = {"id", "kind", "chart_type", "style", "status", "role", "archetype", "message_type", "variant",
             "data_ref", "data_refs", "section_id", "backup_of", "parent_id", "sort", "value_format", "table_type",
             "focus_quadrant", "rationale", "data_requirements", "sticker", "shape", "prefix", "rating", "x", "y", "size"}


def drawable(ch, s, sid):
    """Refuse what a chart type cannot show: the renderer leaves it out, or draws a number that is not in the data."""
    ct, many, bench = ch.get("chart_type"), len(ch["series"]) > 1, ch.get("benchmark")
    used, places, sizes, limit = ([dps.get(p.get("data_ref")) for p in points(o)]
                                  for o in (ch["series"], ch["series"][:2], ch["series"][2:3], bench))
    if ct in ("line", "stacked_area", "cost_curve") and not all(used) and any(used + limit):
        out("D5", "fail", f"a {ct} chart has no mark for a value that is not known, so it would draw a value that is not in the data; "
            "use columns or a table until every value is known", sid)
    ranges = [d["id"] for d in used + limit if d and d.get("value_high") is not None]
    if ranges:
        out("D5", "fail", f"a chart shows only the low end of a range ({', '.join(ranges)}); give the two ends as two series, or use a table", sid)
    if any(d and d["value"] < 0 for d in used):
        if ct == "stacked_area":
            out("schema+", "fail", "a stacked area cannot show a value below zero; use stacked_column", sid)
        elif ch.get("growth") and ct != "line":
            out("schema+", "fail", "columns with growth cannot show a value below zero; leave growth out", sid)
    if ct == "scatter" and any(d and d["value"] <= 0 for d in sizes):
        out("schema+", "fail", "the size of a bubble must be above zero, because PowerPoint leaves out any other bubble and its name; "
            "leave the sizes out, or use a table", sid)
    if ct == "scatter" and ch.get("trendline") and s.get("status") != "ghost" and not all(places):
        out("D5", "warn", "the position of a point is not known, so the chart has no trend line; find its value, or leave trendline out", sid)
    if "total" in ch:
        out("schema+", "fail", "a chart does not draw 'total'; add the total as a category, or put it in the sidebar", sid)
    if not bench:
        return
    if ct in ("stacked_100", "waterfall", "scatter", "stacked_area") or many and ct in ("bar", "survey_bar", "line"):
        out("schema+", "fail", f"a {ct} chart{' with several series' if many else ''} cannot show a benchmark; "
            f"{'give it as its own series' if ct == 'line' else 'state it in the text, or use a column chart or a bar chart with one series'}", sid)
    elif ch.get("gap"):
        out("schema+", "fail", "gap and benchmark need the same room on the chart; keep one", sid)
    elif ct not in ("bar", "survey_bar") and s.get("status") != "ghost" and not all(limit):
        out("D5", "warn", "the benchmark is not known, so the chart has no line for it; find its value, or leave it out", sid)


def growth_and_forecast(ch, s, body, lm, sid):
    """body.growth: the rate follows from the chart's own values. body.forecast_from: actual and forecast stay apart."""
    ct, cats, many = ch.get("chart_type"), ch["categories"], len(ch["series"]) > 1
    ff = ch.get("forecast_from")
    if ff is not None:
        if ct not in ("column", "stacked_column", "stacked_100", "line"):
            out("schema+", "fail", f"forecast_from is not drawn on a {ct} chart; use column, stacked_column, stacked_100 or line", sid)
        elif ff not in cats[1:]:
            out("schema+", "fail", f"forecast_from '{ff}' must be a category after the first one: the chart needs at least one actual period", sid)
        elif ct == "line" and ch.get("benchmark"):
            out("schema+", "fail", "a line chart draws either forecast_from or a benchmark line; give the benchmark as its own series", sid)
    elif ct in ("column", "stacked_column", "stacked_100", "line") and len(cats) > 2:
        ahead = [bool(re.search(r"(?:\d\s?[EFP]|\b(?:forecast|projected|projection|estimate))$", str(c_).strip(), re.I)) for c_ in cats]
        if any(ahead) and not ahead[0] and ahead == sorted(ahead):
            out("A-06", "warn", f"'{cats[ahead.index(True)]}' reads like a forecast; set forecast_from so actual and forecast look different", sid)
    gr = ch.get("growth") or []
    if not gr:
        return
    arrows = [g for g in gr if not g.get("series")]
    if not (ct == "line" or ct == "stacked_column" and many or ct == "column" and not many):
        out("schema+", "fail", "growth needs a single-series column, a stacked_column or a line chart", sid)
        return
    for key in ("benchmark", "marks", "outline", "gap", "focus"):
        if ch.get(key) and (ct != "line" or key == "benchmark"):
            out("schema+", "fail", f"growth and {key} need the same room on the chart; keep one", sid)
    names = [x["name"] for x in ch["series"]]
    vals = {x["name"]: [(dps.get(p.get("data_ref")) or {}).get("value") for p in x["points"]] for x in ch["series"]}
    if any(len(v) != len(cats) for v in vals.values()):
        return  # reported above
    if ct == "line" and many and arrows:
        out("schema+", "fail", "growth on a line chart with several lines needs 'series': the rate stands beside its line", sid)
        return
    if ct == "column" and len(arrows) < len(gr):
        out("schema+", "fail", "growth on a single-series column chart takes no 'series'", sid)
    beside = [g for g in gr if g.get("series") or ct == "line"]
    if len({(g["from"], g["to"], g.get("basis", "annual")) for g in beside}) > 1:
        out("schema+", "fail", "the growth rates beside the layers or lines share one header, so they need the same from, to and basis", sid)
    if len({g.get("series") for g in beside}) < len(beside):
        out("schema+", "fail", "one growth rate per layer or line", sid)
    spans = []
    for g in gr:
        where, nm = f"growth {g['from']} to {g['to']}", g.get("series")
        if nm and nm not in names:
            out("schema+", "fail", f"{where}: '{nm}' is not a series of the chart", sid)
            continue
        if g["from"] not in cats or g["to"] not in cats or cats.index(g["from"]) >= cats.index(g["to"]):
            out("schema+", "fail", f"{where}: both must be categories, 'from' before 'to'", sid)
            continue
        i, j = cats.index(g["from"]), cats.index(g["to"])
        if not nm and ct != "line":
            spans.append((i, j))
        if any(pn.get("delta") == g["point"] for pn in (body or {}).get("panels", [])):
            out("B-05", "fail", "the panel's delta repeats the growth drawn on the chart; drop the delta", sid)
        n = None
        if g.get("basis", "annual") == "annual":
            ya, yb = (re.search(r"(?:19|20)\d\d", str(g[k])) for k in ("from", "to"))
            n = int(yb.group(0)) - int(ya.group(0)) if ya and yb else 0
            if n < 2:
                out("D5", "fail", f"{where}: growth a year needs two categories with years at least 2 apart; use basis 'total' for the whole change", sid)
                continue
        d = dps.get(g["point"].get("data_ref"))
        if not d:
            continue
        rows = [vals[nm]] if nm else list(vals.values())
        a, b = ([r[k] for r in rows] for k in (i, j))
        if None in a or None in b:
            continue
        a, b = sum(a), sum(b)
        if d.get("unit") != "%":
            out("D5", "fail", f"{where}: the rate is a data point in % (0.17 = 17%), not {d.get('unit')}", sid)
        elif a <= 0 or b <= 0:
            out("D5", "fail", f"{where}: no growth rate from or to a value of zero or less; show the change instead", sid)
        else:
            want = (b / a) ** (1 / n) - 1 if n else b / a - 1
            if abs(want - d["value"]) > 0.005:
                out("D5", "fail", f"{where}: the chart's values give {want * 100:.1f}%{' a year' if n else ''}, {d['id']} says {d['value'] * 100:.1f}%", sid)
    spans.sort()
    if len(spans) > 2 or any(b_[0] < a_[1] for a_, b_ in zip(spans, spans[1:])):
        out("schema+", "fail", "at most two growth arrows, one after the other (before and after a change)", sid)
    hl = ch.get("highlight") or []
    on = [g for g in gr if g.get("highlight")]
    said = {n_.get("data_ref") for n_ in lm.get("numbers") or []} - {None}
    if any(g.get("series") or ct == "line" for g in on):
        out("A-02", "fail", "a rate beside a layer or line takes its colour; highlight the series instead", sid)
    elif on:
        if len(on) > 1 or hl:
            out("A-02", "fail", "one accent: highlight one growth arrow and no bar or layer, or the bar and no arrow", sid)
        if any(g["point"].get("data_ref") and g["point"]["data_ref"] not in said for g in on):
            out("A-02", "fail", "a highlighted growth arrow must carry a number of the title (lead_message.numbers)", sid)
    elif not hl and arrows and ct != "line" and said & {g["point"].get("data_ref") for g in arrows}:
        out("A-02", "warn", "the title's number is on a growth arrow; set highlight: true on that arrow", sid)
    if arrows and ct == "column" and hl and cats[-1] not in hl:
        out("A-02", "fail", "with a growth arrow only the last bar can be highlighted: the arrow needs the room above the others", sid)


def slide_chars(slide):
    """Approximate characters a reader sees on the slide (A-12). Each shown value counts 5."""
    total = 0
    def walk(o, key=None):
        nonlocal total
        if key in SKIP_KEYS:
            if key == "data_ref":
                total += 5
            return
        if isinstance(o, str):
            total += len(o)
        elif isinstance(o, dict):
            if o.get("placeholder") is True:
                total += 1
            for k, v in o.items():
                walk(v, k)
        elif isinstance(o, list):
            for v in o:
                walk(v, key)
    walk({k: v for k, v in slide.items() if k not in ("data_requirements", "rationale")})
    return total


def count_elements(body):
    k = body.get("kind")
    return {"framework": lambda: len(body["items"]), "process": lambda: len(body["steps"]),
            "levers": lambda: len(body["items"]), "panels": lambda: len(body["panels"]),
            "kpi": lambda: len(body["items"]), "text": lambda: len(body.get("columns") or body.get("bullets") or body.get("quotes") or []),
            # waterfall: start and end bars are totals, the steps in between are the elements
            "chart": lambda: len(body["categories"]) - 2 if body.get("chart_type") == "waterfall" else len(body["categories"]),
            "tree": lambda: len(body["root"].get("children", []))}.get(k, lambda: None)()

# 1b. ids must be unique within each list
for key in ("slides", "data_points", "sources", "sections"):
    seen = set()
    for item in spec.get(key, []):
        if item["id"] in seen:
            out("ids", "fail", f"duplicate id '{item['id']}' in {key}")
        seen.add(item["id"])

def device(s):
    """Which conclusion device a slide uses (A-12): sidebar, callout, bar, line or none."""
    if (s.get("layout") or {}).get("variant") == "takeaway_sidebar":
        return "sidebar"
    if s.get("callout"):
        return "callout"
    if s.get("so_what"):
        return s.get("so_what_style", "bar")
    return "none"

# 1c. navigation slides: section dividers and agenda trackers point at real sections
sec_ids = {sc["id"] for sc in spec.get("sections", [])}
for s in spec["slides"]:
    if s["role"] == "section_divider" and s.get("section_id") not in sec_ids:
        out("S3", "fail", f"section divider needs an existing section_id (got {s.get('section_id')})", s["id"])
    if s["role"] == "agenda_tracker":
        if s.get("section_id") and s["section_id"] not in sec_ids:
            out("S3", "fail", f"agenda tracker section_id {s['section_id']} does not exist", s["id"])
        if not sec_ids:
            out("S3", "warn", "agenda tracker in a deck without sections", s["id"])
nav = [s for s in spec["slides"] if s["role"] in ("section_divider", "agenda_tracker")]
n_content = sum(1 for s in spec["slides"] if s["role"] == "content")
if nav and n_content < 10:
    out("S3", "warn", f"navigation slides in a deck with {n_content} content slides; under 10, the exec summary is the contents")
if {s["role"] for s in nav} == {"section_divider", "agenda_tracker"}:
    out("S3", "warn", "section dividers and agenda trackers mixed; use one navigation style for the whole deck")

# S3: one contents page in a row is enough (exec summary or agenda, then the section tracker)
for a_, b_ in zip(spec["slides"], spec["slides"][1:]):
    if a_["role"] == "agenda_tracker" and not a_.get("section_id") and b_["role"] in ("agenda_tracker", "section_divider") and b_.get("section_id"):
        out("S3", "warn", f"full agenda {a_['id']} is followed straight by the section tracker {b_['id']}; drop the full agenda "
            "(the exec summary already lists the sections) or let it open section 1", a_["id"])
# R9: the appendix opens with its own divider
_back = [k for k, s in enumerate(spec["slides"]) if s["role"] == "backup"]
if _back and (nav or spec["mode"] == "deck_deep"):
    if not any(s["role"] == "appendix_divider" for s in spec["slides"][:_back[0]]):
        out("L-03", "warn", "backup slides start without an appendix_divider; long decks open the appendix with its own divider (R9)")
# A-09: titles read as one story but not one template (0 of 2,001 reference titles use ", so"; 55% are one clause)
_titles = [(s["id"], s["lead_message"]["text"]) for s in content]
_FORMS = {", so": r",\s+so\b", "colon": r":", "dash": r"\s[—–-]\s", ", and": r",\s+and\b", ", but": r",\s+but\b|\bhowever\b",
          ", while": r"\bwhile\b|\bwhereas\b", ", with": r",\s+with\b", ", which": r",\s+which\b"}
def _form(txt):
    return next((k for k, p in _FORMS.items() if re.search(p, txt, re.I)), "one clause" if "," not in txt else "other")
if len(_titles) >= 8:
    from collections import Counter as _C
    forms = [_form(x) for _, x in _titles]
    for f, n in _C(forms).items():
        lim = 0.1 if f == ", so" else 0.25
        if f not in ("one clause", "other") and n / len(forms) > lim:
            extra = '; none of 2,001 reference titles use ", so"' if f == ", so" else ""
            out("A-09", "warn", f"{n} of {len(forms)} titles use the '{f}' form; vary the sentence shape (reference decks: 55% one clause, "
                f"13% colon, under 6% each for dash, and, but{extra})")
    for (i1, _), f1, f2, f3 in zip(_titles[2:], forms, forms[1:], forms[2:]):
        if f1 == f2 == f3 and f1 not in ("one clause", "other"):
            out("A-09", "warn", f"three titles in a row use the '{f1}' form", i1)
# CC / OC / IO: cost curve, org chart, initiative one-pager
_tpls = {}
for s in content:
    b = s.get("body") or {}
    if s.get("status") == "ghost":
        continue
    if b.get("kind") == "cost_curve":
        labels = [it["label"] for it in b["items"]]
        groups = {it.get("group") for it in b["items"] if it.get("group")}
        if len(groups) > 4:
            out("CC-02", "warn", f"{len(groups)} colour groups; keep 4 or fewer so the legend reads", s["id"])
        if groups and any(not it.get("group") for it in b["items"]):
            out("CC-02", "warn", "some bars have a group and some do not; give every bar a group or none", s["id"])
        br = b.get("bracket") or {}
        for k in ("from", "to"):
            if br and br.get(k) not in labels:
                out("CC-03", "fail", f"bracket {k} '{br.get(k)}' is not a bar label", s["id"])
        for hl_ in b.get("highlight", []):
            if hl_ not in labels:
                out("A-02", "fail", f"highlight '{hl_}' is not a bar label", s["id"])
        if len(b["items"]) > 15:
            out("CC-02", "warn", f"{len(b['items'])} bars; label groups rather than every bar, or merge small measures", s["id"])
    if b.get("kind") == "org":
        ids = {n["id"] for n in b["nodes"]}
        par = {n["id"]: n.get("parent") for n in b["nodes"]}
        for n in b["nodes"]:
            if n.get("parent") and n["parent"] not in ids:
                out("OC-01", "fail", f"org node {n['id']} has unknown parent {n['parent']}", s["id"])
            seen, cur = set(), n["id"]
            while cur in par and par[cur]:
                if cur in seen:
                    out("OC-01", "fail", f"org chart has a cycle through {n['id']}", s["id"]); break
                seen.add(cur); cur = par[cur]
            if len(n["label"].split()) > 6:
                out("OC-02", "warn", f"box '{n['label'][:30]}' has more than 6 words; put the detail in roles", s["id"])
        lev = {}
        def _d(i, k=0):
            return k if not par.get(i) or par[i] not in ids or k > 20 else _d(par[i], k + 1)
        for i in ids:
            lev[_d(i)] = lev.get(_d(i), 0) + 1
        if max(lev.values()) > 6:
            out("OC-01", "warn", f"{max(lev.values())} boxes on one level; group them or show one with a count", s["id"])
        for r in b.get("roles", []) + [{"node": x["attach"]} for x in b.get("side", [])]:
            if r["node"] not in ids:
                out("OC-01", "fail", f"roles or side entry points at unknown node {r['node']}", s["id"])
    if b.get("kind") == "map":
        _here_ = pathlib.Path(__file__).resolve().parent
        _gp = next((q / "geo" / f"{b['geo']}.json" for q in (_here_ / "renderer", *[pp / "renderer" for pp in _here_.parents]) if (q / "geo" / f"{b['geo']}.json").exists()), None)
        codes_ = set(json.load(open(_gp))["regions"]) if _gp else None
        used = [r["code"] for r in b.get("regions", [])] + [cc for g in b.get("groups", []) for cc in g["codes"]] + [cl["code"] for cl in b.get("callouts", [])]
        if codes_ is not None:
            bad = sorted({cc for cc in used if cc not in codes_})
            if bad:
                out("MP-01", "fail", f"region codes not on the {b['geo']} map: {', '.join(bad[:8])} (world uses ISO 3166 alpha-3, the US map USPS codes)", s["id"])
        br = b.get("breaks")
        if br and any(b2 <= b1 for b1, b2 in zip(br, br[1:])):
            out("MP-02", "fail", "breaks must ascend", s["id"])
        if b["style"] in ("choropleth", "bubble") and not b.get("regions"):
            out("MP-02", "fail", f"{b['style']} map without regions and values", s["id"])
        if b["style"] == "highlight" and not b.get("groups"):
            out("MP-03", "fail", "highlight map without groups", s["id"])
        if b["style"] == "bubble":
            units_ = {(dps.get((r.get("point") or {}).get("data_ref")) or {}).get("unit") for r in b.get("regions", []) if r.get("point")}
            if None in units_:  # an unknown value has no unit
                units_.remove(None)
                out("MP-04", "fail", "a bubble map has no mark for a value that is not known; use a choropleth or bars until every value is known", s["id"])
            if len(units_) > 1:
                out("MP-04", "fail", f"bubble values in different units ({', '.join(map(str, units_))})", s["id"])
            if any(((dps.get((r.get("point") or {}).get("data_ref")) or {}).get("value") or 0) < 0 for r in b.get("regions", [])):
                out("MP-04", "fail", "bubble map with a negative value; use a choropleth or bars", s["id"])
        if len(b.get("callouts", [])) > 6:
            out("MP-03", "warn", "more than 6 callouts crowd the map; keep the ones the title needs", s["id"])
    if b.get("kind") == "marimekko":
        for cl in b["columns"]:
            if len(cl["cells"]) != len(b["rows"]):
                out("MK-01", "fail", f"column '{cl['label']}' has {len(cl['cells'])} cells for {len(b['rows'])} rows", s["id"])
                continue
            vs = [(dps.get(p_.get("data_ref")) or {}).get("value") for p_ in cl["cells"]]
            if all(isinstance(v, (int, float)) for v in vs):
                tot = sum(vs) * (100 if all(abs(v) <= 1.5 for v in vs) else 1)
                if abs(tot - 100) > 1.5:
                    out("MK-01", "fail", f"cells of column '{cl['label']}' sum to {tot:.1f}%, not 100%", s["id"])
        labs_ = {cl["label"] for cl in b["columns"]}
        for hh in b.get("highlight", []):
            if hh["column"] not in labs_ or hh["row"] not in b["rows"]:
                out("MK-01", "fail", f"highlight {hh} names no cell", s["id"])
    if b.get("kind") == "donut":
        for it in b["items"]:
            v = (dps.get((it.get("point") or {}).get("data_ref")) or {}).get("value")
            if isinstance(v, (int, float)) and not 0 <= v <= 1:
                out("DN-01", "fail", f"donut '{it['label']}' value {v} is not a share between 0 and 100%", s["id"])
    if b.get("kind") == "landscape":
        names_ = {nm for sg in b["segments"] for nm in sg["items"]}
        for nm in b.get("marked", []) + ([b["us"]] if b.get("us") else []):
            if nm not in names_:
                out("LS-01", "fail", f"'{nm}' is marked but not in any segment", s["id"])
        if not 3 <= len(b["segments"]) <= 8:
            out("LS-01", "warn", f"{len(b['segments'])} segments; reference landscapes use 3–8 equal columns", s["id"])
    if b.get("kind") == "from_to":
        for r in b["rows"]:
            if not r["from"].strip() or not r["to"].strip():
                out("FT-01", "fail", "from–to row with an empty side; the two columns run parallel", s["id"])
    if b.get("kind") == "venn" and not (b.get("centre") or b.get("notes")):
        out("VN-01", "warn", "venn without a centre or notes; say what sits where the sets meet", s["id"])
    if b.get("kind") == "initiative":
        _tpls.setdefault(s.get("section_id"), {}).setdefault(b["template"], []).append(s["id"])
        lm_ = s.get("lead_message") or {}
        if not (lm_.get("prefix") or s.get("tree_node")):
            out("IO-01", "warn", "initiative one-pager without a code before the title ('1a:'); it ties the page to the overview", s["id"])
        need = {"actions_impact": ("rows",), "description_case": ("description", "case"), "pros_prereqs": ("pros", "prerequisites")}[b["template"]]
        for k in need:
            if not b.get(k):
                out("IO-03", "fail", f"template {b['template']} needs '{k}'", s["id"])
        if b["template"] == "actions_impact" and not b.get("impact"):
            out("IO-03", "warn", "actions_impact one-pager without an impact pill; pull the impact out of the text", s["id"])
for sec_, tp_ in _tpls.items():  # a series = the one-pagers of one section
    if len(tp_) > 1:
        out("IO-02", "warn", f"one-pagers in section {sec_} use different templates (" + ", ".join(f"{k}: {len(v)}" for k, v in tp_.items()) +
            "); a series reuses one template")
# A-12: implication boxes vary; the renderer rotates styles unless the spec fixes one
_imp = [((s.get("layout") or {}).get("sidebar") or {}).get("implication_style") for s in content
        if ((s.get("layout") or {}).get("sidebar") or {}).get("implication")]
_sb = [s for s in content if (s.get("layout") or {}).get("variant") == "takeaway_sidebar" and s.get("status") != "ghost"]
if len(_sb) >= 6 and len(_imp) > len(_sb) / 3:
    out("A-12", "warn", f"implication boxes on {len(_imp)} of {len(_sb)} sidebar slides; keep them for slides that lead to a decision "
        "(reference decks: about 1 in 30) and let the others end on plain bullets")
_fixed = [x for x in _imp if x]
if len(_fixed) >= 4 and len(set(_fixed)) == 1:
    out("A-12", "warn", f"all {len(_fixed)} implication boxes are fixed to '{_fixed[0]}'; leave implication_style out so the renderer varies them")
# A-13: no slide type dominates a long deck (reference decks: one type is at most 24% of pages at the median)
_STATE_A = re.compile(r"\b(?:base|today|now|current|before|stated|claimed)\b", re.I)
_STATE_B = re.compile(r"\b(?:stress|downside|after|target|corrected|actual|plan)\b", re.I)
_typed = [s.get("archetype") for s in spec["slides"] if s["role"] in ("content", "backup") and s.get("archetype")]
if len(_typed) >= 15:
    from collections import Counter as _C
    for a_, n in _C(_typed).most_common(1):
        if n / len(_typed) > 0.30:
            out("A-13", "warn", f"'{a_}' is {n} of {len(_typed)} slides; use the routing table to find a better fit for some (scatter, heatmap, framework, columns)")
# tables: 11% of pages in the reference decks, about a third in ours before this check
_tables = [s["id"] for s in spec["slides"] if s["role"] in ("content", "backup") and s.get("archetype") in
           ("comparison-table", "definition-table", "data-table", "harvey-ball-table")]
if len(_typed) >= 10 and len(_tables) / len(_typed) > 0.25:
    out("A-13", "warn", f"{len(_tables)} of {len(_typed)} slides are tables ({', '.join(map(str, _tables))}); a quarter at most. Redraw the ones whose "
        "title rests on numbers (archetypes.md, 'Before you pick a table')")
for s in spec["slides"]:  # a table of numbers that a chart would show
    b_ = s.get("body") or {}
    if s["role"] not in ("content", "backup") or b_.get("kind") != "table" or len(b_.get("rows", [])) < 2:
        continue
    cols_ = [c if isinstance(c, str) else c.get("header") or c.get("label") or "" for c in b_.get("columns", [])]
    grid = [[dps.get(((c.get("point") or {}) if isinstance(c, dict) else {}).get("data_ref")) for c in r["cells"]] for r in b_["rows"] if not r.get("benchmark")]
    if len(cols_) >= 4 and sum(bool(re.fullmatch(r"(?:FY)?(?:19|20)\d\d[EF]?", c.strip())) for c in cols_) >= 3:
        out("A-13", "warn", "a table with years across: if the title is about one row, chart that row (column or line) and keep the rest in the sidebar "
            "or the source workbook", s["id"])
        continue
    for j, k in ((j, k) for j in range(len(cols_)) for k in range(len(cols_)) if j != k and _STATE_A.search(cols_[j]) and _STATE_B.search(cols_[k])):
        same = [(r[j], r[k]) for r in grid if len(r) > max(j, k) and r[j] and r[k]]
        if len(same) >= 3 and len({p.get("unit") for pair in same for p in pair}) == 1:  # one measure, two states
            out("A-13", "warn", f"'{cols_[j]}' and '{cols_[k]}' are one measure in two states for {len(same)} rows: a dumbbell shows the gap", s["id"])
            break
_AMOUNT = re.compile(r"(\$?)(\d[\d,]*(?:\.\d+)?)\s?(%|x|K|M|B|pp)?(?![\w])")
# calculation strips: one under every second chart reads as a template; most estimates need one line
_strips = [s["id"] for s in spec["slides"] if s["role"] in ("content", "backup") and s.get("basis")]
if len(_typed) >= 8 and len(_strips) > max(2, 0.2 * len(_typed)):
    out("A-13", "warn", f"{len(_strips)} of {len(_typed)} slides carry a calculation strip ({', '.join(map(str, _strips))}); a fifth at most. Keep it where the "
        "title's number is built on the slide and show the other estimates with a 'basis_line'")
for s in spec["slides"]:
    if s.get("basis") and s.get("basis_line"):
        out("B-05", "fail", "basis strip and basis_line on one slide; keep one", s["id"])
    b_ = s.get("body") or {}
    if s.get("basis") and b_.get("chart_type") == "waterfall":
        drawn = set(collect_data_refs(b_))
        terms = {t["point"].get("data_ref") for t in s["basis"]["terms"]}
        if len(terms - drawn) <= 1:
            out("B-05", "warn", "the calculation strip repeats the steps of the waterfall above it; drop the strip", s["id"])
    if s.get("basis_line") and b_.get("chart_type") == "waterfall":
        bars_ = [abs(dps[p_["data_ref"]]["value"]) for p_ in b_["series"][0]["points"] if p_.get("data_ref") in dps]
        said = [(float(m.group(2).replace(",", "")), len(m.group(2).partition(".")[2])) for m in _AMOUNT.finditer(s["basis_line"]) if m.group(1)]
        again = [v for v, dec_ in said if any(abs(round(x, dec_) - v) < 1e-6 or abs(x - v) <= 0.5 * 10 ** -dec_ for x in bars_)]
        if len(again) >= 4 and len(again) >= 0.6 * len(said):
            out("B-05", "warn", "basis_line adds up the waterfall's own bars again; say only how a single bar was estimated, or leave it out", s["id"])
# statement pages: 1% of reference pages, mostly keynotes and vision decks
if _typed.count("statement") and (spec.get("meta") or {}).get("deck_type", "client_diagnostic") != "research_report" and spec["mode"] == "deck_deep":
    out("A-13", "warn", "statement page in an analytical deck; reference decks use them in keynotes and vision documents (1% of pages). "
        "Keep the point in an action title instead")

# 2. B-04: exec summary <-> content slides
es = spec["storyline"]["exec_summary"]
covered = {}
for item in es:
    sup = item.get("supports", [])
    if not sup:
        out("B-04", "fail", f"exec item {item['id']} has no supporting slide")
    for sid in sup:
        if sid not in slides:
            out("B-04", "fail", f"exec item {item['id']} points to missing slide {sid}")
        covered.setdefault(sid, []).append(item["id"])
for s in content:
    c = covered.get(s["id"], [])
    if len(c) != 1:
        out("B-04", "fail", f"content slide is listed under {len(c)} exec items (want exactly 1)", s["id"])
if spec["mode"] == "single_slide" and len(content) != 1:
    out("mode", "fail", f"single_slide mode needs exactly 1 content slide, has {len(content)}")

_SCALE_WORDS = {"thousand": 1e3, "k": 1e3, "million": 1e6, "mn": 1e6, "mm": 1e6, "m": 1e6,
                "billion": 1e9, "bn": 1e9, "b": 1e9, "trillion": 1e12, "tn": 1e12, "t": 1e12}
_UNIT_SCALE = {"$k": 1e3, "$K": 1e3, "$M": 1e6, "$B": 1e9, "$bn": 1e9, "$T": 1e12, "k": 1e3, "K": 1e3, "M": 1e6, "B": 1e9, "bn": 1e9,
               "$": 1, "x": 1, "%": 0.01, "pp": 0.01}  # of the number on the slide: 42, not 0.42, for 42%
_NUM = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?:[\s-]*(%|(?i:per\s*cent(?:age[\s-]+points?)?|pp(?:ts)?|thousand|million|billion|trillion|mn|mm|bn|tn|[kmbt])(?![A-Za-z\d]|&[A-Za-z])))?")  # not "12 M&A deals", "10 B2B firms"


def excerpt_numbers(text):
    """(figure, scale) for every figure in the text: (1.2, 1e9) for "1.2 billion", (42, 0.01) for "42%", and (42, 1) for "42"."""
    out = []
    for m in _NUM.finditer(text or ""):
        raw = float(m.group(1).replace(",", "") + (m.group(2) or ""))
        out.append((raw, _SCALE_WORDS.get(m.group(3).lower(), 0.01) if m.group(3) else 1))  # the words for percent are not in the table
    return out


def _cells(text):
    """The text with " | " between the cells of a row of a CSV file: "CO,31,286,0.8" has the cells 31 and 286. "31,286" alone and "$31,286" are one number."""
    number = r"\d{1,3}(?:,\d{3})+(?!\d)"
    def split(m):
        row = "," in re.sub(rf'"[^"]*"|(?<!\d){number}', "", m[0].rstrip(","))
        return re.sub(rf'("[^"]*"|{_MONEY}{number})|,', lambda c: c[1] or " | ", m[0]) if row else m[0]
    return re.sub(r'(?:"[^"]*"|[^\s"])+', split, text)


def _sign_of(m):
    """The sign of the number that _NUM or _TEXT_NUM found: "pp", "%", "x" (only from _TEXT_NUM), "$", or "" for none."""
    return ("pp" if re.search("pp|point", m[0], re.I) else "%" if re.search("%|cent", m[0], re.I) else "x" if m[0].endswith("x")
            else "$" if re.search(r"\$[\s\u2212-]*$", m.string[:m.start(1)]) else "")  # also "$-40"


def _scales_of(m):
    """The scales that this number can have. "From $96 to $120 million" and "$96-120M" have the scale of the 96 only after the 120."""
    by, after = excerpt_numbers(m.string[m.start(1):])[0][1], m.string[m.end():]
    end = re.match(r"\s?(?:to|(and|or)|[-\u2013])\s?[-\u2212]?(\$)?\s?[-\u2212]?(?=\d)", after, re.I)
    if end and end[1] and not end[2] and not re.search(r"\bbetween\W*$", m.string[:m.start(1)], re.I):
        end = None  # "$40 and 6 million users"
    return {by, excerpt_numbers(after[end.end():])[0][1]} if by == 1 and end and _sign_of(m) == "$" else {by}


def _in_line(number, line):
    """Is the title's number written in the basis_line or a sidebar bullet ('$3M' is met by '−$3.0M', '$2.99M' or '$3,000,000', not by '3.0%')?"""
    def read(text):
        """The unit, the amount, and half a unit of the last digit of each number."""
        for m in _NUM.finditer(text or ""):
            (raw, by), = excerpt_numbers(m[0])
            unit = _sign_of(m) or re.match(r"\s?x\b|\w*", text[m.end():])[0].strip()  # x, bps
            half = 0.5 * by * 10 ** (1 - len(m[2] or "."))
            if raw >= 1000 and not m[2] and not m[3]:  # "$30,000" is as exact as "$30K", but at most 5% apart
                digits = m[1].replace(",", "")
                half = min(0.5 * 10 ** min(len(digits) - len(digits.rstrip("0")), (len(digits) - 1) // 3 * 3), raw / 19)
            yield unit, raw * by, half
    unit, amount, room = next(read(number), ("", math.inf, 0))
    return any(u == unit and abs(a - amount) <= room * (1 + 1e-9) for u, a, _ in read(line))


_WORD = r"[\w&]|\.\w|[-\u2013](?!plus\b|\d[\d,.]*\s?[xkmKMBT]\b)\w"  # after the letter in "3 Midwest stores", "3 M&A deals", "6 K-8 schools"; not in "$3 M-plus", "$3 M-5 M"
_UNIT = r"(?i:per\s?cent(?:age[\s-]points?)?|thousand|million|billion|trillion|bn|mm)|[Mm]n|[Tt]n"  # not "3 MN stores"
_TIMES = r"x\s(?!(?:19|20)\d\d(?!\d))\d"  # "3 x 3 grid", not "3 x 2025E EBITDA"
_TEXT_NUM = re.compile(rf"(?<![\w.])[$~]?(\d+(?:,\d+)*(?:\.\d+)?)(\s?(?:%|pp(?:ts)?(?!\w))|[\s-]?(?:{_UNIT})(?![A-Za-z\d])|[xkmKMBT](?![A-Za-z\d])|\s(?!{_TIMES})[xkmKMBT](?!{_WORD}))?")
_MONEY = r"[$\xa2-\xa5\u0e3f\u20a0-\u20cf]"  # a currency sign
# not a count, although _TEXT_NUM reads no unit: "€3", "1 in 5", "4 of our 6", "3:1", "3 p.p.", "3 points", "3 times", "9 months"; "phase 2 in 2027" and "a 3-point plan" have a count
_SMALL_AMOUNT = re.compile(rf"(?<={_MONEY})\d|(?<={_MONEY}[\s\u2212-])\d|\d\s(?:points?|pts?)\b|"
                           r"\d(?:[/:]|\s[/:]\s|[\s-](?:in|of|out[\s-]of)[\s-](?:(?!and\b)[a-z]+\s){0,2}|[\s-]to[\s-](?=1\b))\d{1,3}\b|"
                           r"\d[\s-]?(?:p\.p\.|(?:bps|basis points?|fold|times|(?:second|minute|hour|day|week|month|quarter|year)s?)\b)", re.I)


_YYYY, _DAY = r"(?:19|20)\d\d", r"(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?"
_MONTH = (r"(?:(?:January|February|March|April|May|June|July|August|September|October|November|December)\b|"
          r"(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\b\.?)")
_DAYS = rf"{_DAY}(?:\s?(?:[-\u2013]|to)\s?{_DAY})?"
# a date, whose day is not a number to prove: "March 31", "10-15 Sept. 2027", "the 31st of March", "1/20/2027", "2027-01-20";
# but "in March 31 stores opened", "March 31%", "March 10,000", and "March 12 million" have such a number
_DATE = re.compile(rf"(?<!\b[Ii]n )\b{_MONTH} {_DAYS}(?![\w%]|[.,]\d|\s(?:%|(?:ppt?s?|[xkmKMBT]|{_UNIT})\b))(?:,? {_YYYY}\b)?|"
                   rf"(?<![\w.,/$-])(?<!{_MONEY})(?<!{_MONEY}\s){_DAYS}(?: of)? {_MONTH}(?:,? {_YYYY}\b)?|"
                   rf"(?<![\w./-])(?:{_DAY}([/.]){_DAY}\1{_YYYY}|{_YYYY}([-/])(?:0[1-9]|1[0-2])\2{_DAY})(?![\w/-]|\.\d)")


_BY = r"(?:(?<![A-Za-z])x|[\u00d7*\u00f7]|/(?!\s?[A-Za-z]))"
_EACH = r"(?: (?:an?|per|in an?|each|every) |\s?/\s?)"
_FIXED = {r"36[56] days": "year", "52 weeks": "year", "12 months": "year", "8,?760 hours": "year", "168 hours": "week", "24 hours": "day",
          "60 minutes": "hour", "60 seconds": "minute"}
# a number of the calendar in a calculation, which is not data: "x 365 days", "12 months x", "24 hours a day", "24/7"; but not "24 hours a week"
_CALENDAR = re.compile("|".join(
    [rf"\s?{_BY}\s?{n}\b(?!{_EACH}[a-z])|(?<![\w.,])(?:{_BY}\s?)?{n}(?:{_EACH}{period}\b|\s?{_BY}\s?)" for n, period in _FIXED.items()]
    + [rf"\s?{_BY}\s?36[56](?=\s*(?:x\s|-\s|[^\w\s%.,-]|$)|[.,](?:\s|$))", r"(?<![\w./])24/7(?:/365)?(?![\w/])"]), re.I)
def _undated(text):
    """The text in one line, without the dates and the calendar numbers, which need no data point, also when the mark of a footnote follows ("March 31¹")."""
    text = re.sub(r"(?:(?<=\d)|(?<=[A-Za-z]{3}))[¹²³⁴-⁹]+", "", " ".join(text.split()))  # but "12 m²" has a unit
    return _CALENDAR.sub("", _DATE.sub("", text))


def _said(number):
    """Finds a declared title number as a complete number or word: "24%" is not in "124%". The mark of a footnote can follow it ("24%¹")."""
    text = re.escape(" ".join(number["text"].split()))
    return re.compile(rf"(?:(?<!\w)|(?=\W))(?<!\d[.,]){text}(?![^\W¹²³⁴-⁹]|[.,]\d)", re.I)


def _labels(o):
    """Each text in a part of a slide, such as the categories of a chart and the names of the rows, but not the ids and number formats."""
    if isinstance(o, str):
        yield " ".join(o.split())
    for v in [v for k, v in o.items() if not re.search("(^|_)id$|^(parent|node|attach)$|_refs?$|_format$", k)] if isinstance(o, dict) else o if isinstance(o, list) else []:
        yield from _labels(v)


def _is_money(m):
    """Does a currency sign stand before this match of _TEXT_NUM?"""
    return bool(re.search(rf"{_MONEY}[\s\u2212-]?$", m.string[:m.start(1)]))


def _is_small(m):
    """Is this match of _TEXT_NUM a whole number below 10 with no unit: 3 in "3 levers" and "3 billion-dollar brands", not in "$3" and "a 3 billion-dollar sales plan"?"""
    txt, at = m.string, m.start(1)
    if m.group(2):
        return (re.match(r"\d (million|billion|trillion)-dollar \w+(?<![isu])s\b", txt[at:], re.I)
                and not re.search(rf"({_MONEY}|\ban?)[\s\u2212-]*$", txt[:at], re.I))
    amount = m.group(1) != "1" and _is_money(m)  # but "each $1 of sales" gives no value
    return not amount and "." not in m.group(1) and float(m.group(1).replace(",", "")) < 10


for s in spec["slides"]:
    sid = s["id"]
    if s["role"] not in ("content", "backup"):
        continue
    lm = s["lead_message"]; body = s.get("body"); pts = list(points(body)) + list(points(s.get("layout"))) + list(points(s.get("basis")))
    # A-03 title length
    words = len(lm["text"].split())
    if words > 25: out("A-03", "fail", f"title has {words} words (max 25)", sid)
    elif words > 21: out("A-03", "warn", f"title has {words} words (90% of observed titles ≤20)", sid)
    if lm["text"].rstrip().endswith("."): out("D8", "warn", "title ends with a period", sid)
    # A-01 numbers in title appear on slide
    title = re.sub(r"\(\d+/\d+\)|\b(?:Q|H|FY)\d\b|\b\d+\s?[–-]\s?\d+(?=\s+[a-z])", "", _undated(lm["text"]))  # "(1/2)" continuations; "Q1 2028", "H2": period names, not claims
    title = _TEXT_NUM.sub(lambda m: "" if _is_small(m) and not _SMALL_AMOUNT.match(m.string, m.start(1)) else m[0], title)  # a count: "3 brands"
    nums = re.findall(r"[$~]?\d[\d,.]*\s?(?:%|x|M|B|K|pp|p\.p\.)?", title)
    nums = [n for n in nums if not re.fullmatch(r"(19|20)\d\d(s)?", n.strip().rstrip(",.;:"))]  # years are not claims
    declared = lm.get("numbers", [])
    lines = [s.get("basis_line"), *(((s.get("layout") or {}).get("sidebar") or {}).get("bullets") or [])]  # plain texts, with no data_ref
    if nums and not declared:
        out("A-01", "warn", f"title numbers {nums} not declared in lead_message.numbers", sid)
    for n in declared:
        ref = n.get("data_ref")
        if s["status"] in ("filled", "qa_passed") and not ref:
            out("A-01", "fail", f"title number '{n['text']}' has no data_ref", sid)
        elif (ref and not any(p.get("data_ref") == ref for p in pts) and not any(_in_line(n["text"], line) for line in lines)
              and not any(_said(n).search(label) for label in _labels(body))):
            out("A-01", "fail", f"title number '{n['text']}' ({ref}) is not shown in the body, sidebar, basis_line or basis strip", sid)
    # A-02 highlights
    if body and body.get("kind") == "chart":
        hl_t = set(lm.get("highlights", [])); hl_c = set(body.get("highlight", []))
        if hl_t != hl_c: out("A-02", "fail", f"title highlights {sorted(hl_t)} ≠ chart highlight {sorted(hl_c)}", sid)
        if body.get("chart_type") == "scatter" and len(body["series"]) not in (2, 3):
            out("schema+", "fail", f"scatter needs series x, y and optionally size; has {len(body['series'])} series", sid)
        if body.get("quadrant_labels") and body.get("reference_lines") == "none":
            out("schema+", "warn", "quadrant_labels need the average lines (reference_lines 'mean')", sid)
        for ser in body["series"]:
            if len(ser["points"]) != len(body["categories"]):
                out("schema+", "fail", f"series '{ser['name']}' has {len(ser['points'])} points for {len(body['categories'])} categories", sid)
        if body.get("chart_type") not in ("line", "scatter") and len(body["categories"]) > 2 and len(hl_c & set(body["categories"])) > len(body["categories"]) / 2:
            out("A-02", "warn", f"{len(hl_c)} of {len(body['categories'])} bars are highlighted; when most of a chart has the accent, nothing stands out", sid)
        if not hl_c and any(r_.get("highlight") for r_ in ((s.get("layout") or {}).get("sidebar") or {}).get("rows") or []):
            out("A-02", "warn", "a sidebar row has the accent and the chart has none; highlight the bar the title concludes about "
                "(a waterfall's last total can be highlighted), or drop the row's highlight", sid)
    if body and body.get("kind") == "panels":
        hl_t = set(lm.get("highlights") or [])
        for pn in body.get("panels", []):
            pb = pn.get("body") or {}
            extra = set(pb.get("highlight") or []) - hl_t if pb.get("kind") == "chart" else set()
            if extra:
                out("A-02", "fail", f"panel '{pn.get('header', '')[:40]}' highlights {sorted(extra)}, which lead_message.highlights does not name; "
                    "highlight only what the title concludes about, or nothing", sid)
    if (body or {}).get("kind") == "cost_curve":
        for it in body["items"] + ([body["tail"]] if body.get("tail") else []):
            wv = (dps.get((it.get("width") or {}).get("data_ref")) or {}).get("value")
            if wv is not None and wv <= 0:
                out("CC-01", "fail", f"bar '{it['label']}' has width {wv}; width is a volume and must be positive", sid)
        drawable({"chart_type": "cost_curve", "series": [body["items"], body.get("tail")], "benchmark": body.get("price_line")}, s, sid)
    elif (body or {}).get("style") == "choropleth":  # the map has a color for a region with no value
        drawable({"chart_type": "map", "series": body.get("regions", [])}, s, sid)
    elif (body or {}).get("kind") == "marimekko":
        used_ = [dps.get(p_.get("data_ref")) for p_ in points(body["columns"])]
        if not all(used_) and s.get("status") != "ghost":
            out("MK-01", "fail", "a mosaic chart has no mark for a value that is not known, and the other values would fill its place; "
                "use bars or a table until every value is known", sid)
        if any(d and d["value"] < 0 for d in used_):
            out("MK-01", "fail", "a mosaic chart cannot show a value below zero; use bars or a table", sid)
    for ch_ in ([body] if body and body.get("kind") == "chart" else [pn.get("body") or {} for pn in (body or {}).get("panels", [])]):
        if ch_.get("kind") == "chart":
            hl_ = [i_ for i_, cn_ in enumerate(ch_["categories"]) if cn_ in (ch_.get("highlight") or [])]
            one_ = ch_.get("chart_type") in ("column", "waterfall") and len(ch_["series"]) == 1
            if ch_.get("focus"):
                if not one_ or not hl_ or hl_[-1] - hl_[0] != len(hl_) - 1 or ch_.get("marks") or ch_.get("outline"):
                    out("A-02", "fail", "focus needs a single-series column or waterfall chart with adjacent highlighted bars, and no marks or outline", sid)
                if ch_["focus"].get("link") and (ch_ is not body or (s.get("layout") or {}).get("variant") != "takeaway_sidebar"):
                    out("A-02", "fail", "focus.link joins the slide's chart to its takeaway sidebar; there is none here (use focus.note)", sid)
            if ch_.get("gap") and (ch_.get("chart_type") != "column" or not one_ or len(ch_["categories"]) != 2 or hl_):
                out("A-02", "fail", "gap needs a single-series column chart with two categories and no highlight: the gap carries the accent", sid)
            elif ch_.get("gap") and any(pn.get("delta") == ch_["gap"] for pn in (body or {}).get("panels", [])):
                out("B-05", "fail", "the panel's delta repeats the gap drawn on the chart; drop the delta", sid)
            if one_ and len(ch_["categories"]) == 2 and hl_ == [0]:
                out("A-02", "warn", "the left of two bars is highlighted: if the title is about the difference, use gap; otherwise put what it is compared with on the left", sid)
        if ch_.get("kind") == "chart":
            drawable(ch_, s, sid)
            growth_and_forecast(ch_, s, body, lm, sid)
        if str(ch_.get("chart_type")).startswith("stacked") and len(ch_["series"]) > 1:
            lay_ = {x_["name"]: {p_.get("data_ref") for p_ in x_["points"]} for x_ in ch_["series"]}
            on_ = [nm_ for nm_ in lay_ if nm_ in (ch_.get("highlight") or [])]
            said_ = {n_.get("data_ref") for n_ in lm.get("numbers") or []} - {None}
            other_ = [nm_ for nm_ in lay_ if nm_ not in on_ and said_ & lay_[nm_]]
            if on_ and other_ and not any(said_ & lay_[nm_] for nm_ in on_):
                out("A-02", "warn", f"the accent is on layer '{on_[0]}' but the title's number is in '{other_[0]}'; highlight the layer the title "
                    "concludes about, or leave highlight out (the layers then run from navy to light gray)", sid)
        cmp_ = set(ch_.get("compare") or []) if ch_.get("kind") == "chart" else set()
        if not cmp_:
            continue
        unknown = cmp_ - set(ch_["categories"]) - {x_["name"] for x_ in ch_["series"]}
        if unknown:
            out("A-02", "fail", f"compare {sorted(unknown)} is not a category or series of the chart", sid)
        if cmp_ & set(ch_.get("highlight") or []):
            out("A-02", "fail", f"{sorted(cmp_ & set(ch_['highlight']))} is both highlight and compare; the conclusion is highlight, what it is held against is compare", sid)
        if ch_.get("chart_type") == "waterfall":
            out("A-02", "warn", "compare is not drawn on a waterfall; its totals already take the primary colour", sid)
    # ghost slides may carry a skeleton body, but every value must still be a placeholder
    if s.get("status") == "ghost" and body and collect_data_refs(body):
        out("status", "fail", "ghost slide body has data_refs; a ghost shows placeholders only (use drafted)", sid)
    # B-05 no repeated information: side elements must not reuse numbers the body already shows
    if body and s.get("status") != "ghost":
        body_refs = set(collect_data_refs(body))
        side = {"sidebar": (s.get("layout") or {}).get("sidebar") or {}, "callout": s.get("callout") or {}}
        for where, obj in side.items():
            dup = sorted(set(collect_data_refs(obj)) & body_refs)
            if dup:
                out("B-05", "fail", f"{where} repeats numbers the body already shows ({', '.join(dup)}); show a new insight or data point", sid)
            # B-06: other numbers must be computed from the body (shares, gaps, changes), not a new topic
            for r in sorted(set(collect_data_refs(obj)) - body_refs):
                dpd = dps.get(r) or {}
                if not (set(dpd.get("derived_from", [])) & body_refs):
                    out("B-06", "warn", f"{where} number {r} ('{dpd.get('label', '')[:40]}') is not computed from the exhibit; does it explain the chart or start a new topic?", sid)
    # A-12 density
    if s.get("status") != "ghost" and s.get("archetype") != "statement" and body:
        n_chars = slide_chars(s)
        low = 300 if body.get("kind") in ("chart", "panels", "tree", "matrix", "cost_curve", "org", "map", "marimekko", "donut", "venn", "landscape", "bartable", "model", "dumbbell") else 450  # exhibits carry the message
        if n_chars < low: out("A-12", "warn", f"slide text is ~{n_chars} chars; references run 670–1,110 (target 600–1,100, charts ≥300)", sid)
        elif n_chars > 1300: out("A-12", "warn", f"slide text is ~{n_chars} chars; above 1,300 reads as crowded", sid)
        for it in ([] if body.get("kind") == "bartable" else body.get("columns", [])) + body.get("items", []) + body.get("steps", []):
            if isinstance(it, dict) and "header" in it and len(it.get("detail", [])) < 3:
                out("A-12", "warn", f"'{it['header'][:30]}' has {len(it.get('detail', []))} bullets (want 3–5)", sid); break
        lay = s.get("layout") or {}
        if body.get("kind") == "chart" and lay.get("variant") != "takeaway_sidebar" and n_chars < 450:
            out("A-12", "warn", "a lone chart with a one-line conclusion reads as unfinished; add a takeaway sidebar (bullets, rows) or use panels", sid)
        sb = lay.get("sidebar") or {}
        if lay.get("variant") == "takeaway_sidebar":
            sb_chars = sum(len(x) for x in [sb.get("header", ""), sb.get("caption", "")] + sb.get("bullets", []) + [r["header"] + r["detail"] for r in sb.get("reasons", [])])
            if sb_chars < 160 and not sb.get("rows"):
                out("A-12", "warn", f"takeaway sidebar has ~{sb_chars} chars and no rows; it will look empty below the first line", sid)
        if s.get("callout") and body.get("kind") == "table":
            missing = [r["label"] for r in body["rows"] if r["label"] != s["callout"]["target"] and not r.get("note") and not r.get("benchmark")]
            if missing:
                out("A-12", "warn", f"table callout: rows without a note leave the verdict column empty ({', '.join(missing)})", sid)
        if body.get("kind") == "kpi" and any(not it.get("drivers") for it in body["items"]):
            out("A-12", "warn", "KPI items without drivers (2–4 lines on what drives each number)", sid)
    # A-02 statement emphasis must be words of the title
    if body and body.get("kind") == "text" and body.get("style") == "statement":
        for e in (body.get("statement") or {}).get("emphasis", []):
            if e.lower() not in lm.get("text", "").lower():
                out("A-02", "fail", f"statement emphasis '{e}' is not in the lead message", sid)
        if s.get("archetype") != "statement":
            out("schema+", "warn", "text style 'statement' used outside archetype 'statement'", sid)
    # quote-interview: every quote traces to its interview notes or survey (A-07)
    if body and body.get("kind") == "text" and body.get("style") == "quotes":
        for q in body.get("quotes", []):
            if q.get("placeholder"):
                continue
            if s.get("status") == "ghost":
                out("A-07", "warn", f"ghost slide shows a quote from '{q['speaker'][:30]}' as if it were real; mark it "
                    "placeholder: true unless it is verbatim from the user's material", sid)
            if not q.get("source_id"):
                out("A-07", "warn", f"quote from '{q['speaker'][:30]}' has no source_id (interview notes, survey)", sid)
            elif q["source_id"] not in srcs:
                out("A-07", "fail", f"quote cites unknown source {q['source_id']}", sid)
    # heatmap: low_is_better must name real columns; shading needs numbers
    if body and body.get("kind") == "table" and body.get("table_type") == "heatmap":
        for col in body.get("low_is_better", []):
            if col not in body["columns"]:
                out("schema+", "fail", f"low_is_better names '{col}', which is not a column", sid)
        if not any(cell.get("point") for r in body["rows"] for cell in r["cells"]):
            out("schema+", "fail", "heatmap has no numeric cells to shade", sid)
    # A-04 count word
    cw = lm.get("count_word")
    if cw and body:
        n = count_elements(body)
        named = len(body.get("highlight", [])) if body.get("kind") == "chart" else 0  # "four stores" may be the highlighted ones
        if n is not None and n != cw and named != cw: out("A-04", "fail", f"title says {cw}, body has {n} elements", sid)
    # A-05 two clauses
    if lm.get("clauses") == 2 and body and body.get("kind") != "panels" and s.get("layout", {}).get("variant") != "split_2":
        out("A-05", "warn", "two-clause title but not split_2 / panels", sid)
    # A-06 unit line on chart slides
    panels_ok = body and body.get("kind") == "panels" and all(pn.get("unit_line") for pn in body["panels"])
    if body and body.get("kind") in ("chart", "panels") and not s.get("unit_line") and not panels_ok:
        out("A-06", "fail", "chart slide without unit_line", sid)
    # A-07 / D5: every point resolves to a data point
    has_ph = False
    for p in pts:
        if p.get("placeholder"):
            has_ph = True; continue
        if p["data_ref"] not in dps: out("A-07", "fail", f"data_ref {p['data_ref']} not in data_points", sid)
    quote_ph = body and body.get("kind") == "text" and body.get("style") == "quotes" and \
        any(q.get("placeholder") for q in body.get("quotes", []))
    has_ph = has_ph or bool(quote_ph)
    # L3 sticker
    if has_ph and s.get("sticker") != "ILLUSTRATIVE — DATA NEEDED":
        out("L3", "fail", "slide has placeholders but no 'ILLUSTRATIVE — DATA NEEDED' sticker", sid)
    if has_ph and s["status"] in ("filled", "qa_passed"):
        out("status", "fail", f"status {s['status']} but slide still has placeholders", sid)
    # backup
    if s["role"] == "backup" and s.get("backup_of") not in slides and not s.get("tree_node"):
        out("S4", "fail", f"backup_of {s.get('backup_of')} does not exist", sid)

def _is_assumed(d):
    """Whether the data point is a value that the team assumes: it has a reason, no formula, and no inputs. A web source gives no such value."""
    calculated = d.get("calc") or d.get("formula") or d.get("derived_from")
    return bool(d.get("estimate") and d.get("assumptions")) and not calculated and srcs.get(d["source_id"], {}).get("kind") != "web"
for d in dps.values():
    if d["slide_id"] not in slides: out("A-07", "fail", f"data point {d['id']} on unknown slide {d['slide_id']}")
    if d["source_id"] not in srcs: out("A-07", "fail", f"{d['id']} cites unknown source {d['source_id']}", d["slide_id"])
    if srcs.get(d["source_id"], {}).get("kind") == "derived" and not d.get("derived_from") and not _is_assumed(d):
        out("A-07", "fail", f"{d['id']} is derived but lists no inputs", d["slide_id"])
    for x in d.get("derived_from", []):
        if x not in dps: out("A-07", "fail", f"{d['id']} derived from unknown {x}")
try:
    graphlib.TopologicalSorter({d["id"]: d.get("derived_from", []) for d in dps.values()}).prepare()
except graphlib.CycleError as loop:  # such a number has no source, and Excel cannot calculate its formula
    out("A-07", "fail", f"calculated from each other: {', '.join(loop.args[1])}; give one of them its own source")

# A-12 variety: no single conclusion device dominates, and no three in a row
body_slides = [s for s in content if s.get("status") != "ghost" and s.get("archetype") != "statement"]
if len(body_slides) >= 4:
    from collections import Counter
    # the takeaway sidebar is the default for chart slides (A-11), so it is not counted
    cnt = Counter(device(s) for s in body_slides if device(s) not in ("none", "sidebar"))
    for dev, n in cnt.items():
        if n / len(body_slides) > 0.4:
            out("A-12", "warn", f"'{dev}' closes {n} of {len(body_slides)} content slides; mix devices (bar, line, callout, sidebar, none)")
    run = 1
    for a, b in zip(body_slides, body_slides[1:]):
        run = run + 1 if device(a) == device(b) and device(a) not in ("none", "sidebar") else 1
        if run == 3:
            out("A-12", "warn", f"'{device(b)}' used on three slides in a row", b["id"])
for s in content:
    co = s.get("callout")
    if co and s.get("body"):
        labels = [str(x) for x in collect_labels(s["body"])]
        if co["target"] not in labels:
            out("A-12", "fail", f"callout target '{co['target']}' matches no element on the slide", s["id"])
# D5: numbers written into text (bullets, captions, so_what, unit lines...) need a data point too
@functools.lru_cache(maxsize=None)
def _shown_values(by, sign, places):
    """The numbers of the data points, rounded to this number of decimals, that a text can write with this scale and sign: "$96B" is
    not 96 $K, "$96" is not 96 $M, "8%" is not 8 pp, and "3x" is not 3 $M. A word can hold the unit, as in "sales of 96"."""
    vals = set()
    for d in dps.values():
        unit = d.get("unit")
        if unit in _UNIT_SCALE and (not unit.startswith(sign) or (sign or by != 1) and _UNIT_SCALE[unit] != by):
            continue
        for v in (d.get("value"), d.get("value_high")):
            if isinstance(v, (int, float)):
                share = v * 100 if unit == "%" else v
                for x in (share, abs(share), *(() if sign else (v, abs(v)))):  # "a share of 0.42", but not "0.42%", for 42%
                    vals.add(round(x, places))  # and half up, as the slide shows it: 2.5 reads 3
                    vals.add(math.floor(float(f"{x * 10 ** places:.12g}") + 0.5) / 10 ** places)
    return vals
def _in_other_scale(m, by):
    """A data point has this number of a text in another scale: 96 $K for $96,000 and $0.1M, and 96,000 $ for $96K."""
    raw, sign = float(m[1].replace(",", "")), _sign_of(m)
    clean = lambda x: float(f"{x:.12g}")  # 23, not 22.999999999999996
    for d in dps.values():
        scale = max(1, _UNIT_SCALE.get(d.get("unit"), 1))
        # half up to the last digit in the text, or to 0-3 decimals as in a label: $5,000 for 4.5 $K, not $4,000
        steps = (by / 10 ** len(m[1].partition(".")[2]), scale, scale / 10, scale / 100, scale / 1000)
        if 1 <= by != scale and sign != "x" and (d.get("unit") or "").startswith("$") == (sign == "$") and any(
                math.floor(clean(abs(v) * scale / step) + 0.5) == clean(raw * by / step)
                for v in (d.get("value"), d.get("value_high")) if isinstance(v, (int, float)) for step in steps):
            return True
    return False
def _in_full(raw, value, scale):
    """Is raw this value in full, rounded like a label with 0-3 decimals and by at most 5%: 29,000 or 29,500 for 29.457 and the scale 1,000?"""
    return scale > 1 and abs(value * scale - raw) <= 0.05 * value * scale and any(
        math.floor(value * 10 ** n + 0.5 + 1e-9) * scale / 10 ** n == raw for n in range(4))
_ABOUT = re.compile(r"(?:(?P<more>\b(?:over|above|more than|at least|not? (?:less|fewer) than)\s|[>≥])|"
                    r"(?P<less>\b(?:under|below|less than|fewer than|at most|up to|nearly|almost|not? more than)\s|[<≤])|"
                    r"\b(?:about|around|roughly|approximately|close to|some)\s|[~≈])\s*\S{0,3}$", re.I)
_SIGN = re.compile(r"(?<![\w%)/+-])([+\u2212\u2013-])\S{0,3}$")  # -3%, -$3M, not 1-3%, +/-3%
def _misfit(d, m, size=None):
    """Why the number m of a text is not the value of a data point, and where the words before m start that belong to it. The reason is
    "number" for another number, "side" for the wrong side of a word such as "over", "far" for more than 5% apart after a word such as
    "about", or "" when the number fits. With the scale of the data point in size, only an amount in this scale fits."""
    m = _NUM.match(m.string, m.start(1))
    (raw, by), = excerpt_numbers(m[0])
    before, unit = re.sub(r"\$ $", "$", m.string[:m.start()]), d.get("unit", "")
    about, sign, scale = _ABOUT.search(before), _SIGN.search(before), _UNIT_SCALE.get(unit, 1)
    ends = [v * 100 if unit == "%" else v for v in [d["value"]] + ([d["value_high"]] if "value_high" in d else [])]
    mark = _sign_of(m)  # "8%" is not 8 percentage points, and "$3" is not 3 times
    if not mark and unit.startswith(("$", "%", "pp")) and re.match(r"\s?(?:x|times)\b", m.string[m.end():], re.I):
        mark = "x"  # "3 times" is not $3M, but "1,200 times" can be 1.2 k
    free = unit not in _UNIT_SCALE and mark != "x"  # a unit such as "customers" can hold the scale
    amounts = [v * scale / s for v in ends for s in _scales_of(m)  # in the scale of the text
               if (s < 1) == (scale < 1) and (free or unit.startswith(mark))]
    if size:
        amounts = [v * size / s for v in ends for s in _scales_of(m)]
    elif free or by == 1 and not mark:  # "$42" is not $42M
        amounts += ends
    # the value with the sign of the text; a text with no sign can give the direction in words ("falls by 3%")
    minus = -1 if sign and sign[1] != "+" else 1
    near = min((v * minus if sign else abs(v) for v in amounts), key=lambda v: abs(v - raw), default=-math.inf)
    above = (near - raw) * minus
    rounded = abs(near - raw) <= 0.5 * 10 ** (1 - len(m[2] or ".")) + 1e-9  # half a unit of the last digit in the text
    limit = about and re.search(r"\bonly (?:at |for |with )?$", before[:about.start()], re.I)  # in "only above 271 kWh", 271 is the value itself
    wrong_side = about and not (limit and rounded) and (about["more"] and above < -1e-9 * raw or about["less"] and above > 1e-9 * raw)
    in_full = mark == ("$" if unit.startswith("$") else "") and any(_in_full(raw, v * minus if sign else abs(v), scale / by) for v in ends)
    fits = not wrong_side and (in_full or rounded or about and abs(near - raw) <= 0.05 * near)
    return "" if fits else "side" if wrong_side else "far" if about else "number", min(x.start() for x in (about, sign, m) if x)
def _is_about(m):
    """A word such as "about" or "over" stands before the number m of a text, and a data point with the same unit fits it as in a title.
    A unit that is a word must follow the number, so "about 160 stores" is not 157 kWh."""
    for d in dps.values() if _ABOUT.search(re.sub(r"\$ $", "$", m.string[:m.start(1)])) else ():
        unit = d.get("unit", "")
        words = re.findall(r"[^\W\d_]+", unit.lower())
        size = _UNIT_SCALE.get(unit) or next((_SCALE_WORDS[w] for w in words if w in _SCALE_WORDS), 1)  # "M cars"
        noun = re.escape(next((w for w in words if len(w) > 1 and w not in _SCALE_WORDS and w not in ("per", "of", "an")), "?"))
        named = re.match(rf"\s?(?:of (?:\w+ )?)?(?:[\w-]+ )?(?:{noun}|{noun.rstrip('s')}s?)\b", m.string[m.end():], re.I)
        if re.match(r"\$|%|pp|x\b|", unit)[0] == _sign_of(m) and (unit in _UNIT_SCALE or named) and not _misfit(d, m, size)[0]:
            return True
    return False
_YEAR = re.compile(rf"(?<!{_MONEY})(?<!{_MONEY}[\s\u2212-])(19|20)\d\d(?![.,]?\d|\s?(%|pp)|[xKMBkmb])")  # not "$2,000", "US$ 2000", or "2000%"
TEXT_KEYS = {"text", "basis_line", "caption", "so_what", "unit_line", "header", "detail", "bullets", "note", "relation", "drivers",
             "footer", "support", "situation", "approach", "sub", "label"}
def _texts(o, key=None):
    if isinstance(o, str):
        if key in TEXT_KEYS:
            yield o
    elif isinstance(o, dict):
        for k, v in o.items():
            if k not in ("data_requirements", "rationale", "lead_message"):
                yield from _texts(v, k)
    elif isinstance(o, list):
        for v in o:
            yield from _texts(v, key)
def _written():
    """(slide id, texts) for each place that shows numbers. A ghost slide and a flow deck have no data yet."""
    for s in spec["slides"]:
        full = s["role"] in ("content", "backup") and s.get("status") != "ghost"
        title = " ".join(s["lead_message"]["text"].split()) if full else ""
        for n in s["lead_message"].get("numbers", []) if full else []:
            # A-01 compares the declared numbers with their data points; the count in "3 x 2,000 units" goes with the 2,000
            title = re.sub(rf"((?<![\w.])\d x (?=\d))?{_said(n).pattern}", " ", title, flags=re.I)
        if full or s["role"] == "content":
            yield s["id"], [*_texts(s), title]
    st = spec["storyline"]
    if spec["mode"] != "deck_flow":
        yield None, _texts({"text": [st.get("governing_thought"), st.get("key_takeaways"), [n.get("action") for n in st.get("next_steps") or []]],
                            "exec_summary": st.get("exec_summary")})
for place, texts in _written():
    seen = set()
    for said in texts:
        txt = re.sub(r"(19|20)\d\d\s?[–-]\s?\d{2,4}", "", _undated(said))  # year ranges like 2021–25
        txt = re.sub(r"N\s?[–-]\s?N|N\s+or more|\bN\+".replace("N", r"\d[\d,]*(?:\.\d+)?"), "", txt)  # class labels like "20–49", "250 or more"
        for m in _TEXT_NUM.finditer(txt):
            raw = m.group(1).replace(",", "")
            if not raw or _YEAR.match(txt, m.start(1)) or _is_small(m):
                continue  # years and small counting words ("3 levers") are fine
            by = re.match(r"\d x (\d+)\b", txt[m.start(1):])
            if by and any(int(by[1]) in (d.get("value"), d.get("value_high")) for d in dps.values()):
                continue  # "3 x 2000 units", when a data point has the value 2000, so it is not a year
            try:
                v = float(raw)
            except ValueError:
                continue
            # "$12.4M" is not 11.6 $M; a number with no unit can be something else, such as a version, so the whole number is enough there
            places = [len(raw.partition(".")[2])] if m[2] or _is_money(m) else [0, 1]
            shown = any(_in_other_scale(m, by) or any(round(v, n) in _shown_values(by, _sign_of(m), n) for n in places) for by in _scales_of(m))
            if not shown and raw not in seen and not _is_about(m):
                seen.add(raw)
                out("D5", "warn", f"number '{m.group(0).strip()}' in text has no data point; add one (or remove the number): \"{' '.join(said.split())[:50]}\"", place)
def _tol(x):
    """Half a unit of the last shown digit of x, so 1.2 matches 1.23 and 40 matches 40.4."""
    return 0.5 * 10 ** min(0, Decimal(f"{x:.12g}").as_tuple().exponent) + 1e-9


# B-08: estimates show how they were built. calc must recompute the value; estimates need assumptions
import ast, operator
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow}
# the ids that excel_formula in renderer/xlsx_render.py finds: the longest one first, so "annual-cost" does not read "cost"
_IDS = re.compile(rf"(?<![\w.])(?:{'|'.join(re.escape(i) for i in sorted(dps, key=len, reverse=True))})(?![\w-])")
def _eval(expr, values=None):
    """The result of the formula, and the ids of the data points that it reads. ``values`` stands in for the values of the data points."""
    e = " ".join(expr.split()).replace("−", "-").replace("×", "*").replace("÷", "/").replace("^", "**")
    env, read = {}, []
    def variable(m):
        read.append(m[0]); env[f"_v{len(env)}"] = values[m[0]] if values else dps[m[0]]["value"]
        return f"_v{len(env) - 1}"
    e = _IDS.sub(variable, e)
    power = lambda n: isinstance(n, ast.BinOp) and isinstance(n.op, ast.Pow)
    bare = lambda start, n: power(n) and "(" not in e[start:n.col_offset]  # a power that is not in parentheses
    def ev(n):
        if isinstance(n, ast.UnaryOp) and bare(n.col_offset, n.operand) or power(n) and bare(n.left.end_col_offset, n.right):
            raise ValueError("Excel reads -a ^ 2 as (-a) ^ 2, and a ^ b ^ c as (a ^ b) ^ c; write (0 - a ^ 2), or give the inner power its own data point")
        if isinstance(n, ast.Expression): return ev(n.body)
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS: return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub): return -ev(n.operand)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)): return n.value
        if isinstance(n, ast.Name) and n.id in env: return env[n.id]
        raise ValueError(f"unknown term '{ast.unparse(n)}' (data point ids and + - * / ^ only; spaces around '-')")
    return ev(ast.parse(e, mode="eval")), read
def _idle(calc, ids):
    """The inputs that do not change the result, as in "a - a + 30". The values are made up: real ones can be equal, or zero."""
    trial = {i: 1 + (k + 1) * 0.618 % 1 for k, i in enumerate(dict.fromkeys(ids))}
    try:
        result = _eval(calc, trial)[0]
        return [i for i in trial if abs(_eval(calc, {**trial, i: trial[i] + 1})[0] - result) <= 1e-12 * abs(result)]
    except ArithmeticError:  # the made-up values do not fit the formula
        return []
def _unexplained(d):
    """The numbers in the calc with four or more digits and a decimal point that no text of the data point has, such as 0.8008 for "about 80%"."""
    told = {float(n.replace(",", "")) for t in [d["label"], d.get("formula") or "", *d.get("assumptions", [])] for n in re.findall(r"\d[\d,]*(?:\.\d+)?", t)}
    return [n for n in re.findall(r"\d*\.\d+", _IDS.sub(" ", d["calc"]))
            if len(n.replace(".", "").strip("0")) > 3 and not {float(n), round(float(n) * 100, 9)} & told]
_ASSUME = "If you assume the value, or counted it in a file, write no formula (references/spec-guide.md, 'Values the team assumes')"
for d in dps.values():
    if d.get("calc"):
        try:
            got, read = _eval(d["calc"])
            unlisted = sorted(set(read) - set(d.get("derived_from", [])))
            if unlisted:  # the workbook finds the inputs of the formula, and their grades, in derived_from
                out("B-08", "fail", f"{d['id']}: calc reads {', '.join(unlisted)}, which derived_from does not list; add it there")
            room = max(min(0.011, _tol(d["value"])), abs(d["value"]) * 0.01)  # the rounding of the stored value, or 1%
            if d.get("unit") == "%":
                room = min(room, _tol(0.01))  # half a percentage point: 1% is not 2%
            if abs(got - d["value"]) > room:
                rounded = "; store the result, not a rounded value, and set 'decimals' for the label" if abs(got - d["value"]) <= _tol(d["value"]) else ""
                out("B-08", "fail", f"{d['id']}: calc '{d['calc']}' gives {got:.4g}, value is {d['value']}{rounded}")
            if d.get("value_high") is not None:
                out("B-08", "warn", f"{d['id']}: calc gives only the low end of the range, and no check calculates the high end {d['value_high']}; "
                    "calculate it by hand, or give each end its own data point with a calc")
            idle = _idle(d["calc"], read)
            if idle:
                out("B-08", "warn", f"{d['id']}: the result of its calc does not change with {', '.join(idle)}; a formula shows how its inputs give the value. {_ASSUME}")
            elif not read:
                out("B-08", "warn", f"{d['id']}: its calc reads no data point, so nobody can tell where the value comes from. {_ASSUME}")
            for n in _unexplained(d):
                out("B-08", "warn", f"{d['id']}: no text says what the {n} in its calc is; write it in 'formula' with its meaning (\"x 1.609 km per mile\"), "
                    f"or give it its own data point. {_ASSUME}")
        except Exception as ex:
            out("B-08", "fail", f"{d['id']}: calc cannot be evaluated: {ex}")
    if d.get("estimate"):
        if not d.get("calc") and not _is_assumed(d):
            out("B-08", "fail", f"{d['id']} is an estimate without calc (needed for the live Excel formula); a value that you assume needs none, but "
                "it has the reason in assumptions, no formula or derived_from, and no web source (references/spec-guide.md, 'Values the team assumes')")
        if not d.get("assumptions"): out("B-08", "fail", f"{d['id']} is an estimate without assumptions")
    elif (srcs.get(d.get("source_id"), {}).get("kind") == "derived"
          # "members who say they would buy more" is an answer in a survey
          and re.search(r"project|forecast|estimat|uplift|potential|would", re.sub(r"(\bsa(?:y|ys|id|ying)\b(?: that)?(?: \w+){0,2}) would\b", r"\1", d.get("label", ""), flags=re.I), re.I)
          and not re.fullmatch(r"[\w.\s+-]+", d.get("calc") or "*")):  # a plain sum of sourced numbers is not our estimate
        out("B-08", "warn", f"{d['id']} ('{d['label'][:40]}') reads like an estimate; set estimate: true, calc and assumptions")
    elif srcs.get(d.get("source_id"), {}).get("kind") == "derived" and not d.get("calc"):
        out("B-08", "warn", f"{d['id']} is derived but has no calc; the Calculations sheet cannot show a live formula")
def _basis_refs(slide):
    """Refs whose basis is on the slide: basis strip, equation body, or a row/element carrying 'basis'."""
    refs = set(collect_data_refs(slide.get("basis") or {}))
    if (slide.get("body") or {}).get("kind") in ("equation", "model"):
        refs |= set(collect_data_refs(slide["body"]))
    def walk(o):
        if isinstance(o, dict):
            if o.get("basis") and isinstance(o.get("basis"), str):
                refs.update(collect_data_refs(o))
            for v in o.values(): walk(v)
        elif isinstance(o, list):
            for v in o: walk(v)
    walk(slide)
    return refs
for s in content:
    if s.get("status") == "ghost":
        continue
    shown = set(collect_data_refs({k: s.get(k) for k in ("body", "layout", "lead_message", "callout")}))
    est = {r for r in shown if (dps.get(r) or {}).get("estimate")}
    covered = _basis_refs(s)
    b_ = s.get("body") or {}
    if b_.get("chart_type") == "waterfall":  # the bars show how the last one adds up
        covered |= {p_.get("data_ref") for p_ in b_["series"][0]["points"][-1:]} & est
    # the basis also covers sibling estimates built from the same inputs (e.g. every bar of one projection)
    blocks = covered | {i for r in covered for i in (dps.get(r) or {}).get("derived_from", [])}
    missing = {r for r in est - covered if _is_assumed(dps[r]) or not (set(dps[r].get("derived_from", [])) <= blocks)}
    if s.get("basis_line"):
        if re.search(r"\d", s["basis_line"]) and re.search(r"[×÷+−=*/]|% of\b|\btimes\b|\bless\b|\bplus\b", s["basis_line"]):
            missing = set()  # one line for the estimates of the slide
        elif any(_is_assumed(dps[r]) for r in est) and all(_is_assumed(dps[r]) for r in missing):
            missing = set()  # the reason for a value that the team assumes
        else:
            out("B-08", "fail", "basis_line shows no calculation; write the inputs and how they combine", s["id"])
    if missing:
        out("B-08", "fail", f"estimate(s) {', '.join(sorted(missing))} shown without their basis; add a 'basis_line' (one small line), slide.basis (number cards, when the title's number is built here), an equation body, or a row 'basis', or move the derivation to its own slide (B-03)", s["id"])
    # B-05: a plain sum, difference or remainder of body numbers is the same information again
    body_refs = set(collect_data_refs(s.get("body") or {}))
    for where, obj in (("sidebar", (s.get("layout") or {}).get("sidebar") or {}), ("callout", s.get("callout") or {})):
        for r in set(collect_data_refs(obj)) - body_refs:
            d = dps.get(r) or {}
            f = (d.get("calc") or d.get("formula") or "")
            if d.get("derived_from") and set(d["derived_from"]) <= body_refs and not re.search(r"[*×/÷]", f.split("=")[0]):
                out("B-05", "warn", f"{where} number {r} is a plain sum/difference/remainder of numbers the chart shows ({f[:40]}); replace with expected impact, a driver or a quote", s["id"])
    # B-10: lever numbers need column headers and a line saying what each number measures
    b = s.get("body") or {}
    if b.get("kind") == "levers" and any(it.get("point") for it in b["items"]):
        if not b.get("headers"): out("B-10", "fail", "lever numbers without column headers (body.headers)", s["id"])
        units = {d.get("unit") for d in (dps.get((it.get("point") or {}).get("data_ref")) for it in b["items"]) if d}  # an unknown value has no unit
        if len(units) > 1 and any(it.get("point") and not it.get("metric") for it in b["items"]):
            out("B-10", "fail", "lever numbers in different units without 'metric' (what each number measures)", s["id"])
# bar-table: one cell per column; bar cells hold a point, text cells hold text
for s in spec["slides"]:
    b = s.get("body") or {}
    if b.get("kind") != "bartable" or s.get("status") == "ghost":
        continue
    kinds = [col.get("kind", "bar") for col in b["columns"]]
    for r in b["rows"]:
        if len(r["cells"]) != len(kinds):
            out("schema", "fail", f"bar-table row '{r['label']}' has {len(r['cells'])} cells for {len(kinds)} columns", s["id"])
            continue
        for k, cell in zip(kinds, r["cells"]):
            if k == "bar" and not cell.get("point"):
                out("D5", "fail", f"bar-table row '{r['label']}': a bar cell needs a point (data_ref or placeholder)", s["id"])
            if k == "text" and not cell.get("text"):
                out("schema", "fail", f"bar-table row '{r['label']}': a text cell needs text", s["id"])
# dumbbell: a change column shows a data point whose calc is the difference of the row's two dots
for s in spec["slides"]:
    b = s.get("body") or {}
    if b.get("kind") != "dumbbell" or s.get("status") == "ghost":
        continue
    with_change = [r for r in b["rows"] if r.get("change")]
    if with_change and len(with_change) != len(b["rows"]):
        out("schema", "fail", "dumbbell: give every row a change, or none", s["id"])
    for r in with_change:
        ch = dps.get(r["change"].get("data_ref")) or {}
        ends = {r["from"].get("data_ref"), r["to"].get("data_ref")}
        if ch and not ends <= set(ch.get("derived_from", [])):
            out("B-08", "warn", f"dumbbell row '{r['label']}': change {ch.get('id')} is not derived from the row's two values", s["id"])
# composition: marks and outline need a single-series bar or column chart with no negative values
for s in spec["slides"]:
    b = s.get("body") or {}
    if b.get("kind") == "chart" and (b.get("marks") or b.get("outline")):
        neg = any((dps.get(p.get("data_ref")) or {}).get("value", 0) < 0 for ser in b.get("series", []) for p in ser.get("points", []))
        if b.get("chart_type") not in ("bar", "column") or len(b.get("series", [])) != 1 or neg:
            out("A-12", "warn", "marks and outline are drawn only on single-series bar and column charts with no negative values; use highlight or a sidebar instead", s["id"])
# composition: numbered sidebar bullets and chart marks point at each other
for s in spec["slides"]:
    if s.get("status") == "ghost":
        continue
    sb = (s.get("layout") or {}).get("sidebar") or {}
    b = s.get("body") or {}
    nums = {m.get("n") for m in b.get("marks", [])} | ({(b.get("outline") or {}).get("n")} - {None})
    if sb.get("markers"):
        want = set(range(1, len(sb.get("bullets", [])) + 1))
        if not nums:
            out("A-12", "warn", "sidebar.markers numbers the bullets, but the chart has no marks or outline to match", s["id"])
        elif nums - want:
            out("A-12", "warn", f"chart marks {sorted(nums - want)} have no sidebar bullet with that number", s["id"])
    elif b.get("marks") and not all(m.get("note") for m in b["marks"]) and (s.get("layout") or {}).get("variant") == "takeaway_sidebar":
        out("A-12", "warn", "chart marks without sidebar.markers or notes: say what each number points at", s["id"])
# panels: one width per panel
for s in spec["slides"]:
    b = s.get("body") or {}
    if b.get("kind") == "panels" and b.get("widths") and len(b["widths"]) != len(b["panels"]):
        out("schema", "fail", f"panels.widths has {len(b['widths'])} values for {len(b['panels'])} panels", s["id"])
# B-13: a calculation slide shows how the number is built, not one step of arithmetic
for s in spec["slides"]:
    b = s.get("body") or {}
    if s.get("role") not in ("content", "backup") or s.get("status") == "ghost" or b.get("kind") != "equation":
        continue
    ops = [t.get("op") for t in b.get("terms", [])[1:]]
    inputs = 1 + sum(1 for o in ops if o and o != "=")
    if inputs <= 2:
        out("B-13", "fail", "equation slide shows one operation (two inputs and a result); show the drivers behind the inputs (3+ inputs, an intermediate '=' is fine), or put the cards in a basis strip on the chart slide that uses the number", s["id"])
    elif ops and all(o in ("+", "−", "=") for o in ops):
        out("B-13", "fail", "equation slide only adds and subtracts; a sum or bridge reads better as a waterfall-bridge, or as a basis strip on the chart slide", s["id"])
# B-13: a title that compares the result with a limit, a test or another number needs a chart, not number cards
_COMPARES = re.compile(r"\b(?:(?:more|less|fewer) than(?! (?:doubl|tripl|halv))|beyond|exceeds?|short of|at least|as long as|only (?:if|while)|"
                       r"(?:above|below|under|within|inside)(?= (?:about |a |an |the |its |half|one |\$|\d|[\w.]+'s ))|(?:-\w+|the) test(?! year)|"
                       r"(?:the|its|\$[\d.]+[MBK]?) (?:limit|cap|floor|ceiling|threshold|target)|break[- ]?even)\b", re.I)
for s in content:
    if s.get("status") != "ghost" and (s.get("body") or {}).get("kind") == "equation":
        m_ = _COMPARES.search((s.get("lead_message") or {}).get("text", ""))
        if m_:
            out("B-13", "warn", f"the title compares the result ('{m_.group(0)}') but the cards only show how it is built; chart the result against "
                "what it is compared with (bars, or the result across the key input with a benchmark line) and put the cards in a basis strip", s["id"])
# B-13: a table that lists formulas is a worksheet, not a slide
_FORMULA = re.compile(r"(?<=[\w%)])\s*[×÷]\s*(?=[\w$(])|(?<=[\w%)])\s[+−*/]\s(?=[\w$(])")
for s in spec["slides"]:
    b = s.get("body") or {}
    if s.get("role") not in ("content", "backup") or s.get("status") == "ghost" or b.get("kind") != "table":
        continue
    n_ = 0
    for k in range(max((len(r.get("cells", [])) for r in b.get("rows", [])), default=0)):
        col_ = [(r["cells"][k] or {}).get("text") or "" for r in b["rows"] if k < len(r.get("cells", []))]
        fx_ = [t_ for t_ in col_ if _FORMULA.search(t_) and len(re.findall(r"\d[\d.,]*", t_)) >= 2]
        if sum(1 for t_ in fx_ if re.search("[×÷]", t_)) >= 2:  # one column of formulas, not a comparison table with a stray "a + b"
            n_ = max(n_, len(fx_))
    if n_ >= 3 and n_ >= len(b["rows"]) / 2:
        out("B-13", "warn", f"{n_} of {len(b['rows'])} table rows are formulas; the source workbook already holds the live calculations, so drop the "
            "table and show the estimate the decision rests on as an estimate-model slide"
            + (" (compile mode: only with ranges the source gives; otherwise keep the table)" if spec.get("compile") else ""), s["id"])
# B-13: one calculation-bridge in the storyline; more estimates go to the appendix (a backup equation or model)
_eq_story = [s["id"] for s in content if s.get("status") != "ghost" and (s.get("body") or {}).get("kind") == "equation"]
if len(_eq_story) > 1:
    out("B-13", "warn", f"{len(_eq_story)} equation slides in the storyline ({', '.join(_eq_story)}); keep the one the decision rests on and move the rest to the appendix (role backup), or show the estimate as a basis strip on its chart", _eq_story[1])
def _inputs_of(did, seen=None):
    """Every data point the calc of `did` reads, directly or through other calcs."""
    seen = set() if seen is None else seen
    d = dps.get(did) or {}
    names = set(_IDS.findall(d["calc"].replace("−", "-")) if d.get("calc") else d.get("derived_from", []))
    for i in names - seen:
        seen.add(i)
        _inputs_of(i, seen)
    return seen
def _sourced_end(i, v):
    """True if v is the driver's own value, another data point in the same unit, or a number in a source excerpt."""
    d = dps[i]
    close = lambda a: isinstance(a, (int, float)) and abs(a - v) <= 1e-6 + abs(v) * 0.005
    if close(d["value"]) or v == 0:
        return True
    if any(close(p.get("value")) for p in dps.values() if p.get("unit") == d.get("unit") and not p.get("estimate")):
        return True
    shown_ = v * 100 if d.get("unit") == "%" else v
    return any(abs(float(n_.replace(",", "")) - shown_) <= 1e-6 + abs(shown_) * 0.005
               for p in dps.values() for n_ in re.findall(r"\d[\d,]*(?:\.\d+)?", _cells(str(p.get("excerpt") or ""))))
_modelled = set()
for s in spec["slides"]:
    b = s.get("body") or {}
    if b.get("kind") != "model" or s.get("status") == "ghost":
        continue
    r = b["result"]["point"].get("data_ref")
    _modelled.add(r)
    if r and not (dps.get(r) or {}).get("calc"):
        out("B-13", "fail", f"model result {r} has no calc, so the sensitivity cannot be computed", s["id"])
        continue
    reach = _inputs_of(r) if r else set()
    ranged = 0
    for dv in b["drivers"]:
        i = dv["point"].get("data_ref")
        if not i:
            continue
        if i not in reach:
            out("B-13", "fail", f"driver {i} is not an input of {r}'s calc; moving it would not change the result", s["id"])
        rg = (dps.get(i) or {}).get("range")
        if rg:
            ranged += 1
            v = dps[i]["value"]
            if not rg["low"] <= v <= rg["high"]:
                out("B-13", "fail", f"driver {i}: value {v} is outside its range {rg['low']}–{rg['high']}", s["id"])
            if not rg.get("basis"):
                out("B-13", "fail", f"driver {i}: range has no basis; say where low and high come from", s["id"])
            if rg.get("kind") not in ("evidence", "assumption"):
                out("B-13", "fail", f"driver {i}: range.kind missing; 'evidence' if the sources give both ends, 'assumption' if we set one "
                    "(the slide then says so), or drop the range", s["id"])
            elif rg["kind"] == "assumption" and spec.get("compile"):
                out("B-13", "fail", f"driver {i}: compile mode uses only the source's ranges; drop this one", s["id"])
            elif rg["kind"] == "evidence":
                for end in ("low", "high"):
                    if not _sourced_end(i, rg[end]):
                        out("B-13", "warn", f"driver {i}: {end} {rg[end]} is called evidence but matches no sourced number in the spec; "
                            "cite it as a data point, or set kind: assumption", s["id"])
            said = " ".join(str(dps[i].get(k) or "") for k in ("label", "excerpt", "definition")) + " " + str(dv.get("basis") or "")
            if rg["high"] > v and re.search(r"\b(ceiling|maximum|at most|up to|no more than)\b", said, re.I):
                out("B-13", "warn", f"driver {i}: the source calls {v} an upper bound, but the range goes up to {rg['high']}; end it at {v}", s["id"])
            if rg["low"] < v and re.search(r"\b(minimum|at least|no less than)\b", said, re.I):
                out("B-13", "warn", f"driver {i}: the source calls {v} a lower bound, but the range goes down to {rg['low']}; start it at {v}", s["id"])
    th = b["result"].get("threshold")
    if th and th["point"].get("data_ref") in dps and r in dps:
        tu, ru = dps[th["point"]["data_ref"]].get("unit"), dps[r].get("unit")
        if tu != ru:
            out("B-13", "fail", f"model threshold is in {tu}, the result in {ru}; the line needs the result's unit", s["id"])
    elif th and not th["point"].get("data_ref"):
        out("B-13", "warn", "the limit in result.threshold is not known, so the model has no line for it; find its value, or leave it out", s["id"])
    elif r and not th and _COMPARES.search((s.get("lead_message") or {}).get("text", "")):
        out("B-13", "warn", "the title holds the result against a limit or test, but the model draws no line for it; add result.threshold {point, label}", s["id"])
    if ranged < 2:
        out("B-13", "fail", "model shows fewer than two drivers with a range; add range {low, high, basis} to the drivers' data points", s["id"])
# an estimate built on 3 or more inputs gets its sensitivity in the appendix (decks that have one)
_has_appendix = any(s.get("role") == "backup" for s in spec["slides"])
for s in (spec["slides"] if _has_appendix else []):
    b = s.get("body") or {}
    if s.get("role") != "content" or s.get("status") == "ghost" or b.get("kind") != "equation":
        continue
    r = (b.get("terms") or [{}])[-1].get("point", {}).get("data_ref")
    leaves = {i for i in _inputs_of(r) if not (dps.get(i) or {}).get("calc")} if r else set()
    if (dps.get(r) or {}).get("estimate") and len(leaves) >= 3 and r not in _modelled:
        out("B-13", "warn", f"estimate {r} rests on {len(leaves)} inputs; show which ones move it with an estimate-model slide (backup is fine)", s["id"])
# Units (style.md): percentage differences are 'percentage points' in sentences and 'pp' in labels, never bare 'points'
def _all_text(o, path=""):
    if isinstance(o, str): yield path, o
    elif isinstance(o, dict):
        for k, v in o.items():
            if k not in ("data_requirements", "rationale", "excerpt", "locator", "inputs", "formula", "calc", "data_ref", "id", "verified", "corroboration"):
                yield from _all_text(v, f"{path}/{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o): yield from _all_text(v, f"{path}/{i}")
for path, txt in _all_text({k: v for k, v in spec.items() if k not in ("inputs", "sources")}):
    if re.search(r"\d\s?(?:-\s?)?points?\b", txt):
        out("units", "fail", f"'points' after a number at {path}: write 'percentage points' in sentences, 'pp' in labels: \"{txt[:60]}\"")
    sentence = re.search(r"/(lead_message/text|governing_thought|exec_summary/\d+/text|sub_points/\d+/text|bullets/\d+|so_what|key_takeaways/\d+)$", path)
    if sentence and re.search(r"\d\s?pp\b", txt):
        out("units", "warn", f"sentence uses 'pp'; spell out 'percentage points' in sentences (pp is for labels): \"{txt[:60]}\"")
    if sentence and re.search(r"\d(?:\.\d+)?x\b", txt):
        out("units", "warn", f"sentence uses 'Nx'; write 'N times' (x is for labels and pills): \"{txt[:60]}\"")
    if sentence and re.search(r"\bvs\.?\s", txt):
        out("units", "warn", f"sentence uses 'vs.'; write 'compared with': \"{txt[:60]}\"")
# A-12 (F3): sidebar value rows (label + number + bar) on at most a third of content slides, never two in a row
row_slides = [s for s in content if s.get("status") != "ghost"]
has_rows = [bool(((s.get("layout") or {}).get("sidebar") or {}).get("rows")) for s in row_slides]
if row_slides and sum(has_rows) > len(row_slides) / 3:
    out("A-12", "warn", f"sidebar value rows on {sum(has_rows)} of {len(row_slides)} content slides (max a third); use interpretation bullets or a big number instead")
for a_, b_, s_ in zip(has_rows, has_rows[1:], row_slides[1:]):
    if a_ and b_:
        out("A-12", "warn", "sidebar value rows on two slides in a row", s_["id"])
# B-12 (F5): a full deck does not leave "?" values
if spec["mode"] == "deck_detailed":
    n_ph = sum(1 for s in content for p in list(points(s.get("body"))) + list(points(s.get("layout"))) if p.get("placeholder"))
    n_ph += sum(1 for s in content for q in ((s.get("body") or {}).get("quotes") or []) if q.get("placeholder"))
    if n_ph:
        out("B-12", "warn", f"full deck still has {n_ph} '?' value(s): ask the user (multiple choice, with a recommended value and its basis) or estimate it from sourced inputs (B-08) before rendering")
# B-05 deck level: key takeaways that restate the exec summary
def _words(t): return set(re.findall(r"[a-z0-9%$.]+", t.lower())) - {"the", "a", "an", "and", "of", "to", "in", "our", "is", "by", "for", "with", "at"}
for kt in spec["storyline"].get("key_takeaways", []):
    for it in spec["storyline"]["exec_summary"]:
        a_, b_ = _words(kt), _words(it["text"])
        if a_ and len(a_ & b_) / len(a_) > 0.5:
            out("B-05", "warn", f"key takeaway repeats exec item {it['id']}; drop it and keep next steps only: \"{kt[:50]}\"")
if any(s["role"] == "end_page" for s in spec["slides"]) and not spec["storyline"].get("next_steps"):
    out("A-12", "warn", "end page has no storyline.next_steps; the right half will be empty")
# ---- V-01: the value appears in its excerpt -------------------------------------------------
_ONES = ["", *"one two three four five six seven eight nine".split()]
_SPELLED = {word: n for n, word in enumerate([  # "twenty five": 25
    *_ONES, *"ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(),
    *(f"{ten} {one}".strip() for ten in "twenty thirty forty fifty sixty seventy eighty ninety".split() for one in _ONES)])}
_OTHER = "zero|hundred|dozen|half|thirds?|quarters?|(?:four|fif|six|seven|eigh|nin|ten)ths?"
_PART = "|".join(dict.fromkeys(" ".join(_SPELLED).split())) + f"|{_OTHER}"
# all words of one number: "two hundred", "two-thirds", "two point five", and "two and a half" are not 2, and "two thousand five hundred" is not 2,000;
# but "three five-year contracts" has two numbers
_JOIN = (rf"(?<=ty)-?\W|\W(?=(?:{_OTHER})\b)|(?<=hundred)\W(?:and\W)?|\Wand\W(?:a|one)\W|"
         rf"\W(?:point(?:\W(?:{_PART}))*|thousand|million|billion|trillion)\W")
_SPELLED_NUM = re.compile(rf"\b((?:{_PART})\b(?:(?:{_JOIN})(?:{_PART})\b)*)(\Wpoints?\b)?", re.I)


def value_in_excerpt(value, unit, text):
    """True / False, or None when the text has no figure to compare. A number word can confirm the value, but not refute it."""
    text = " ".join((text or "").split())
    cell = re.fullmatch(r'((?:[^="]|"[^"]*")*)= ?"([^"]*)"', text)
    if cell and re.search('"|column', cell[1], re.I):  # "Firms with >= 500 workers"; column 2025 = "1,350": the 500 and the year are not the value
        text = cell[2]
    text = _cells(text)
    if value == 0 and re.search(r"\b(no|none|zero(?!\Wpoint\b)|nil|not any)\b", text, re.I):
        return True
    figures = excerpt_numbers(text)
    own = rf" {re.escape(str(unit).lower().rstrip('s'))}s?$"  # "three quarters" is 3 when the unit is quarters

    def in_digits(m):  # "3 runs" for "three runs", and "2 pp" for "two points"
        words = re.sub(own, "", " ".join(re.findall(r"\w+", m[1].lower())))
        return f"{_SPELLED.get(words, m[1])}{' pp' if m[2] and unit == 'pp' else ''}"

    v, scale = abs(value) * (100 if unit == "%" else 1), _UNIT_SCALE.get(unit, 1)
    for raw, by in excerpt_numbers(_SPELLED_NUM.sub(in_digits, text)):
        # a scale word counts when the unit has a known scale ("$1.2 billion" is not $1.2M, "0.42%" is not 42%);
        # a unit such as "customers" can hold it; "the last two weeks" is not 2% or 200%
        plain = by == 1 and (raw, by) in figures
        if (plain or unit not in _UNIT_SCALE) and abs(raw - v) <= _tol(v):
            return True
        # "1,200,000" is 1.2M, and a cell with 0.42 is 42%, but "42%" is not $0.42, and "0.08" is not 8 pp
        if ((by < 1) == (scale < 1) or plain and unit == "%") and abs(raw * by / scale - v) <= _tol(v):
            return True
    return False if figures else None


_CUR = {"$": r"\$|USD|dollar", "€": r"€|EUR|euro", "£": r"£|GBP|pound", "¥": r"¥|JPY|yen|CNY|yuan", "₩": r"₩|KRW|won"}


def foreign_currency(unit, text):
    """The excerpt states money in another currency than the data point's unit ($M against '€4.2 billion')."""
    if not unit.startswith("$") or re.search(_CUR["$"], text or ""):
        return None
    for sym, pat in _CUR.items():
        if sym != "$" and re.search(pat, text or ""):
            return sym
    return None


# ---- A-01: a number in a title is the number of its data point --------------------------------
_first_digit = lambda m: m.start() + len(re.match(r"\D*", m[0])[0])
for s in spec["slides"]:
    lm = s.get("lead_message") or {}
    title, used = " ".join((lm.get("text") or "").split()), set()
    for n in lm.get("numbers") or []:
        places = list(_said(n).finditer(title))  # "12%" is two times in "+12% in Asia, -12% in Europe"
        at = next((m for m in places if _first_digit(m) not in used), places[0] if places else None)
        if not at:
            out("A-01", "fail", f"title number '{n['text']}' is not in the title as a complete number; declare it as the title writes it", s["id"])
            continue
        used.add(_first_digit(at))
        d, figures = dps.get(n.get("data_ref")), [m for m in _NUM.finditer(title) if at.start() <= m.start() < at.end()]
        if n.get("data_ref") and not d:
            out("A-07", "fail", f"data_ref {n['data_ref']} not in data_points", s["id"])
        if not d or len(figures) != 1:
            continue  # "twice" and "1 in 5" have no figure to compare
        misfit, start = _misfit(d, figures[0])
        if not misfit:
            continue
        said, unit = title[min(start, at.start()):at.end()], d.get("unit", "")
        shown_v = " to ".join(f"{v * 100:g}%" if unit == "%" else f"{v:g} {unit}".strip()
                              for v in [d["value"]] + ([d["value_high"]] if "value_high" in d else []))
        if misfit == "number":
            out("A-01", "fail", f"the title says '{said}', but {d['id']} is {shown_v}; correct the title, the data_ref, or the value", s["id"])
        elif misfit == "side":
            out("A-01", "warn", f"the title says '{said}', but {d['id']} is {shown_v}; change the word or the number", s["id"])
        else:
            out("A-01", "warn", f"the title says '{said}', but {d['id']} is {shown_v}: more than 5% apart; use a closer number", s["id"])


# ---- D5: the values on one scale have one unit ------------------------------------------------
def scales(b):
    """The parts of a body whose values share an axis, the bars of a table column, or the shades of a table column or a map."""
    k, rows = b.get("kind"), b.get("rows") or []
    if k == "chart":
        return b["series"] if b.get("chart_type") == "scatter" else [[b["series"], b.get("benchmark")]]
    if k == "bartable" or b.get("table_type") == "heatmap":  # a heat map does not shade a benchmark row
        return [[r["cells"][j:j + 1] for r in rows if k == "bartable" or not r.get("benchmark")] for j in range(len(b["columns"]))]
    if k == "dumbbell":
        return [[[r["from"], r["to"]] for r in rows]]
    if k == "cost_curve":
        return [[[i["width"] for i in b["items"]], b.get("tail")], [[i["height"] for i in b["items"]], b.get("price_line")]]
    if k == "marimekko":
        return [[c["width"] for c in b["columns"]]] + [c["cells"] for c in b["columns"]]
    return [b.get("regions")] if k == "map" else []


for s in spec["slides"]:
    b = s.get("body") or {}
    for scale in [g for x in [b] + [p.get("body") or {} for p in b.get("panels") or []] for g in scales(x)]:
        units = {dps[r].get("unit", ""): r for r in collect_data_refs(scale) if r in dps}
        if len({{"k": "K", "bn": "B", "$k": "$K", "$bn": "$B"}.get(u, u) for u in units}) > 1:
            out("D5", "fail" if set(units) & set(_UNIT_SCALE) else "warn", "one scale shows values in different units ("
                + ", ".join(f"{r} in {u or 'no unit'}" for u, r in units.items()) + "); store them in one unit", s["id"])


# ---- V · source verification ------------------------------------------------------------------
import datetime
_this_year = datetime.date.today().year
lead_refs = set()  # numbers the reader takes away: titles and the executive summary
for s in content:
    lead_refs |= set(collect_data_refs((s.get("lead_message") or {})))
lead_refs |= set(collect_data_refs(spec["storyline"].get("exec_summary", [])))
no_trace = {}
for d in dps.values():
    src = srcs.get(d.get("source_id"), {})
    kind = src.get("kind")
    if kind == "derived" or d.get("estimate") and not _is_assumed(d):  # the user's material must state the value that it assumes
        continue
    vals = [d["value"]] + ([d["value_high"]] if "value_high" in d else [])
    text = d.get("excerpt")
    if not text and kind == "user_provided":
        inp = next((i for i in spec.get("inputs", []) if i.get("id") == src.get("input_id")), {})
        if inp.get("kind") == "qa_answer":
            continue  # a value the user picked at a checkpoint is its own source
        # the content of a file is its path, not a text with the values
        text = inp.get("content") if isinstance(inp.get("content"), str) and inp.get("kind") != "file" else None
        if not text and not d.get("locator"):
            no_trace.setdefault(src.get("id"), []).append(d["id"]); continue
    if not text:
        if kind == "web":
            out("V-01", "fail", f"{d['id']} ('{d['label'][:40]}') is from the web but has no excerpt; copy the sentence or table cell the value comes from", d["slide_id"])
        continue
    for v in vals:
        ok = value_in_excerpt(v, d.get("unit", ""), text)
        if ok is False:
            shown_v = f"{v * 100:g}%" if d.get("unit") == "%" else f"{v:g} {d.get('unit', '')}".strip()
            out("V-01", "fail", f"{d['id']} = {shown_v} is not in its excerpt: \"{text[:70]}\". Fix the value, quote the right passage, or make it a derived number with calc", d["slide_id"])
        elif ok is None and d.get("excerpt"):
            out("V-01", "warn", f"{d['id']}: excerpt has no figure to check {v:g} against: \"{text[:60]}\"", d["slide_id"])
    cur = foreign_currency(d.get("unit", ""), d.get("excerpt") or "")
    if cur:
        out("V-02", "fail", f"{d['id']} is in {d['unit']} but its excerpt is in {cur}; convert it as a derived number (calc, rate and date in assumptions)", d["slide_id"])
    years = set(re.findall(r"(?:19|20)\d\d", d.get("period") or ""))
    context = " ".join(str(x or "") for x in (d.get("excerpt"), d.get("locator")))  # not the source's own date: a 2026 report often holds 2025 data
    context = re.sub(r"(?<![\d.])\d*\.\d+(?!\.?\d)", "#", context)  # a cell with 0.1930 does not show the year 1930
    named = set(re.findall(r"(?<!\d)(?:19|20)\d\d(?=(?:\d\d){0,2}(?!\d))", context))  # and neither do 11930 and 19304, but the week 202524 is in 2025
    for a_, b_ in re.findall(r"(?<!\d)((?:19|20)\d\d)\s*[–-]\s*((?:19|20)\d\d)(?!\d)", context):  # "2022–2026" names every year in it
        if int(a_) < int(b_) <= int(a_) + 30:
            named |= {str(y_) for y_ in range(int(a_), int(b_) + 1)}
    # 19304 kWh is not the year 1930, and 195000 is not a month, but 20240131 is a date
    other = re.search(r'(?<!\d)(?:19|20)\d\d(?:(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]))?(?!\d)|\b(?:column|week|month)\s+"?(?:19|20)\d\d(?:\d\d)?(?!\d)', context, re.I)
    if years and d.get("excerpt") and other and not years & named:
        out("V-02", "warn", f"{d['id']}: period {d['period']} does not appear in its excerpt or locator, which name other years; check the value is for that period", d["slide_id"])
for sid_, ids in no_trace.items():
    out("V-01", "warn", f"{len(ids)} data point(s) from {sid_} have neither excerpt nor locator ({', '.join(ids[:4])}{'…' if len(ids) > 4 else ''}); add the sheet, row or page they come from")
uses = {}
for d in dps.values():
    uses.setdefault(d.get("source_id"), []).append(d["id"])
for s in srcs.values():
    if s.get("kind") != "web":
        continue
    tier = s.get("tier")
    used = uses.get(s["id"], [])
    if not tier:
        out("V-03", "fail", f"web source {s['id']} ('{s['name'][:40]}') has no tier (T1 primary · T2 research or industry body · T3 reporting on another source · T4 not citable)")
    elif tier == "T4" and used:
        out("V-03", "fail", f"{s['id']} is T4 (blog, vendor marketing, aggregator); find the primary source for {', '.join(used[:4])}")
    elif tier == "T3":
        if not s.get("cites"):
            out("V-03", "warn", f"{s['id']} is T3: trace it to the primary source and cite that, or name it in 'cites'")
        key = sorted(set(used) & lead_refs)
        if key:
            out("V-03", "warn", f"title or exec summary number(s) {', '.join(key)} rest on T3 source {s['id']}; confirm them in a T1/T2 source")
    pub = re.match(r"(19|20)\d\d", str(s.get("published") or ""))
    if not pub:
        out("V-04", "warn", f"web source {s['id']} has no 'published' date")
    elif _this_year - int(pub.group(0)) >= 4 and not s.get("recency_ok"):
        out("V-04", "warn", f"{s['id']} was published in {pub.group(0)}; look for a newer edition, or say why it still holds in 'recency_ok'")
# V-05 re-check on the page, V-06 second source for key numbers (grades in renderer/grade.py)
unchecked = {}
single = []
for d in dps.values():
    src = srcs.get(d.get("source_id"), {})
    v = d.get("verified") or {}
    if v.get("result") == "not_found":
        out("V-05", "warn", f"{d['id']}: the excerpt was not found when {src.get('url', 'the page')[:60]} was opened again; "
            "open it, re-quote the passage or replace the source (graded C until then)", d["slide_id"])
    elif v.get("result") == "unreachable":
        out("V-05", "warn", f"{d['id']}: {src.get('url', 'the page')[:60]} could not be opened for the re-check; try again or "
            "confirm by hand and set verified.by 'verifier' (graded C until then)", d["slide_id"])
    elif not v and src.get("kind") == "web" and not d.get("estimate"):
        unchecked.setdefault(src["id"], []).append(d["id"])
    for c in d.get("corroboration", []):
        other = srcs.get(c["source_id"])
        if not other:
            out("V-06", "fail", f"{d['id']}: second source {c['source_id']} is not in sources", d["slide_id"]); continue
        if c["source_id"] == d.get("source_id"):
            out("V-06", "fail", f"{d['id']}: second source is the same source", d["slide_id"]); continue
        if other.get("tier") == "T4":
            out("V-03", "fail", f"{d['id']}: second source {c['source_id']} is T4 (blog, vendor marketing, aggregator); it cannot confirm a number", d["slide_id"])
        pubs = {(src.get("publisher") or "").strip().lower(), (other.get("publisher") or "").strip().lower()} - {""}
        if len(pubs) == 1 and src.get("publisher") and other.get("publisher") or src.get("id") in str(other.get("cites") or ""):
            out("V-06", "warn", f"{d['id']}: second source {c['source_id']} is not independent (same publisher, or it cites the first)", d["slide_id"])
        ok = value_in_excerpt(c["value"], d.get("unit", ""), c["excerpt"])
        if ok is False:
            out("V-06", "fail", f"{d['id']}: second source value {c['value']:g} is not in its excerpt: \"{c['excerpt'][:60]}\"", d["slide_id"])
        if abs(c["value"] - d["value"]) > 0.02 * max(abs(c["value"]), abs(d["value"])) and not c.get("note"):
            out("V-06", "warn", f"{d['id']} = {d['value']:g} but {c['source_id']} says {c['value']:g}; say in note which one you use and why (graded C until then)", d["slide_id"])
    if spec["mode"] == "deck_deep" and d["id"] in lead_refs and src.get("kind") == "web" and not d.get("corroboration"):
        single.append(d["id"])
if spec["mode"] == "deck_deep":
    for sid_, ids in unchecked.items():
        out("V-05", "warn", f"{len(ids)} number(s) from web source {sid_} not re-checked; run verify.py before rendering ({', '.join(ids[:4])}{'…' if len(ids) > 4 else ''})")
    if single:
        out("V-06", "warn", f"{len(single)} title or exec summary number(s) rest on one source ({', '.join(single[:6])}{'…' if len(single) > 6 else ''}); "
            "find a second independent source (corroboration) or keep grade B")
# ---- deck_deep: seven-step problem solving and long-deck grammar ----------------------------
def _norm(t):
    return re.sub(r"[^a-z0-9%$.]+", " ", (t or "").lower()).strip()


def _leaf_slides(tree_id):
    return [s for s in spec["slides"] if s["role"] == "content" and tree_id in _as_list(s.get("tree_node"))]


def _as_list(x):
    return x if isinstance(x, list) else ([x] if x else [])


if any(s["role"] == "problem_statement" for s in spec["slides"]) and not spec.get("problem"):
    out("P-01", "fail", "problem_statement slide but no problem in the spec; it is drawn from spec.problem")
if spec["mode"] == "deck_deep":
    pr = spec.get("problem") or {}
    # P-01: the problem definition worksheet is complete
    for k in ("decision_maker", "deadline", "statement"):
        if not str(pr.get(k) or "").strip():
            out("P-01", "fail", f"problem.{k} is empty; settle it at checkpoint 1")
    if not [c for c in pr.get("success_criteria", []) if c.strip()]:
        out("P-01", "fail", "problem.success_criteria is empty; how will the decision maker judge the answer?")
    oda = pr.get("one_day_answer") or {}
    for k in ("situation", "complication", "resolution"):
        if not str(oda.get(k) or "").strip():
            out("P-01", "fail", f"one_day_answer.{k} is empty; the one-day answer has exactly three parts")
    st = pr.get("statement", "")
    if st and not re.search(r"\d|\bby\b|\bwithin\b|\bbefore\b|\buntil\b|\bnext\b", st, re.I):
        out("P-01", "warn", f"problem statement has no time frame or number; make it measurable and time-bound: \"{st[:60]}\"")

    tree = {n["id"]: n for n in spec.get("issue_tree", [])}
    kids = {}
    for n in tree.values():
        if n.get("parent"):
            if n["parent"] not in tree:
                out("T-01", "fail", f"issue node {n['id']} has unknown parent {n['parent']}")
            kids.setdefault(n["parent"], []).append(n["id"])

    def cut(i):  # a node is pruned when it or any ancestor has a cut_reason
        seen = set()
        while i in tree and i not in seen:
            seen.add(i)
            if tree[i].get("cut_reason"):
                return True
            i = tree[i].get("parent")
        return False
    kept = {i for i in tree if not cut(i)}
    level1 = [i for i in tree if not tree[i].get("parent")]
    kept1 = [i for i in level1 if i in kept]
    leaves = [i for i in kept if not [k for k in kids.get(i, []) if k in kept]]
    # T-01: 3–5 level-1 branches = sections = exec summary items, each a hypothesis
    if not 3 <= len(kept1) <= 5:
        out("T-01", "fail", f"issue tree has {len(kept1)} kept level-1 branches; want 3–5 (they become the sections)")
    secs = spec.get("sections", [])
    top_secs = [sc for sc in secs if not sc.get("parent_id")]
    by_node = {}
    for sc in top_secs:  # sections without tree_node are context or how to make it happen
        if sc.get("tree_node") and sc["tree_node"] not in tree:
            out("T-01", "fail", f"section {sc['id']} tree_node {sc['tree_node']} is not in issue_tree")
        elif sc.get("tree_node"):
            by_node.setdefault(sc["tree_node"], []).append(sc["id"])
    for i in kept1:
        if len(by_node.get(i, [])) != 1:
            out("T-01", "fail", f"level-1 branch {i} ('{tree[i].get('label') or tree[i]['hypothesis'][:30]}') maps to {len(by_node.get(i, []))} sections (want exactly 1)")
    extra = [sc for sc in top_secs if sc.get("tree_node") in tree and sc["tree_node"] not in kept1]
    for sc in extra:
        out("T-01", "fail", f"section {sc['id']} answers {sc['tree_node']}, which is pruned or not a level-1 branch")
    n_exec = len(spec["storyline"]["exec_summary"])
    if n_exec != len(top_secs):
        out("T-01", "warn", f"{n_exec} exec summary items for {len(top_secs)} sections; one bold bullet per section (R2)")
    for n in tree.values():
        if len(n["hypothesis"].split()) < 5:
            out("T-01", "warn", f"issue node {n['id']} reads like a label ('{n['hypothesis']}'); write a testable hypothesis sentence")
    codes = {}
    for i in kept:
        c = tree[i].get("code")
        if not c:
            out("T-02", "fail", f"kept issue node {i} has no code ('2a'); evidence titles start with it")
        elif c in codes:
            out("T-02", "fail", f"code {c} used by both {codes[c]} and {i}")
        else:
            codes[c] = i
    # step 3: every leaf is scored; big but unmovable levers are cut on purpose
    for i in leaves:
        pri = tree[i].get("priority")
        if not pri:
            out("T-02", "warn", f"leaf {i} has no priority (importance × influence)")
        elif pri["importance"] == "low" or pri["influence"] == "low":
            out("T-02", "warn", f"leaf {i} scores {pri['importance']} importance / {pri['influence']} influence; cut it (cut_reason) or say why it stays")
    cut_nodes = [i for i in tree if tree[i].get("cut_reason")]
    listed = {x for s in spec["slides"] if s["role"] == "backup" for x in _as_list(s.get("tree_node"))}
    for i in cut_nodes:
        if i not in listed:
            out("T-02", "warn", f"pruned node {i} is on no appendix slide; list it on 'what we did not pursue' (tree_node) with its reason")
    for s in spec["slides"]:
        for x in _as_list(s.get("tree_node")):
            if x not in tree:
                out("T-02", "fail", f"tree_node {x} is not in issue_tree", s["id"])
            elif s["role"] == "content" and x not in leaves:
                out("T-02", "fail", f"evidence slide proves {x}, which is {'pruned' if x not in kept else 'not a leaf'}", s["id"])
            elif s["role"] == "content" and tree[x].get("code"):
                c = tree[x]["code"]
                lm_ = s.get("lead_message") or {}
                # the renderer writes "2a:" from tree_node when prefix is omitted
                if "prefix" in lm_ and not re.match(rf"\s*{re.escape(c)}\b", lm_["prefix"] + " " + lm_.get("text", "")):
                    out("T-02", "fail", f"title prefix '{lm_['prefix']}' is not its code '{c}:'; omit prefix to have it generated", s["id"])
    # T-03: every kept leaf has at least one evidence slide and a workplan
    for i in leaves:
        if not _leaf_slides(i):
            out("T-03", "fail", f"leaf {i} ('{tree[i]['hypothesis'][:40]}') has no evidence slide (tree_node)")
        wp = tree[i].get("workplan") or {}
        if not (wp.get("analysis") and wp.get("exhibit")):
            out("T-03", "warn", f"leaf {i} has no workplan analysis and dummied exhibit (step 4)")
    lead_ids = {sc.get("lead_slide") for sc in secs}
    for s in content:
        if not s.get("tree_node") and s["id"] not in lead_ids and s.get("status") != "ghost" and s.get("archetype") != "statement":
            sec = next((sc for sc in secs if sc["id"] == s.get("section_id")), {})
            if sec.get("tree_node"):
                out("T-03", "warn", "evidence slide in a tree section has no tree_node; which leaf does it prove?", s["id"])
    # T-04: findings rewrite titles
    for i in leaves:
        f = tree[i].get("finding")
        sl = _leaf_slides(i)
        if not f:
            if sl and all(s["status"] in ("filled", "qa_passed") for s in sl):
                out("T-04", "warn", f"leaf {i} has filled slides but no finding; record confirmed / revised / refuted")
            continue
        if f["verdict"] in ("refuted", "revised"):
            h = _norm(tree[i]["hypothesis"])
            for s in sl:
                if _norm(s["lead_message"]["text"]) == h:
                    out("T-04", "fail", f"leaf {i} was {f['verdict']} but the title still states the original hypothesis; rewrite it to what the data shows", s["id"])
            if not f.get("note"):
                out("T-04", "warn", f"leaf {i} was {f['verdict']}; say in finding.note what the data showed")

    # L-01: tiny front matter; every section opens with a divider and a lead slide
    order = spec["slides"]
    first_nav = next((k for k, s in enumerate(order) if s["role"] in ("section_divider", "agenda_tracker") and s.get("section_id")), None)
    front = order[:first_nav] if first_nav is not None else []
    if first_nav is None:
        out("L-01", "fail", "no section dividers; a long deck repeats the agenda before each section (R3)")
    elif len(front) > 4:
        out("L-01", "fail", f"{len(front)} slides before the first section; keep the front matter to 4 (cover, context, exec summary, agenda)")
    pos = {s["id"]: k for k, s in enumerate(order)}
    for sc in secs:
        nav = [k for k, s in enumerate(order) if s["role"] in ("section_divider", "agenda_tracker") and s.get("section_id") == sc["id"]]
        if not nav:
            out("L-01", "fail", f"section {sc['id']} ('{sc['title'][:30]}') has no divider")
            continue
        ls = sc.get("lead_slide")
        if not ls:
            if sc.get("tree_node"):
                out("L-01", "fail", f"section {sc['id']} has no lead_slide (its answer + the index of its leaves)")
            continue
        if ls not in slides or slides[ls]["role"] != "content":
            out("L-01", "fail", f"section {sc['id']} lead_slide {ls} is not a content slide")
            continue
        nxt = next((s for s in order[nav[0] + 1:] if s["role"] == "content"), None)
        if not nxt or nxt["id"] != ls:
            out("L-01", "warn", f"lead slide {ls} is not the first content slide after the section {sc['id']} divider")
        if slides[ls].get("tree_node"):
            out("L-01", "warn", f"lead slide {ls} carries a tree_node; it indexes the section, it does not prove one leaf", ls)
    n_all = len(order)
    if not 30 <= n_all <= 60:
        out("L-01", "warn", f"deck_deep has {n_all} slides; aim for 30–40 (up to 60)")
    # L-02: long sections split into sub-sections
    sec_of = {}
    cur = None
    for s in order:
        if s["role"] in ("section_divider", "agenda_tracker") and s.get("section_id"):
            cur = s["section_id"]
        if s["role"] == "backup":
            break
        if cur:
            sec_of.setdefault(s.get("section_id") or cur, []).append(s["id"])
    parent = {sc["id"]: sc.get("parent_id") for sc in secs}
    has_sub = {p for p in parent.values() if p}
    for sid_, ids in sec_of.items():
        size = len(ids) + sum(len(sec_of.get(c, [])) for c, p in parent.items() if p == sid_)
        if size > 20 and sid_ not in has_sub and not parent.get(sid_):
            out("L-02", "warn", f"section {sid_} runs {size} slides; split it into sub-sections (parent_id) with their own lead slide")
    # L-03: appendix share and order
    dt = (spec.get("meta") or {}).get("deck_type", "client_diagnostic")
    n_back = sum(1 for s in order if s["role"] == "backup")
    share = n_back / n_all if n_all else 0
    hi = 0.55 if dt == "policy_analysis" else 0.30
    lo = 0 if dt == "research_report" else 0.15
    if not lo <= share <= hi:
        out("L-03", "warn", f"appendix is {share:.0%} of the deck ({n_back} of {n_all}); a {dt.replace('_', ' ')} runs {lo:.0%}–{hi:.0%}")
    sec_rank = {sc["id"]: k for k, sc in enumerate(secs)}
    def _sec(sid_):
        s = slides.get(sid_) or {}
        return s.get("section_id") or (slides.get(s.get("backup_of")) or {}).get("section_id")
    ranks = [sec_rank[_sec(s["id"])] for s in order if s["role"] == "backup" and _sec(s["id"]) in sec_rank]
    if any(b < a for a, b in zip(ranks, ranks[1:])):
        out("L-03", "warn", "appendix slides do not follow the order of the main sections")
    # L-04: how to make it happen comes last
    act = re.compile(r"\b(?:make it happen|implement\w*|roadmap|next steps?|way forward|plan)\b|실행|로드맵", re.I)
    for k, sc in enumerate(top_secs):
        if act.search(sc["title"] + " " + sc.get("tracker_label", "")) and k != len(top_secs) - 1:
            out("L-04", "warn", f"section {sc['id']} ('{sc['title'][:30]}') is about implementation but is not the last section")
    if dt == "client_diagnostic" and top_secs and not act.search(top_secs[-1]["title"] + " " + top_secs[-1].get("tracker_label", "")):
        out("L-04", "warn", "a client diagnostic ends on how to make it happen (plan, owners, next steps); the last section is not that")
# DA: decision audit (Step 2b of SKILL.md) for full and deep decks
if spec["mode"] in ("deck_detailed", "deck_deep") and not spec.get("compile"):  # a compiled deck carries its own analysis
    au = spec.get("decision_audit")
    if not au:
        out("DA-01", "fail", "no decision_audit: test the recommendation against constraints, the strongest alternative and its failure threshold (SKILL.md Step 2b)")
    else:
        def _txt(x):
            return str(x or "").strip()
        def _ids(item, rule, what):
            tri = item.get("triage")
            sids = item.get("slide_ids") or []
            if tri in ("body", "backup") and not sids:
                out(rule, "fail", f"{what} is triaged '{tri}' but lists no slide_ids; name the slides that carry it")
            for sid_ in sids:
                if sid_ != "es" and sid_ not in slides:
                    out(rule, "fail", f"{what} points to unknown slide {sid_}")
                elif tri == "backup" and sid_ in slides and slides[sid_]["role"] != "backup":
                    out(rule, "warn", f"{what} is triaged 'backup' but slide {sid_} is not a backup slide")
        if not au.get("constraints"):
            out("DA-01", "fail", "decision_audit.constraints is empty; list every binding constraint and known cost")
        for k, cn in enumerate(au.get("constraints") or []):
            if cn.get("reflected") is False and not _txt(cn.get("effect")):
                out("DA-01", "fail", f"constraint '{_txt(cn.get('item'))[:50]}' is left out of the headline; say its effect and where the deck says so")
            for sid_ in cn.get("slide_ids") or []:
                if sid_ != "es" and sid_ not in slides:
                    out("DA-01", "fail", f"constraint '{_txt(cn.get('item'))[:40]}' points to unknown slide {sid_}")
        alts = au.get("alternatives") or []
        if not alts:
            out("DA-02", "fail", "decision_audit.alternatives is empty; test the strongest option a sceptic would propose")
        for al in alts:
            if not _txt(al.get("why")):
                out("DA-02", "fail", f"alternative '{_txt(al.get('option'))[:50]}' has no reason")
            _ids(al, "DA-02", f"alternative '{_txt(al.get('option'))[:40]}'")
        ft = au.get("failure_threshold") or {}
        if not (_txt(ft.get("driver")) and _txt(ft.get("threshold"))):
            out("DA-03", "fail", "decision_audit.failure_threshold needs the driver and the value where the answer flips")
        else:
            _ids(ft, "DA-03", "failure threshold")
        cs = au.get("consistency") or {}
        if cs.get("holds") is False and not _txt(cs.get("fix")):
            out("DA-04", "fail", "the governing thought does not hold with every constraint in; say how the wording changed (consistency.fix)")
        def _main_ids(sids):
            return [x for x in sids if x == "es" or (x in slides and slides[x]["role"] not in ("backup",))]
        cases = au.get("cases") or {}
        if not (_txt(cases.get("base")) and _txt(cases.get("stress"))):
            out("DA-05", "fail", "decision_audit.cases needs the headline number in a base and a stress case")
        elif not _main_ids(cases.get("slide_ids") or []):
            out("DA-05", "fail", "the base and stress case are not on any main-deck slide (cases.slide_ids)")
        gates = au.get("gates") or []
        if not 2 <= len(gates) <= 5:
            out("DA-06", "fail", f"{len(gates)} decision gates; want 2–5 (metric, threshold, when, response) from the failure threshold and key risks")
        for g in gates:
            miss = [k for k in ("metric", "threshold", "when", "response") if not _txt(g.get(k))]
            if miss:
                out("DA-06", "fail", f"gate '{_txt(g.get('metric'))[:40]}' lacks {', '.join(miss)}")
            if not _main_ids(g.get("slide_ids") or []):
                out("DA-06", "fail", f"gate '{_txt(g.get('metric'))[:40]}' is on no main-deck slide; gates go on the plan or next-steps slides")
            elif not re.search(r"\d", _txt(g.get("threshold"))):
                out("DA-06", "warn", f"gate '{_txt(g.get('metric'))[:40]}' has no number in its threshold")
        gap = au.get("gap")
        if gap is not None:
            cl = gap.get("closers") or []
            if not cl:
                out("DA-07", "fail", "the base case misses a target (gap) but no sized option closes it; size the options or say what target the evidence supports")
            elif not any(x.get("recommended") for x in cl):
                out("DA-07", "warn", "gap.closers: mark the option you recommend")
            for x in cl:
                if not _main_ids(x.get("slide_ids") or []):
                    out("DA-07", "fail", f"gap closer '{_txt(x.get('option'))[:40]}' is on no main-deck slide")
        if not [s for s in au.get("alternatives") or [] if s.get("triage") == "body"] and ft.get("triage") != "body":
            out("DA-04", "warn", "no audit finding reaches the main deck; check that the strongest alternative or the failure threshold really does not bear on the decision")
# CP: compiled decks (references/compile.md)
cp = spec.get("compile")
if cp:
    units = cp.get("units") or []
    if not units:
        out("CP-01", "fail", "compile.units is empty; inventory the source's decision units before mapping")
    for u in units:
        sids = u.get("slide_ids") or []
        unknown = [x for x in sids if x != "es" and x not in slides]
        if unknown:
            out("CP-01", "fail", f"unit {u.get('id')} points to unknown slide(s) {', '.join(unknown)}")
        if u.get("critical"):
            main_ids = [x for x in sids if x == "es" or (x in slides and slides[x]["role"] != "backup")]
            if not main_ids:
                out("CP-01", "fail", f"critical unit {u.get('id')} ('{str(u.get('text'))[:50]}') is on no main-deck slide")
        elif not sids:
            out("CP-01", "warn", f"unit {u.get('id')} ('{str(u.get('text'))[:50]}') is on no slide; carry it or say why it was left out")
    for ut in cp.get("untraceable") or []:
        if ut.get("data_point_id") not in dps:
            out("CP-02", "fail", f"untraceable entry names unknown data point {ut.get('data_point_id')}")
        elif ut.get("critical") and not str(ut.get("ack") or "").strip():
            out("CP-02", "fail", f"critical number {ut.get('data_point_id')} cannot be traced to the evidence or recomputed; ask the user and record the answer in ack")
    for k, co in enumerate(cp.get("corrections") or []):
        lacking = [x for x in ("source_loc", "was", "now", "why", "evidence") if not str(co.get(x) or "").strip()]
        if lacking:
            out("CP-03", "fail", f"correction {k + 1} needs {', '.join(lacking)}; a correction must show the evidence for the error")
        aff = co.get("affects") or []
        if not aff:
            out("CP-03", "fail", f"correction {k + 1} lists no affected slides; name every slide that carries the unit (and 'es' if the summary does), then re-read them together")
        bad = [x for x in aff if x != "es" and x not in slides]
        if bad:
            out("CP-03", "fail", f"correction {k + 1} affects unknown slide(s) {', '.join(bad)}")
        u = next((u for u in units if u.get("id") == co.get("unit_id")), None)
        if u and aff:
            missed = [x for x in u.get("slide_ids") or [] if x not in aff]
            if missed:
                out("CP-03", "fail", f"correction {k + 1} changes unit {u.get('id')} but leaves out slide(s) {', '.join(missed)} that carry it")
    ck = cp.get("check")
    n_crit = sum(1 for u in units if u.get("critical"))
    if not ck:
        out("CP-04", "fail", "compile.check is missing; read the deck against every critical unit before rendering")
    elif ck.get("critical_units") != n_crit or ck.get("preserved", 0) < n_crit:
        out("CP-04", "fail", f"compile.check: {ck.get('preserved')} of {n_crit} critical units preserved (check says {ck.get('critical_units')}); fix the losses")
fails = [r for r in results if r[1] == "fail"]; warns = [r for r in results if r[1] == "warn"]
for rule, st, sid, det in results:
    if st != "pass" or rule == "schema":
        print(f"[{st.upper():4s}] {rule:7s} {('slide ' + sid) if sid else '':10s} {det}")
ghost = sum(1 for s in content if s["status"] == "ghost")
print(f"\n{len(content)} content slides ({ghost} ghost) · {len(dps)} data points · {len(srcs)} sources · {len(fails)} fail · {len(warns)} warn")
sys.exit(1 if fails else 0)
