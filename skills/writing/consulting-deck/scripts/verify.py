"""Second-pass source check (V-05): open every web source again and look for each excerpt on the page.

Usage: python verify.py <spec.json> [--write] [--only-key] [--timeout 20]

For each web data point with an excerpt, the page (HTML, PDF, XLSX or CSV) is fetched and the excerpt
searched for, first verbatim (case and whitespace ignored), then as a near match around the excerpt's
figures (tables and PDFs often extract with different spacing). Results:
  match        the excerpt is on the page
  not_found    the page opened but the excerpt is not on it (quoted wrongly, or the page changed)
  unreachable  the page could not be opened or read
--write stores them in each data point's "verified" ({result, at, by: "verify.py"}) and keeps any
"verifier" or "user" result already there. Exit code 1 if anything is not_found.
"""
import argparse, datetime, difflib, functools, html, io, json, re, sys, urllib.request

UA = "Mozilla/5.0 (compatible; source-verify/1.0)"


def fetch(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(), (r.headers.get("Content-Type") or "").lower()


def page_text(body, ctype, url):
    u = url.lower().split("?")[0]
    if "pdf" in ctype or u.endswith(".pdf") or body[:5] == b"%PDF-":
        try:
            import pymupdf
        except ImportError:
            try:
                import fitz as pymupdf
            except ImportError:
                pymupdf = None
        if pymupdf:
            doc = pymupdf.open(stream=body, filetype="pdf")
            return " ".join(p.get_text() for p in doc)
        try:
            from pypdf import PdfReader
            return " ".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(body)).pages)
        except ImportError:
            raise RuntimeError("PDF needs pymupdf or pypdf (pip install pymupdf)")
    table = "csv" in ctype or u.endswith(".csv")  # some sites send it with the content type of Excel
    if body[:4] == b"PK\x03\x04" or not table and ("spreadsheet" in ctype or "excel" in ctype or u.endswith((".xlsx", ".xlsm"))):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(body), read_only=True, data_only=True)
        return [[["" if c is None else str(c) for c in row] for row in ws.iter_rows(values_only=True)] for ws in wb.worksheets]
    if table:
        import csv
        return [list(csv.reader(io.StringIO(body.decode("utf-8", errors="replace"))))]
    if u.endswith(".xls"):
        raise RuntimeError("legacy .xls cannot be read; open it and confirm by hand")
    text = body.decode("utf-8", errors="replace")
    text = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?i)<sup\b[^>]*>", "\x1f", text)  # for _SUP_NOTE; norm() makes it a space
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return html.unescape(text)


def norm(t):
    t = t.replace("|", " ")  # excerpts copied from a reader's markdown table
    t = t.replace(" ", " ").replace("’", "'").replace("“", '"').replace("”", '"').replace("–", "-").replace("—", "-")
    t = t.replace("−", "-").replace("...", "…")
    return re.sub(r"\s+", " ", t).strip().lower()


def _cell(t):
    """A cell or a label as norm() writes it, but "1,000" and "1000.0" are "1000", and ".5" is "0.5"."""
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))|(?<=\d)\.0+(?![\d.])", "", norm(t))
    return re.sub(r"(?<![\w.])\.(?=\d)", "0.", t)


def _words(t):
    """The words and the numbers of a label: "-5%" is not "5%", and "0.5" is not "5.0", but "10% -19%" is "10%-19%"."""
    t = re.sub(rf"-{_MONEY}\s?(?=\d)", "-", _cell(t))  # "-$5" is -5
    words = re.findall(r"(?:(?<![\w.)%])(?<![\d%]\s)-)?\d+(?:\.\d+)*|[a-z0-9]+", t)
    return set(words) - {"the", "a", "an", "of", "in", "or", "and", "to", "for", "this", "its"}


_MARK = re.compile(r"(?:[(\[]\d\d?[)\]]|(?<=[a-z]{3})\d\d?)$")  # the mark of a footnote at the end of a cell: "Sales (2)", "Sales [2]", "Sales2"


@functools.lru_cache(maxsize=None)  # a deck can have many excerpts from one sheet
def _row(cells):
    """The cells of a row, and the words of the row."""
    return [_cell(c) for c in cells], _words(" ; ".join(cells))


def _fit(label, w, cells, words):
    """How well a label with the words w fits a row: 2 for an entire cell, else the part of its words that the row has.
    An entire cell fits better than words: "Total" is also in "Total cost", and the state "IN" has no words here."""
    if label in cells:
        return 2
    number, same = lambda ws: any(re.search(r"\d", n) for n in ws), len(w & words) / max(len(w), 1)  # also "q3" and "fy25"
    if number(w - words):  # "at least 100 workers" is not "at least 500 workers"
        return 0
    if same >= 0.7 and number(w):  # also when another cell of the row has a 100; and "Scope 1" is not "Scope 1 and 2"
        near = max((_words(_MARK.sub("", c)) for c in cells), key=lambda c: len(c & w))
        if number(near - w):
            return 0
    return same


def find_in_table(excerpt, sheets):
    """Table-cell excerpts ('Q7 "question", answer "Yes"; column 202524 = "17.3%"'): the row that fits the
    quoted row labels best holds the value (under the named column, when given). Labels may be reworded on
    the live file (most words of each one are in the row); the column name and the value may not."""
    m = re.search(r'(?:column\s+([^;=]+?)\s*)?=\s*"([^"]+)"\s*$', excerpt.strip(), re.I)
    if not m:
        return None
    col, val = _cell(m.group(1) or "").strip('"'), _cell(m.group(2))
    labels = [(_cell(t), _words(t)) for t in re.findall(r'"([^"]+)"', excerpt[:m.start()])]
    found, best = [0], [0]  # how well the labels fit the best row that holds the value, and the best row of all
    for sheet in sheets:
        rows = [_row(tuple(r)) for r in sheet]
        head = next((cells for cells, _ in rows[:15] if col in cells), None) if col else None
        if col and not head:
            continue
        for cells, words in rows:
            fit = sorted(_fit(t, w, cells, words) for t, w in labels) or [2]  # the label that fits worst decides, then the next one
            best = max(best, fit)
            if val in (cells[head.index(col):][:1] if head else cells):
                found = max(found, fit)
    return found[0] >= 0.7 and found == best


_ONE = "one|two|three|four|five|six|seven|eight|nine"
_WORD = rf"(?:twen|thir|for|fif|six|seven|eigh|nine)ty(?:[\s\u2010\u2011-]\s?(?:{_ONE}))?|{_ONE}|ten|eleven|twelve|(?:thir|four|fif|six|seven|eigh|nine)teen"
_MONEY = r"[$£¥\u20a0-\u20cf]"  # a currency sign
# a complete figure, with the sign, the currency, the percent sign, and the scale beside it: 1,120, -12.5%, $1.2 million, three hundred
_FIGURE = re.compile(rf"(?:(?:(?<![\w%)-])-)?(?:{_MONEY}\s?)?\.?\d+(?:[.,]\d+)*|\b(?:{_WORD})\b)"
                     r"(?:\s?(?:%|(?:percent|hundred|thousand|million|billion|trillion)(?![a-z])|(?:mn|mm|bn|tn|[kmbt])(?![a-z\d]|&[a-z])))?")
# the number of a footnote: "(1.14%)10 remained", "in the survey.1 The", "small firms3 fell", "small firms [3] fell"
_NOTE = re.compile(r"(?:(?<=[)%])|(?<=[A-Za-z)%]\.)|(?<=[A-Za-z)%]\.[\"\u201d]))\d\d?(?![\w%]|[.,]\d)"
                   r"|(?<=[a-z]{3})\d\d?(?=\s[a-z])|\s?\[\d\d?\](?!\d)")
# "small firms<sup>3</sup> fell", where page_text() writes \x1f for the tag; but "$9<sup>99</sup>" is a price, and 10<sup>6</sup> is a number
_SUP_NOTE = re.compile(rf"(?<!{_MONEY}\d{{4}})(?<!{_MONEY}\d{{4}}\.)(?:(?<![\d\s])(?<!\d\.)|(?<=\b(?:19|20)\d\d)|(?<=\b(?:19|20)\d\d\.))\s*\x1f\s*[\[(]?\d\d?[\])]?(?![\w%]|[.,]\d)")


# a loss, as accounts write it: "($97 million)", "( 97 )"; but "(2025)" is a year
_LOSS = re.compile(rf"\((?=\s?(?!-|(?:19|20)\d\d\s?\))(?:{_FIGURE.pattern})\s?\))\s?")


def find(excerpt, page):
    """'match' when the excerpt is on the page verbatim or nearly (≥ 0.85 similar around one of its figures)."""
    if isinstance(page, list):  # spreadsheet: list of sheets of rows
        got = find_in_table(excerpt, page)
        if got is not None:
            return got
        page = " ".join(" ".join(r) for rows in page for r in rows)
    e, no_notes = norm(excerpt), _SUP_NOTE.sub(" ", _NOTE.sub("", page))
    for year in re.findall(r"\b((?:19|20)\d\d)(?:\.\s|\W*$)", excerpt):  # a sentence ends with it: "in 2025.3 The", but not "$1999.99" or "2023.5 MW"
        no_notes = re.sub(rf"(?<!{_MONEY}{year}\.)(?<=\b{year}\.)\d\d?(?![\w%]|[.,]\d|\s+(?:[a-z]|(?i:thousand|million|billion|trillion)))", "", no_notes)  # not "2025.3 million"
    return _find(e, norm(page)) or _find(e, norm(no_notes))


def _find(e, p):
    """True when the excerpt e is on the page p; norm() made both."""
    # Each figure becomes one character, so "12" is not in "12.5", "120", or "1,120", and "$1.2 million" is not almost
    # "$1.2 billion". No page has a lone surrogate, and "\0" is a figure that the excerpt does not have.
    e, p = (_LOSS.sub("(-", t) for t in (e, p))
    complete = lambda figure: re.sub(r"\s|(?<=[a-z])\W+(?=[a-z])", "", figure)  # "twenty five" is "twenty-five"
    nums = sorted(dict.fromkeys(map(complete, _FIGURE.findall(e))), key=len, reverse=True)
    nums = {n: chr(0xD800 + i) for i, n in enumerate(nums)}
    e, p = (_FIGURE.sub(lambda m: nums.get(complete(m[0]), "\0"), t) for t in (e, p))

    def figures(t):
        return [c for c in t if c in nums.values()]

    if e in p:
        return True
    # ellipses in a quote: every fragment must be on the page, in the same order; a short one can be there by chance, so
    # it must also be close to its neighbors
    frags = [f for f in (part.strip(" .,;:()[]\"'") for part in e.split("…")) if f]
    if len(frags) > 1:
        gaps = [".{0,300}?" if min(len(a), len(b)) <= 12 else ".*?" for a, b in zip(frags, frags[1:])]
        quote = "".join(re.escape(f) + gap for f, gap in zip(frags, gaps + [""]))
        return all(f in p for f in frags) and bool(re.search(quote, p))
    for a in ([c for n, c in nums.items() if len(n) >= 2] or list(nums.values()))[:3]:
        for m in list(re.finditer(a, p))[:200]:
            # the text around the figure, up to the next figure that the excerpt does not have
            before, after = p[max(0, m.start() - len(e)):m.start()], p[m.start():m.end() + len(e)]
            win = before.rpartition("\0")[2] + after.partition("\0")[0]
            if not all(c in win for c in nums.values()):
                continue
            blocks = difflib.SequenceMatcher(None, e, win, autojunk=False).get_matching_blocks()
            if sum(b.size for b in blocks) < 0.85 * len(e):
                continue
            # spacing and wording may differ, figures may not: the passage has the same ones in the same order
            at = [b for b in blocks if figures(e[b.a:b.a + b.size])]
            if at and figures(win[at[0].b:at[-1].b + at[-1].size]) == figures(e):
                return True
    return False


def key_refs(spec):
    def refs(o):
        if isinstance(o, dict):
            return ([o["data_ref"]] if "data_ref" in o else []) + [r for v in o.values() for r in refs(v)]
        if isinstance(o, list):
            return [r for v in o for r in refs(v)]
        return []
    out = set()
    for s in spec["slides"]:
        if s["role"] == "content":
            out |= set(refs(s.get("lead_message") or {}))
    return out | set(refs(spec["storyline"].get("exec_summary", [])))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--write", action="store_true", help="store results in the spec")
    ap.add_argument("--only-key", action="store_true", help="only numbers in titles and the exec summary")
    ap.add_argument("--timeout", type=float, default=20)
    a = ap.parse_args()
    spec = json.load(open(a.spec))
    srcs = {s["id"]: s for s in spec.get("sources", [])}
    key = key_refs(spec)
    today = datetime.date.today().isoformat()
    todo = {}
    for d in spec.get("data_points", []):
        s = srcs.get(d.get("source_id"), {})
        if s.get("kind") != "web" or not s.get("url") or not d.get("excerpt") or d.get("estimate"):
            continue
        if a.only_key and d["id"] not in key:
            continue
        if (d.get("verified") or {}).get("by") in ("verifier", "user"):
            continue  # a person or an independent verifier already read the page
        todo.setdefault(s["id"], []).append(d)
    counts = {"match": 0, "not_found": 0, "unreachable": 0}
    for sid, items in todo.items():
        url = srcs[sid]["url"]
        try:
            body, ctype = fetch(url, a.timeout)
            page = page_text(body, ctype, url)
            err = None
        except Exception as ex:  # network, HTTP status, unreadable format
            page, err = None, f"{type(ex).__name__}: {str(ex)[:80]}"
        print(f"{sid}  {url[:90]}" + (f"  [{err}]" if err else ""))
        for d in items:
            res = "unreachable" if page is None else ("match" if find(d["excerpt"], page) else "not_found")
            counts[res] += 1
            mark = {"match": "ok ", "not_found": "!! ", "unreachable": "?? "}[res]
            print(f"   {mark}{d['id']:10s} {res:11s} \"{d['excerpt'][:70]}\"")
            if a.write:
                d["verified"] = {"result": res, "at": today, "by": "verify.py"} | ({"note": err} if err else {})
    if a.write:
        raw = open(a.spec).read()
        indent = 1 if re.search(r'^\{\n "', raw) else 2
        with open(a.spec, "w") as f:
            json.dump(spec, f, indent=indent, ensure_ascii=False)
            f.write("\n")
    print(f"\n{counts['match']} match · {counts['not_found']} not found · {counts['unreachable']} unreachable"
          + ("" if a.write else "  (dry run; --write stores the results)"))
    sys.exit(1 if counts["not_found"] else 0)


if __name__ == "__main__":
    main()
