import datetime
"""Excel import/export: question uploads, answers for Claude, and Claude's evaluations."""
import io, os, re, json, hashlib, datetime
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from . import db, content

QCOLS = ["Subject", "Topic", "Assessment Code", "Assessment Title", "Type", "Time Limit (min)", "Section", "Q No", "Question Type", "Shared Text",
         "Question", "Option A", "Option B", "Option C", "Option D", "Answer / Mark Scheme", "Marks", "Images", "Answer Images", "Table", "Year", "Question UID"]
TYPES = {"activity": "Activity", "homework": "Homework", "quiz": "Quiz", "practice test": "Practice Test", "test": "Practice Test", "practice": "Practice Test"}
F = "Arial"
HEAD = PatternFill("solid", fgColor="1C3F94"); FILL = PatternFill("solid", fgColor="FFF3A3"); EX = PatternFill("solid", fgColor="EEF2FA")
THIN = Side(style="thin", color="B7C3DA"); BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

def _style_header(ws, ncols, row=1):
    for c in range(1, ncols + 1):
        cell = ws.cell(row=row, column=c); cell.font = Font(name=F, bold=True, color="FFFFFF"); cell.fill = HEAD
        cell.alignment = Alignment(wrap_text=True, vertical="center"); cell.border = BOX

def _body(ws, first_row, ncols, widths):
    for i, w in enumerate(widths, 1): ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=first_row, max_col=ncols):
        for cell in row:
            cell.font = Font(name=F, size=10); cell.alignment = Alignment(wrap_text=True, vertical="top"); cell.border = BOX

def _instructions(ws, title, lines):
    ws["A1"] = title; ws["A1"].font = Font(name=F, bold=True, size=14, color="1C3F94")
    for i, l in enumerate(lines, 3):
        ws.cell(row=i, column=1, value=l).font = Font(name=F, size=11, bold=l.endswith(":"))
        ws.cell(row=i, column=1).alignment = Alignment(wrap_text=True, vertical="top")
    ws.column_dimensions["A"].width = 120

def _media_name(data, ext):
    return hashlib.sha1(data).hexdigest()[:16] + ext

# ---------------------------------------------------------------- question template
def question_template():
    wb = Workbook(); ins = wb.active; ins.title = "How to fill this in"
    _instructions(ins, "Question upload template", [
        "One row per question. Rows with the same Subject and Assessment Code make one assessment (activity, homework, quiz or practice test).",
        "Fill in the columns on the Questions sheet. The first data row is an example: replace or delete it.",
        "Columns:",
        "Subject, Topic: e.g. Chemistry, 'Volume and temperature'. New subjects and topics are created automatically.",
        "Assessment Code, Assessment Title: e.g. 'Homework 14A', 'More volume practice'. Only needed on the first row of each assessment.",
        "Type: Activity, Homework, Quiz or Practice Test.   Time Limit (min): optional; leave blank for no timer.",
        "Section: the part of the topic the question tests (used for the weak-areas reports), e.g. 'Reading scales'.",
        "Q No: e.g. Q1, Q2a.   Question Type: MCQ, Text, Gap or Table.   Marks: a number.",
        "Shared Text: optional text shown once above a group of sub-questions (e.g. the data that Q3a, Q3b and Q3c all use).",
        "Option A to D and Answer: for MCQ write the correct letter (A, B, C or D) in Answer / Mark Scheme.",
        "Answer / Mark Scheme: for other questions, the model answer and how the marks are given. The student never sees this column.",
        "Question UID: the question's permanent ID. Keep it for questions already in the portal; leave it empty for new questions (the portal gives them one).",
        "Uploading never changes tests that already exist or anyone's results: a file with an existing Assessment Code becomes a NEW version of that test (the old version and all its results are kept, and an admin can switch back); new codes become new tests.",
        "The same question may carry different marks in different tests; the marks in this file apply only to the test it's listed under.",
        "Images: optional picture file names separated by ';'. Choose the picture files together with this Excel file when you upload.",
        "Table: optional. One line per row, cells separated by |. Start the header line with #. Use _ for a box the student fills in.",
        "   Example:  #Change | Name     then     solid to liquid | _     then     liquid to gas | _",
        "   'note: some text' shows a text box.  'words: a, b, c' shows a word bank.  'img:picture.png' shows a picture inside a cell.",
        "Uploading an assessment code that already exists keeps the old version (and its results) and adds the new one.",
        "Rows whose Subject starts with EXAMPLE are ignored when you upload.",
    ])
    ws = wb.create_sheet("Questions"); ws.append(QCOLS)
    ws.append(["EXAMPLE Chemistry", "Volume and temperature", "Homework 14A", "Reading scales", "Homework", "", "Reading scales", "Q1", "Text", "",
               "A measuring cylinder has numbered lines at 20 cm³ and 30 cm³ with 5 spaces between them. What is one division worth?", "", "", "", "",
               "(30 – 20) ÷ 5 (1) = 2 cm³ (1)", 2, "", "", ""])
    ws.append(["EXAMPLE Chemistry", "Volume and temperature", "Homework 14A", "", "Homework", "", "Changes of state", "Q2", "Table", "",
               "Name each change of state.", "", "", "", "", "melting; freezing (1 each)", 2, "", "", "#Change | Name\nsolid → liquid | _\nliquid → solid | _"])
    ws.append(["EXAMPLE Chemistry", "Volume and temperature", "Homework 14A", "", "Homework", "", "Units", "Q3", "MCQ", "",
               "1 dm³ is the same as…", "10 cm³", "1000 cm³", "100 cm³", "1 cm³", "B", 1, "", "", ""])
    defuse(wb); _style_header(ws, len(QCOLS)); _body(ws, 2, len(QCOLS), [12, 22, 16, 22, 13, 10, 20, 7, 10, 24, 50, 14, 14, 14, 14, 40, 7, 18, 34, 9, 18])
    for r in ws.iter_rows(min_row=2, max_row=4):
        for c in r: c.fill = EX
    ws.freeze_panes = "A2"
    bio = io.BytesIO(); wb.save(bio); return bio.getvalue()

_BAD_CELL = re.compile("[\x00-\x08\x0e-\x1f\ufffe\uffff\ud800-\udfff]")


def cell_text(v):
    """A value a worksheet can hold (V38-B25, SD-031): control characters, U+FFFE and U+FFFF and lone surrogates are dropped (a vertical tab or
    a form feed becomes a line break), so something typed in an answer, a question or a timetable can never stop a workbook being made."""
    if isinstance(v, str): v = _BAD_CELL.sub("", v.replace("\x0b", "\n").replace("\x0c", "\n"))
    return v


def put(ws, values):
    """ws.append for rows that hold the portal's data (see cell_text)."""
    ws.append([cell_text(v) for v in values])


MARKS_TEXT = re.compile(r"\s*([0-9]+(?:\.[0-9]+)?)\s*(?:marks?|points?|pts?)?\s*", re.I | re.ASCII)   # '2', '2.5', '2 marks' (V38-B23)


def _s(v):
    if v is None: return ""
    if isinstance(v, float) and v.is_integer(): v = int(v)
    return str(v).strip()

# Column names Claude (or a person) might use, mapped to the portal's columns
ALIASES = {
    "Subject": ["subject", "subject name"], "Topic": ["topic", "topic name", "unit", "chapter"],
    "Year": ["year", "year group", "school year", "class", "grade", "form"],
    "Assessment Code": ["assessment code", "code", "test code", "sheet code", "assessment id", "id code"],
    "Assessment Title": ["assessment title", "title", "assessment name", "test title", "name of assessment"],
    "Type": ["type", "assessment type", "kind", "category", "activity type"],
    "Time Limit (min)": ["time limit (min)", "time limit", "time (min)", "minutes", "time allowed", "duration", "duration (min)", "time limit (minutes)"],
    "Section": ["section", "skill", "sub-topic", "subtopic", "strand"],
    "Q No": ["q no", "q no.", "question number", "question no", "question no.", "q", "q#", "no", "no.", "number", "qno"],
    "Question Type": ["question type", "format", "answer type", "qtype", "response type"],
    "Shared Text": ["shared text", "stem", "context", "passage", "scenario", "shared stem", "lead-in"],
    "Question": ["question", "question text", "prompt", "question wording"],
    "Option A": ["option a", "a", "choice a", "answer a"], "Option B": ["option b", "b", "choice b", "answer b"],
    "Option C": ["option c", "c", "choice c", "answer c"], "Option D": ["option d", "d", "choice d", "answer d"],
    "Answer / Mark Scheme": ["answer / mark scheme", "mark scheme", "answer", "correct answer", "model answer", "answers", "marking scheme", "answer/mark scheme", "solution"],
    "Marks": ["marks", "mark", "points", "score", "max marks", "maximum marks", "marks available"],
    "Images": ["images", "image", "picture", "pictures", "diagram", "image file", "question images", "question pictures"],
    "Answer Images": ["answer images", "answer image", "answer pictures", "answer picture", "mark scheme images", "mark scheme pictures"], "Table": ["table", "table data", "table text", "grid"],
}
KIND_WORDS = [("practice test", "Practice Test"), ("mock", "Practice Test"), ("exam", "Practice Test"), ("test", "Practice Test"), ("assessment", "Practice Test"),
              ("homework", "Homework"), ("hw", "Homework"), ("quiz", "Quiz"), ("activity", "Activity"), ("worksheet", "Activity"), ("classwork", "Activity"), ("practice", "Practice")]

def _norm(h): return re.sub(r"\s+", " ", (h or "").strip().lower().replace("_", " "))

ALIASES["Question UID"] = {_norm(x) for x in ("Question UID", "UID", "Question ID", "Permanent ID")}      # keeps a question's identity across re-uploads

def _map_headers(cells):
    found = {}
    for i, c in enumerate(cells):
        h = _norm(_s(c))
        for col, names in ALIASES.items():
            if col not in found and h in names: found[col] = i
    return found

def _kind(t):
    t = (t or "").strip().lower()
    for word, k in KIND_WORDS:
        if word in t: return k
    return t.title() or "Activity"

def _mcq_letter(ans, opts):
    a = (ans or "").strip()
    m = re.match(r"^\(?\s*(?:option\s+)?([abcd])\s*\)?(?:[\s:.)\-].*)?$", a, re.I)
    if m: return m.group(1).upper()
    for k, o in zip("ABCD", opts):
        if o and _norm(o) == _norm(a): return k
    return ""

image_size = content.image_size

def parse_questions(xlsx_bytes, default_year="Year 7"):
    """Reads every sheet that looks like a question list. Changes nothing; returns groups, errors and warnings."""
    try: wb = load_workbook(io.BytesIO(xlsx_bytes), data_only=True)
    except Exception: return {"groups": {}, "errors": ["This is not an Excel (.xlsx) file."], "warnings": [], "rows": 0}
    groups, errors, warnings, nrows, used = {}, [], [], 0, []
    for ws in wb.worksheets:
        head_row, idx = None, {}
        for r in range(1, 6):
            cand = _map_headers([c.value for c in ws[r]]) if ws.max_row >= r else {}
            if "Question" in cand and ("Marks" in cand or "Answer / Mark Scheme" in cand): head_row, idx = r, cand; break
        if not head_row: continue
        used.append(ws.title)
        def g(row, name): i = idx.get(name); return _s(row[i]) if i is not None and i < len(row) else ""
        last = {"Subject": "", "Year": "", "Assessment Code": "", "Assessment Title": "", "Type": "", "Topic": "", "Time Limit (min)": ""}
        for n, row in enumerate(ws.iter_rows(min_row=head_row + 1, values_only=True), start=head_row + 1):
            if not any(v not in (None, "") for v in row): continue
            if g(row, "Subject").upper().startswith("EXAMPLE"): continue
            for k in last:                                          # blank cells repeat the value above (Claude often leaves them blank)
                v = g(row, k)
                if v: last[k] = v
                elif k in ("Assessment Title", "Time Limit (min)") and g(row, "Assessment Code") and g(row, "Assessment Code") != last["Assessment Code"]: last[k] = ""
            subj, code, q, shared = last["Subject"], last["Assessment Code"] or last["Assessment Title"], g(row, "Question"), g(row, "Shared Text")
            where = f"{ws.title} row {n}"
            if not subj: errors.append(f"{where}: no Subject."); continue
            if not code: errors.append(f"{where}: no Assessment Code or Title."); continue
            if not (q or shared): errors.append(f"{where}: no Question text."); continue
            mtxt = g(row, "Marks")
            # V38-B23 (SD-029): a number, with 'mark(s)' or 'point(s)' if you like; anything else is a row error, never read as another number
            # ('1,5' used to become 15, '-2' became 2, '10 (2 each)' became 102 and 'two' became 1, without a word)
            m_ = MARKS_TEXT.fullmatch(mtxt) if mtxt else None
            marks = float(m_.group(1)) if m_ else (1.0 if not mtxt else None)
            if marks is None or marks != marks or marks in (float("inf"), float("-inf")):
                errors.append(f"{where}: Marks '{mtxt[:20]}' isn't a number. Write it like 2, 2.5 or 2 marks."); continue
            if not mtxt: warnings.append(f"{where}: no Marks given, so 1 mark was used.")
            opts = [g(row, f"Option {k}") for k in "ABCD"]
            qt = _norm(g(row, "Question Type"))
            qtype = "MCQ" if ("mcq" in qt or "multiple" in qt or (not qt and sum(1 for o in opts if o) >= 2)) else ("Gap" if "gap" in qt or "fill" in qt else ("Table" if "table" in qt else "Text"))
            ans = g(row, "Answer / Mark Scheme")
            if qtype == "MCQ":
                letter = _mcq_letter(ans, opts)
                if not letter or not opts["ABCD".index(letter)]: errors.append(f"{where}: the MCQ answer '{ans}' doesn't match a filled-in option (use A, B, C or D)."); continue
                ans = letter
            elif not ans: warnings.append(f"{where}: no answer or mark scheme, so marking will be harder.")
            yr = last["Year"] or default_year
            if re.fullmatch(r"[0-9]{1,2}", yr): yr = f"Year {yr}"
            key = (subj, yr, code)
            groups.setdefault(key, []).append({"topic": last["Topic"], "title": last["Assessment Title"], "type": _kind(last["Type"]), "time": last["Time Limit (min)"],
                "section": g(row, "Section"), "qno": g(row, "Q No") or f"Q{len(groups.get(key, [])) + 1}", "qtype": qtype, "shared": shared, "text": q,
                "options": [o for o in opts if o] if qtype == "MCQ" else [], "answer": ans, "marks": marks, "images": g(row, "Images"), "answer_images": g(row, "Answer Images"), "table": g(row, "Table"), "uid": g(row, "Question UID")})
            nrows += 1
    if not used: errors.append("No sheet has question columns. The first row should have headings such as Subject, Assessment Code, Type, Q No, Question, Answer / Mark Scheme and Marks.")
    for (subj, yr, code), qs in groups.items():
        seen = set()
        for x in qs:
            if x["qno"] in seen: warnings.append(f"{subj} {code}: question number {x['qno']} appears twice."); x["qno"] = x["qno"] + "*"
            seen.add(x["qno"])
    return {"groups": groups, "errors": errors, "warnings": warnings, "rows": nrows, "sheets": used}

def summarise(con, parsed):
    out = []
    for (subj, yr, code), qs in parsed["groups"].items():
        sid = con.execute("SELECT id FROM subjects WHERE name = ? AND year = ?", (subj, yr)).fetchone()
        exists = sid and con.execute("SELECT 1 FROM assessments WHERE subject_id = ? AND code = ? AND active = 1", (sid["id"], code)).fetchone()
        out.append({"subject": subj, "year": yr, "new_subject": not sid, "code": code, "title": qs[0]["title"], "type": qs[0]["type"], "topic": qs[0]["topic"] or "General",
                    "questions": len(qs), "marks": sum(x["marks"] for x in qs), "time": qs[0]["time"], "exists": bool(exists),
                    "pictures": sorted({n.strip() for x in qs for n in (x["images"].split(";") if x["images"] else []) if n.strip()} | {m for x in qs for m in re.findall(r"img:([^\s|]+)", x["table"] or "")})})
    return out


FIELDS = ("text", "answer", "marks", "options", "qtype", "shared", "table", "images", "answer_images")


def _old_q(r):
    return {"qno": r["qno"] or "", "uid": r["uid"] or "", "text": r["text"] or "", "answer": r["answer"] or "", "marks": float(r["marks"] or 0), "options": json.loads(r["options"] or "[]"),
            "qtype": r["qtype"] or "Text", "shared": r["shared"] or "", "section": r["section"] or "", "images": r["images"] or "", "answer_images": (r["answer_images"] if "answer_images" in r.keys() else "") or "", "table": r["extra"] or "", "img_dims": r["img_dims"] or "{}",
            "topic": "", "keep_old": True}


def _stored(names, images):
    """The portal's own names for pictures named in the file, or None if any of them wasn't uploaded (then the pictures count as unchanged)."""
    out = []
    for n in [x.strip() for x in (names or "").split(";") if x.strip()]:
        data = (images or {}).get(n) or (images or {}).get(os.path.basename(n))
        if data is None: return None
        out.append(_media_name(data, os.path.splitext(n)[1].lower() or ".png"))
    return ";".join(out)


def diff_existing(con, parsed, images=None):
    """For every test in the file that's already in the portal, question by question: what's new, what would change and what's missing from the file.
    Questions are matched by Question UID when the file has one, otherwise by Q No. Nothing is changed here."""
    out = {}
    for (subj, yr, code), qs in parsed["groups"].items():
        sid = con.execute("SELECT id FROM subjects WHERE name = ? AND year = ?", (subj, yr)).fetchone()
        old = sid and con.execute("SELECT id FROM assessments WHERE subject_id = ? AND code = ? AND active = 1", (sid["id"], code)).fetchone()
        if not old: continue
        olds = [_old_q(r) for r in con.execute("SELECT * FROM questions WHERE assessment_id = ? ORDER BY pos", (old["id"],))]
        by_uid = {o["uid"]: o for o in olds if o["uid"]}; by_qno = {o["qno"]: o for o in olds}
        d = {"old_id": old["id"], "changed": [], "new": [], "missing": [], "same": 0, "pairs": []}
        used = set()
        for x in qs:
            o = by_uid.get(x.get("uid") or "") or by_qno.get(x["qno"])
            if o is None or id(o) in used: d["new"].append({"qno": x["qno"], "new": x}); d["pairs"].append((None, x)); continue
            used.add(id(o))
            def same(f):
                if f == "marks": return round(float(x[f] or 0), 3) == round(float(o[f] or 0), 3)
                if f in ("images", "answer_images"):                      # pictures compare by their content; a picture named but not uploaded counts as unchanged
                    if not (x.get(f) or "").strip(): return not (o.get(f) or "").strip() or f == "answer_images"
                    st = _stored(x.get(f), images)
                    return st is None or st == (o.get(f) or "")
                if f == "table":
                    if re.search(r"img:", x.get(f) or "") and images is None: return True
                    return re.sub(r"img:\S+", "img:", x.get(f) or "") == re.sub(r"img:\S+", "img:", o.get(f) or "")
                return (x.get(f) or ("" if f != "options" else [])) == (o.get(f) or ("" if f != "options" else []))
            what = [f for f in FIELDS if not same(f)]
            if what: d["changed"].append({"key": f"upd|{code}|{o['qno']}", "qno": o["qno"], "what": what, "old": o, "new": x})
            else: d["same"] += 1
            d["pairs"].append((o, x))
        for o in olds:
            if id(o) not in used: d["missing"].append({"key": f"del|{code}|{o['qno']}", "qno": o["qno"], "old": o}); d["pairs"].append((o, None))
        out[(subj, yr, code)] = d
    return out


def import_parsed(con, parsed, images, media_dir, on_existing="add", decisions=None):
    errors = list(parsed["errors"]); saved, dims = {}, {}
    def media(name):
        name = name.strip()
        if not name: return ""
        if name in saved: return saved[name]
        data = images.get(name) or images.get(os.path.basename(name))
        if data is None: errors.append(f"Picture '{name}' was not uploaded: choose it together with the Excel file."); saved[name] = ""; return ""
        fn = _media_name(data, os.path.splitext(name)[1].lower() or ".png")
        with open(os.path.join(media_dir, fn), "wb") as f: f.write(data)
        saved[name] = fn; dims[fn] = image_size(data); return fn
    created, skipped = [], []
    for (subj, yr, code), qs in parsed["groups"].items():
        kind = qs[0]["type"]
        sid = db.subject_id(con, subj, yr); tid = db.topic_id(con, sid, qs[0]["topic"] or "General")
        old = con.execute("SELECT id FROM assessments WHERE subject_id = ? AND code = ? AND active = 1", (sid, code)).fetchone()
        if old and on_existing == "skip": skipped.append(f"{yr} {subj}: {code}"); continue
        if old and on_existing != "skip":                       # any mode that changes an existing test: never one that's in use
            from . import scheduling as _sch
            why_ = _sch.in_use(con, old["id"] if hasattr(old, "keys") else old[0])
            if why_: skipped.append(f"{yr} {subj}: {code} (in use: {why_}; import it again once it's been evaluated)"); continue
        if old:
            # existing questions change only where the parent confirmed it (one by one, or all at once); nothing is removed without a tick
            dx = diff_existing(con, {"groups": {(subj, yr, code): qs}}, images).get((subj, yr, code))
            ok_ = lambda k: decisions == "ALL" or (decisions is not None and k in decisions)
            merged = []
            for o, x in dx["pairs"]:
                if o is None: merged.append(x)                                                   # a new question: added
                elif x is None:
                    if not ok_(f"del|{code}|{o['qno']}"): merged.append(o)                       # missing from the file: kept unless removal was ticked
                else:
                    changed = any(c["qno"] == o["qno"] for c in dx["changed"])
                    merged.append(dict(x, _old=o) if (changed and ok_(f"upd|{code}|{o['qno']}")) else o)       # changed: the new version only if ticked
            confirmed = [c for c in dx["changed"] if ok_(c["key"])] + [m for m in dx["missing"] if ok_(m["key"])]
            if not dx["new"] and not confirmed:
                skipped.append(f"{yr} {subj}: {code} (no confirmed changes, so it stays exactly as it was)"); continue
            qs = merged
            con.execute("UPDATE assessments SET active = 0, code = code || ' (replaced ' || ? || ')' WHERE id = ?", (datetime.date.today().isoformat(), old["id"]))
        tl = qs[0]["time"]; tl = int(float(tl)) if re.match(r"^\d+(\.\d+)?$", tl or "") else (sum(x["marks"] for x in qs) if kind == "Practice Test" else None)
        pos = con.execute("SELECT COALESCE(MAX(pos), 0) + 1 FROM assessments WHERE subject_id = ?", (sid,)).fetchone()[0]
        aid = con.execute("INSERT INTO assessments(subject_id, topic_id, code, title, kind, time_limit, total_marks, active, pos, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (sid, tid, code, qs[0]["title"], kind, tl, sum(x["marks"] for x in qs), 1, pos, db.now())).lastrowid
        for p, x in enumerate(qs):
            if x.get("keep_old"):                                         # an existing question kept as it is (its pictures are already in the portal)
                con.execute("INSERT INTO questions(assessment_id, pos, section, qno, qtype, shared, text, options, answer, marks, images, answer_images, extra, img_dims, uid) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (aid, p, x["section"] or "General", x["qno"], x["qtype"], x["shared"], x["text"], json.dumps(x["options"]), x["answer"], x["marks"], x["images"], x.get("answer_images") or "", x["table"], x["img_dims"], x["uid"] or None))
                continue
            imgs = ";".join(filter(None, (media(n) for n in x["images"].split(";")))) if x["images"] else ""
            aimgs = ";".join(filter(None, (media(n) for n in (x.get("answer_images") or "").split(";")))) if x.get("answer_images") else ""
            if x.get("_old") is not None:                                     # an updated question: pictures that weren't uploaded again stay as they were
                if x["images"] and len(imgs.split(";")) < len([n for n in x["images"].split(";") if n.strip()]): imgs = x["_old"].get("images") or imgs
                if not aimgs: aimgs = x["_old"].get("answer_images") or ""
            table = re.sub(r"img:([^\s|]+)", lambda m: "img:" + (media(m.group(1)) or "missing.png"), x["table"]) if x["table"] else ""
            qd = {fn: dims.get(fn) for fn in set(imgs.split(";") + aimgs.split(";") + re.findall(r"img:([^\s|]+)", table)) if fn and dims.get(fn)}
            if x.get("_old") is not None and not qd: qd = json.loads(x["_old"].get("img_dims") or "{}")
            con.execute("INSERT INTO questions(assessment_id, pos, section, qno, qtype, shared, text, options, answer, marks, images, answer_images, extra, img_dims, uid) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (aid, p, x["section"] or x["topic"] or "General", x["qno"], x["qtype"], x["shared"], x["text"], json.dumps(x["options"]), x["answer"], x["marks"], imgs, aimgs, table, json.dumps(qd),
                         x.get("uid") or None))            # a known Question UID keeps the question's identity across re-uploads
        created.append(f"{yr} {subj}: {code} ({len(qs)} questions, {sum(x['marks'] for x in qs):g} marks)")
    return {"ok": not errors, "errors": errors, "warnings": parsed.get("warnings", []), "created": created, "skipped": skipped}

def import_questions(con, xlsx_bytes, images, media_dir, on_existing="add", default_year="Year 7", decisions=None):
    return import_parsed(con, parse_questions(xlsx_bytes, default_year), images, media_dir, on_existing, decisions)

CLAUDE_CREATE_PROMPT = """Please create questions for a UK Year {year} student in {subject}, filling in the attached Excel template.
Put "Year {year}" in the Year column of every row.
Topics to cover: {topics}.
For each topic, make: {per_topic}.
Rules for the 'Questions' sheet (one row per question, keep the column headings exactly as they are):
- Subject: {subject}. Topic: the topic name. Section: the skill or sub-topic the question tests.
- Assessment Code: short and unique, e.g. 'Activity 1A', 'Homework 1A', 'Quiz 1', 'Practice Test 1'. Assessment Title: a short title. Fill these on every row.
- Type: Activity, Homework, Quiz or Practice Test. Time Limit (min): for Practice Tests, about 1 minute per mark; leave blank for others.
- Q No: Q1, Q2, Q3a, Q3b and so on. Marks: a whole number for each question; harder questions get more marks.
- Question Type: MCQ (with Option A to D filled in and the correct letter in 'Answer / Mark Scheme'), Text (a written answer), or Table.
- Answer / Mark Scheme: the model answer and how each mark is earned, e.g. 'Melting (1); at 0 °C (1)'.
- Shared Text: optional text shown above a group of sub-questions, such as data they all use.
- Table: optional. One line per row, cells separated by |, header line starting with #, and _ for a box the student fills in. To put a picture in a cell, write img:file-name.png in that cell.
- Images: optional. When a question needs a picture (a diagram, photo, graph or apparatus), type the picture's file name, for example onion-cells.png. For several pictures, separate the names with semicolons: onion-cells.png; cheek-cells.png. Use short, lower-case names with hyphens, and .png or .jpg.
- Answer Images: optional. The same, for pictures that belong with the answer or mark scheme (for example a labelled diagram or a correctly drawn graph).
- Pictures can't be pasted into the cells: only the file names are read. Add a second sheet called 'Pictures' with one row per picture: File name | What the picture must show (precisely enough to draw or find it) | The questions that use it. The parent will make or find each picture and upload it with this file, with exactly the same name.
- Make every question make sense on its own: if several questions use the same investigation, story, passage or data, put it in Shared Text on every one of those questions, and never write "in Q1" or "the investigation above".
Mix recall, explanation and calculation questions, matching the {curriculum} curriculum.
Give back the completed Excel file only."""

def blank_template():
    """A blank template with the prompt for Claude built in, for creating a new subject."""
    wb = Workbook(); ins = wb.active; ins.title = "Prompt for Claude"
    _instructions(ins, "Create a new subject with Claude", [
        "Uploading never changes tests that already exist or anyone's results: a file with an existing Assessment Code becomes a NEW version of that test (the old version and all its results are kept); new codes become new tests.",
        "Question UID: keep it for questions already in the portal, leave it empty for new ones. The same question may carry different marks in different tests.",
        "1. Open claude.ai, start a new chat and attach this file.",
        "2. Copy the prompt below, change the words in {curly brackets}, and send it.",
        "3. Download the completed Excel file Claude gives back.",
        "4. In the portal: Questions > Upload questions. Check the preview, then import.",
        "Prompt to copy:",
        CLAUDE_CREATE_PROMPT,
        "Tip: for big subjects, ask for one or two topics at a time.",
        "The row on the Questions sheet that starts with EXAMPLE shows the format. The portal ignores it, so it can stay."])
    ins["A8"].alignment = Alignment(wrap_text=True, vertical="top"); ins.row_dimensions[8].height = 330
    ws = wb.create_sheet("Questions"); ws.append(QCOLS)
    ws.append(["EXAMPLE (ignored)", "Forces", "Homework 1A", "Balanced forces", "Homework", "", "Resultant force", "Q1", "Text", "",
               "A box is pushed with 10 N to the right and 4 N to the left. What is the resultant force?", "", "", "", "", "6 N (1) to the right (1)", 2, "", "", "", "Year 8"])
    _style_header(ws, len(QCOLS)); _body(ws, 2, len(QCOLS), [12, 22, 16, 22, 13, 10, 20, 7, 10, 24, 50, 14, 14, 14, 14, 40, 7, 18, 34, 9, 18])
    for c in ws[2]: c.fill = EX
    ws.freeze_panes = "A2"
    bio = io.BytesIO(); wb.save(bio); return bio.getvalue()

def export_questions(con, assessment_ids):
    """Parent download of assessments in the upload format (with answers)."""
    wb = Workbook(); ws = wb.active; ws.title = "Questions"; ws.append(QCOLS)
    for aid in assessment_ids:
        a = con.execute("SELECT a.*, s.name AS subject, s.year AS year, t.name AS topic FROM assessments a JOIN subjects s ON s.id = a.subject_id LEFT JOIN topics t ON t.id = a.topic_id WHERE a.id = ?", (aid,)).fetchone()
        for i, q in enumerate(con.execute("SELECT * FROM questions WHERE assessment_id = ? ORDER BY pos", (aid,))):
            o = json.loads(q["options"] or "[]") + ["", "", "", ""]
            put(ws, [a["subject"], a["topic"] or "", a["code"], a["title"] if i == 0 else "", a["kind"], a["time_limit"] or "", q["section"], q["qno"], q["qtype"], q["shared"] or "",
                       q["text"], o[0], o[1], o[2], o[3], q["answer"], q["marks"], q["images"] or "", (q["answer_images"] if "answer_images" in q.keys() else "") or "", q["extra"] or "", a["year"], q["uid"] if "uid" in q.keys() else ""])
    _style_header(ws, len(QCOLS)); _body(ws, 2, len(QCOLS), [12, 22, 16, 22, 13, 10, 20, 7, 10, 24, 50, 14, 14, 14, 14, 40, 7, 18, 34, 9, 18]); ws.freeze_panes = "A2"
    defuse(wb)                    # V38-B24 (SD-030): text starting '=' or '+' stays text, as in every other workbook the portal makes
    bio = io.BytesIO(); wb.save(bio); return bio.getvalue()

# ---------------------------------------------------------------- answers for Claude
# Format 3 (portal 38): headers in sentence case (the importer ignores case, so format 2 files still import), columns A to R unchanged,
# and S to W added: the reasons for each mark lost (filled in by Claude), the rough work, whether there's a drawing, how sure the student was
# and whether they flagged the question.
ECOLS = ["Test ID", "Attempt ID", "Student ID", "Subject", "Assessment", "Type", "Type code", "Submitted", "Section", "Q no", "Question ID", "Question", "Max marks", "Mark scheme",
         "Student answer", "Marks awarded", "Feedback", "Model answer", "Mark deductions", "Rough work", "Drawing", "Confidence", "Flagged for review"]
SCOLS = ["Test ID", "Attempt ID", "Assessment", "Max marks", "Marks obtained", "Strengths", "Areas to improve", "Overall feedback"]
DCOLS = ["Test ID", "Attempt ID", "Student ID", "Subject", "Assessment", "Type", "Type code", "Questions", "Max marks", "Submitted"]
FORMAT = "Student Desk evaluation workbook, format 3"
FILL_COLS = (16, 19)                                    # P to S: Marks awarded, Feedback, Model answer, Mark deductions


def claude_prompt(context=""):
    """The one marking prompt (workbook, Marking page and the email to parents all use it). `context` names the subjects and school year."""
    return ("You are an experienced, encouraging UK secondary-school teacher. This Excel file contains a student's answers" + (f" ({context})" if context else "") + ". "
        "On the 'Evaluation' sheet, for every row: (1) fill 'Marks awarded' with a whole or half mark between 0 and 'Max marks', using the 'Mark scheme'; "
        "(2) fill 'Mark deductions' with one line for every mark lost, written as '-1: the reason' (the numbers must add up to 'Max marks' minus 'Marks awarded'; "
        "leave it empty when full marks are given); (3) fill 'Feedback' with a short, kind comment to the student about the answer; "
        "(4) fill 'Model answer' with an answer that would get full marks, explaining what earns each mark. "
        "Use 'Rough work' and 'Drawing' to see the student's method, and 'Confidence' to see how sure they were: when they were sure but wrong, say what to check next time. "
        "Accept correct answers in the student's own words and ignore spelling unless the word itself is being tested. Unanswered questions get 0. "
        "On the 'Summary' sheet, fill 'Strengths', 'Areas to improve' and 'Overall feedback' for each attempt (leave 'Marks obtained': it adds up by itself). "
        "Do not change any other column, the sheet names or the column headings. Give the completed Excel file back so I can upload it to Student Desk. "
        "After the file, also write a short report for the parent: the score per section, the strengths, the weak areas, any answers the student was sure of "
        "but got wrong, and three next steps.")


CLAUDE_PROMPT = claude_prompt()

def question_as_text(q):
    t = (q["shared"] + "\n" if q["shared"] else "") + (q["text"] or "")
    opts = json.loads(q["options"] or "[]")
    if opts: t += "\n" + "\n".join(f"{'ABCD'[i]}) {o}" for i, o in enumerate(opts))
    if q["extra"]:
        for b in content.parse_blocks(q["extra"]):
            if b["type"] == "note": t += "\n[Text box] " + " ".join(b["lines"])
            elif b["type"] == "words": t += "\n[Word list] " + ", ".join(b["words"])
            else:
                rows = ([" | ".join(b["header"])] if b["header"] else []) + [" | ".join("[picture]" if c.startswith("img:") else ("[box]" if c == "_" else c) for c in r) for r in b["rows"]]
                t += "\n[Table]\n" + "\n".join(rows)
    if q["images"]: t += "\n[This question has a picture or diagram]"
    return re.sub(r"\*\*", "", t)

def export_attempts(con, attempt_ids, settings=None):
    """One workbook for Claude: a Details sheet (the IDs of every attempt in it), the Evaluation sheet (one row per question, each carrying the test ID,
    attempt ID, student ID and question ID, the student's rough work, whether they drew something, how sure they were and whether they flagged it)
    and a Summary sheet. The portal checks every one of those IDs when the file comes back."""
    from . import ids as _ids, grading as _g
    _ids.ensure(con, datetime.date.today().strftime("%Y%m%d"))
    rows = [con.execute("SELECT t.*, x.code, x.title, x.kind, s.name AS subject, u.username, u.year FROM attempts t JOIN assessments x ON x.id = t.assessment_id "
                        "JOIN subjects s ON s.id = x.subject_id JOIN users u ON u.id = t.student_id WHERE t.id = ?", (aid,)).fetchone() for aid in attempt_ids]
    rows = [r for r in rows if r]
    ctx = ", ".join(sorted({r["subject"] for r in rows})) + ("; " + ", ".join(sorted({r["year"] for r in rows if r["year"]})) if any(r["year"] for r in rows) else "")
    wb = Workbook(); ins = wb.active; ins.title = "How to use"
    _instructions(ins, "Evaluate with Claude", [
        "1. Open claude.ai, start a new chat and attach this Excel file.", "2. Copy the prompt below into the chat and send it.",
        "3. Download the completed Excel file that Claude gives back.", "4. In the portal, go to Evaluate > Upload an evaluation, then select that file.",
        "Prompt to copy:", claude_prompt(ctx),
        "Yellow columns are for Claude to fill in. Please don't change the other columns: the portal checks Test ID, Attempt ID and Question ID on every row, "
        "and refuses the whole file (changing nothing) if any of them doesn't match, if a mark is more than Max marks, or if the mark deductions add up to more "
        "than the question is worth. A blank yellow cell keeps what the portal already has."])
    ins["A8"].alignment = Alignment(wrap_text=True, vertical="top"); ins.row_dimensions[8].height = 190
    det = wb.create_sheet("Details"); det.append(["Format", FORMAT]); det.append(["Exported", datetime.datetime.now().strftime("%Y-%m-%d %H:%M")]); det.append([]); det.append(DCOLS)
    ws = wb.create_sheet("Evaluation"); ws.append(ECOLS); sm = wb.create_sheet("Summary"); sm.append(SCOLS)
    formulas = set()
    for a in rows:
        nq = 0; deds = _g.deductions_for(con, a["id"])
        for q in con.execute("SELECT q.*, r.answer AS given, r.working, (r.drawing IS NOT NULL AND r.drawing != '') AS drew, r.marks AS got, r.feedback, r.model_answer, "
                             "r.confidence, r.flagged FROM questions q LEFT JOIN responses r ON r.question_id = q.id "
                             "AND r.attempt_id = ? WHERE q.assessment_id = ? ORDER BY q.pos", (a["id"], a["assessment_id"])):
            scheme = q["answer"]
            if q["qtype"] == "MCQ":
                opts = json.loads(q["options"] or "[]"); k = "ABCD".find((q["answer"] or "?")[:1]); scheme = f"{q['answer']}: {opts[k]}" if 0 <= k < len(opts) else q["answer"]
            given = q["given"] or ""
            if q["qtype"] == "MCQ" and given:
                opts = json.loads(q["options"] or "[]"); k = "ABCD".find(given[:1]); given = f"{given}: {opts[k]}" if 0 <= k < len(opts) else given
            put(ws, [a["test_id"], a["attempt_id"], a["username"], a["subject"], f"{a['code']}: {a['title'] or ''}", a["kind"], _ids.type_code(a["kind"]), a["submitted_at"] or "",
                       q["section"], q["qno"], q["uid"] or f"Q{q['id']}", question_as_text(q), q["marks"], scheme, given or "(not answered)", q["got"], q["feedback"] or "", q["model_answer"] or "",
                       _g.format_deductions(deds.get(q["id"])), q["working"] or "", f"Yes: open {a['attempt_id']} in Student Desk to see it" if q["drew"] else "No",
                       _g.confidence_label(settings or {}, q["confidence"]) if q["confidence"] else "", "Yes" if q["flagged"] else ""])
            nq += 1
        put(det, [a["test_id"], a["attempt_id"], a["username"], a["subject"], f"{a['code']}: {a['title'] or ''}", a["kind"], _ids.type_code(a["kind"]), nq, a["max_score"] or "", a["submitted_at"] or ""])
        r_ = sm.max_row + 1
        put(sm, [a["test_id"], a["attempt_id"], f"{a['code']}: {a['title'] or ''}", a["max_score"] or "", f"=SUMIFS(Evaluation!P:P,Evaluation!B:B,B{r_})",
                   a["strengths"] or "", a["improvements"] or "", a["overall"] or ""])
        formulas.add((sm.title, f"E{r_}"))
    _style_header(det, len(DCOLS), row=4); _body(det, 5, len(DCOLS), [20, 20, 14, 14, 30, 14, 10, 10, 10, 18])
    _style_header(ws, len(ECOLS)); _body(ws, 2, len(ECOLS), [20, 20, 12, 11, 26, 12, 9, 17, 20, 7, 16, 60, 8, 45, 45, 10, 45, 45, 40, 40, 16, 12, 10])
    _style_header(sm, len(SCOLS)); _body(sm, 2, len(SCOLS), [20, 20, 30, 10, 12, 45, 45, 55])
    for row in ws.iter_rows(min_row=2, min_col=FILL_COLS[0], max_col=FILL_COLS[1]):
        for c in row: c.fill = FILL
    for row in sm.iter_rows(min_row=2, min_col=6, max_col=8):
        for c in row: c.fill = FILL
    for w in (ws, sm): w.freeze_panes = "C2"
    bio = io.BytesIO(); defuse(wb, keep=formulas); wb.save(bio); return bio.getvalue()


def import_evaluation(con, xlsx_bytes, allowed_students=None, by_user=None, file_name=None, settings=None):
    """Reads Claude's completed workbook. Every row is checked first (test ID, attempt ID and question ID must match the portal and each other,
    marks must be between 0 and the question's maximum, each answer marked once, mark deductions readable and not more than the question is worth).
    If anything is wrong nothing is changed and every problem is listed; otherwise all the marks are saved together, and each attempt's marking is
    recorded (who uploaded which file). A blank Feedback, Model answer or Mark deductions cell keeps what the portal already has. Files from before
    version 38 (format 2, Title Case headers, no Mark deductions column) and before version 33 (numeric attempt IDs, no test or question IDs) are still accepted."""
    from . import ids as _ids, grading as _g
    fail = lambda msg: {"ok": False, "errors": [msg], "updated": [], "completed": [], "rejected": True}
    try: wb = load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
    except Exception: return fail("This is not an Excel (.xlsx) file.")
    if "Evaluation" not in wb.sheetnames: return fail("The file has no 'Evaluation' sheet. Upload the file Claude completed from the portal download.")
    ws = wb["Evaluation"]; hdr = [_s(c.value) for c in ws[1]]
    def col(name):
        for i, h in enumerate(hdr):
            if h.lower() == name.lower(): return i
        return None
    it, ia, iq, iqid, im, ifb, imod, ided = (col("Test ID"), col("Attempt ID"), col("Q no"), col("Question ID"), col("Marks awarded"), col("Feedback"), col("Model answer"),
                                             col("Mark deductions"))
    if ia is None or im is None or (iq is None and iqid is None):
        return fail("The Evaluation sheet needs the columns 'Attempt ID', 'Marks awarded' and 'Question ID' (or 'Q no'). Use the file exactly as the portal made it.")
    errors, plan, seen, blanks = [], [], set(), []
    cell = lambda row, i: _s(row[i]) if i is not None and i < len(row) else ""
    keep = lambda v: v[:4000] if v != "" else _g.KEEP
    for rn, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if cell(row, ia) == "": continue
        raw = cell(row, ia); key = _ids.normalise(raw)
        if key and key.startswith("ATT"): a = con.execute("SELECT * FROM attempts WHERE attempt_id = ?", (key,)).fetchone()
        elif re.fullmatch(r"\d+(\.0)?", raw): a = con.execute("SELECT * FROM attempts WHERE id = ?", (int(float(raw)),)).fetchone()
        else: errors.append(f"Row {rn}, Attempt ID: '{raw[:30]}' isn't an attempt ID (they look like ATT-20261214-M9P4)."); continue
        if not a or (allowed_students is not None and a["student_id"] not in allowed_students):     # the same answer either way: another family's IDs aren't confirmed (V38-B8)
            errors.append(f"Row {rn}, Attempt ID: {raw[:30]} isn't in the portal as one of your children's attempts."); continue
        tv = cell(row, it)
        if tv and _ids.normalise(tv) != (a["test_id"] or "").upper(): errors.append(f"Row {rn}, Test ID: {tv[:30]} doesn't belong to attempt {a['attempt_id'] or raw}."); continue
        if a["status"] == "in_progress": errors.append(f"Row {rn}: attempt {a['attempt_id'] or raw} is still being worked on, so it can't be marked yet."); continue
        qid_v, qno_v = cell(row, iqid), cell(row, iq)
        q = None
        if qid_v:
            q = con.execute("SELECT id, qno, marks FROM questions WHERE assessment_id = ? AND (uid = ? OR 'Q' || id = ?)", (a["assessment_id"], qid_v, qid_v)).fetchone()
            if not q: errors.append(f"Row {rn}, Question ID: {qid_v[:30]} isn't a question in this attempt's test."); continue
            if qno_v and qno_v != (q["qno"] or ""): errors.append(f"Row {rn}: Question ID {qid_v[:30]} is question {q['qno']}, not {qno_v[:10]}. Don't change the ID columns."); continue
        else:
            q = con.execute("SELECT id, qno, marks FROM questions WHERE assessment_id = ? AND qno = ?", (a["assessment_id"], qno_v)).fetchone()
            if not q: errors.append(f"Row {rn}, Q no: question {qno_v[:10]} isn't in this attempt's test."); continue
        if (a["id"], q["id"]) in seen: errors.append(f"Row {rn}: question {q['qno']} of attempt {a['attempt_id'] or raw} is marked twice in this file."); continue
        seen.add((a["id"], q["id"]))
        mv = row[im] if im < len(row) else None
        if mv in (None, ""): blanks.append(f"Row {rn}: question {q['qno']} of {a['attempt_id'] or raw} has no mark yet, so it was left unmarked."); continue
        try: mv = float(str(mv).split("/")[0].strip().replace(",", "."))
        except ValueError: errors.append(f"Row {rn}, Marks awarded: '{str(mv)[:12]}' isn't a number."); continue
        if mv < 0 or mv > (q["marks"] or 0): errors.append(f"Row {rn}, Marks awarded: {mv:g} is outside 0 to {q['marks'] or 0:g} for question {q['qno']}."); continue
        deds = _g.KEEP; dv = cell(row, ided)
        if dv:
            deds, bad = _g.parse_deductions(dv)
            if bad: errors.append(f"Row {rn}, Mark deductions: " + "; ".join(bad) + "."); continue
            errs, warns = _g.check_deductions(deds, mv, q["marks"])
            if errs: errors.append(f"Row {rn}, Mark deductions: " + "; ".join(errs) + "."); continue
            blanks += [f"Row {rn}: question {q['qno']} of {a['attempt_id'] or raw}: {w}." for w in warns]
        plan.append((a["id"], q["id"], mv, keep(cell(row, ifb)), keep(cell(row, imod)), deds))
    if errors: return {"ok": False, "errors": errors, "updated": [], "completed": [], "rejected": True, "rows": 0, "warnings": blanks}
    if not plan: return fail("The Evaluation sheet has no marked rows.")
    evs = {}
    for aid, qid, mv, fb, mod, deds in plan:                            # all checks passed: every mark is saved together, in this one transaction
        if aid not in evs: evs[aid] = _g.begin(con, aid, "claude_upload", by_user, file_name, xlsx_bytes)
        _g.record(con, aid, qid, "claude_upload", by_user, evs[aid], marks=mv, feedback=fb, model_answer=mod, deductions=deds)
    if "Summary" in wb.sheetnames:
        sws = wb["Summary"]; sh = [_s(c.value).lower() for c in sws[1]]
        sc = lambda name: sh.index(name.lower()) if name.lower() in sh else None
        i0, i1, i2, i3 = sc("Attempt ID"), sc("Strengths"), sc("Areas to improve"), sc("Overall feedback")
        if i0 is not None:
            for row in sws.iter_rows(min_row=2, values_only=True):
                raw = _s(row[i0]) if i0 < len(row) else ""; key = _ids.normalise(raw)
                r = con.execute("SELECT id FROM attempts WHERE attempt_id = ?", (key,)).fetchone() if key else (con.execute("SELECT id FROM attempts WHERE id = ?", (int(float(raw)),)).fetchone() if re.fullmatch(r"\d+(\.0)?", raw) else None)
                if r and r["id"] in evs:
                    for col_, i_ in (("strengths", i1), ("improvements", i2), ("overall", i3)):
                        v = _s(row[i_])[:4000] if i_ is not None and i_ < len(row) else ""
                        if v: con.execute(f"UPDATE attempts SET {col_} = ? WHERE id = ?", (v, r["id"]))
    updated, completed = [], []
    for aid in sorted(evs):
        before = con.execute("SELECT status, strengths, improvements, overall FROM attempts WHERE id = ?", (aid,)).fetchone()
        complete, got, mx = _g.finish(con, evs[aid], aid, overall={"strengths": before["strengths"] or "", "improvements": before["improvements"] or "", "overall": before["overall"] or ""})
        con.execute("UPDATE attempts SET evaluated_by = ? WHERE id = ?", (by_user, aid))
        label = con.execute("SELECT attempt_id FROM attempts WHERE id = ?", (aid,)).fetchone()[0] or f"Attempt {aid}"
        if complete:
            updated.append(f"{label}: {got:g} / {mx:g} ({round(100 * got / mx) if mx else 0}%)"); completed.append((aid, got, mx))
        else: updated.append(f"{label}: some questions still have no mark")
    return {"ok": True, "errors": [], "updated": updated, "completed": completed, "rows": len(plan), "warnings": blanks}


def blank_evaluation_template():
    """The layout Claude fills in when marking. Real files come from Results > Download (with the student's answers filled in)."""
    wb = Workbook(); ins = wb.active; ins.title = "How to use"
    _instructions(ins, "Evaluation template (for reference)", [
        "Real evaluation files are made by the portal: Results > choose the work > Download for Claude. They contain the questions, mark schemes, the student's answers, "
        "rough work, how sure they were and whether they flagged a question.",
        "Claude fills in Marks awarded, Feedback, Model answer (what a full-mark answer looks like) and Mark deductions (one line per mark lost, for example '-1: no unit') "
        "on the Evaluation sheet, and Strengths, Areas to improve and Overall feedback on the Summary sheet. Then upload the file at Results > Upload an evaluation.",
        "Keep the Test ID, Attempt ID, Question ID and Q no columns exactly as they are: the portal checks them on every row, and refuses the whole file "
        "(changing nothing) if any of them doesn't match.",
        "Marks awarded must be between 0 and Max marks, and the mark deductions can't add up to more than Max marks. A blank yellow cell keeps what the portal already has."])
    det = wb.create_sheet("Details"); det.append(["Format", FORMAT]); det.append([]); det.append(DCOLS); _style_header(det, len(DCOLS), row=3)
    ws = wb.create_sheet("Evaluation"); ws.append(ECOLS); _style_header(ws, len(ECOLS))
    sm = wb.create_sheet("Summary"); sm.append(SCOLS); _style_header(sm, len(SCOLS))
    bio = io.BytesIO(); wb.save(bio); return bio.getvalue()


def build_mixed_tests(con, year="Year 7", per_subject=2, cross=3, target=40, seed=7):
    """Real practice tests made from the question bank: mixed topics within each subject, and mixed subjects across the year.
    Questions keep their mark schemes and marks. Returns the codes created."""
    import random
    rnd = random.Random(seed); made = []
    subs = con.execute("SELECT * FROM subjects WHERE year = ? AND name != 'Mixed subjects' ORDER BY name", (year,)).fetchall()
    def pool(sid):
        return con.execute("SELECT q.*, t.name AS topic FROM questions q JOIN assessments a ON a.id = q.assessment_id LEFT JOIN topics t ON t.id = a.topic_id "
                           "WHERE a.subject_id = ? AND a.active = 1 AND a.generated = 0 AND q.marks BETWEEN 1 AND 6 AND COALESCE(q.extra, '') NOT LIKE '%img:%' "
                           "AND COALESCE(q.images, '') = '' ORDER BY q.id", (sid,)).fetchall()
    def pick(rows, n_marks):
        by_topic = {}
        for r in rows: by_topic.setdefault(r["topic"] or "General", []).append(r)
        for v in by_topic.values(): rnd.shuffle(v)
        out, total, topics = [], 0, list(by_topic)
        rnd.shuffle(topics)
        while total < n_marks and any(by_topic.values()):
            for t in topics:
                if by_topic[t] and total < n_marks:
                    q = by_topic[t].pop(); out.append(q); total += q["marks"]
        return out
    def save(sid, code, title, qs):
        if con.execute("SELECT 1 FROM assessments WHERE subject_id = ? AND code = ?", (sid, code)).fetchone(): return
        tid = db.topic_id(con, sid, "Mixed topics")
        total = sum(q["marks"] for q in qs)
        aid = con.execute("INSERT INTO assessments(subject_id, topic_id, code, title, kind, time_limit, total_marks, active, pos, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (sid, tid, code, title, "Practice Test", int(total), total, 1, 900, db.now())).lastrowid
        for p, q in enumerate(qs):
            con.execute("INSERT INTO questions(assessment_id, pos, section, qno, qtype, shared, text, options, answer, marks, images, extra, source_qid, img_dims) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (aid, p, q["topic"] or q["section"], f"Q{p + 1}", q["qtype"], q["shared"], q["text"], q["options"], q["answer"], q["marks"], q["images"], q["extra"], q["id"], q["img_dims"]))
        made.append(f"{code} ({len(qs)} questions, {total:g} marks)")
    for sub in subs:
        rows = pool(sub["id"])
        for n in range(1, per_subject + 1):
            if rows: save(sub["id"], f"Mixed Practice Test {n}", f"{sub['name']}: all topics", pick(rows, target))
    if len(subs) > 1 and cross:
        mid = db.subject_id(con, "Mixed subjects", year)
        both = [r for sub in subs for r in pool(sub["id"])]
        for n in range(1, cross + 1):
            save(mid, f"Mixed Subjects Test {n}", " and ".join(s["name"] for s in subs) + ": all topics", pick(both, target))
    return made


def add_claude_sheet(con, xlsx_bytes, ids, scope):
    """Adds a 'For Claude' sheet in front of a question download: what exists already, the rules, and a prompt to paste,
    so Claude can write NEW questions for existing sections without duplicating or changing anything."""
    wb = load_workbook(io.BytesIO(xlsx_bytes)); ws = wb.create_sheet("For Claude", 0)
    put(ws, [f"Student Desk question bank: {scope}"]); ws.append([])
    prompt = ("I'm attaching my child's question bank from Student Desk (sheet 'Questions'). Please write NEW questions for the sections I name, in exactly the same columns. "
              "Rules: (1) don't change or repeat any existing question; (2) leave 'Question UID' EMPTY for new questions; (3) use exactly the same Subject, Year, Topic and Section names; "
              "(4) put new questions under a NEW Assessment Code (for example the next Quiz or Homework number), never an existing code; (5) give every question Marks, and a mark scheme that "
              "says what earns each mark; (6) multiple choice: Question Type MCQ, Options A to D, Answer = the letter; (7) keep the style and difficulty of the existing questions for this year group. "
              "Return only the Excel file with the new rows.")
    for line in ("How to use this file with Claude:", "1. Upload this whole file to Claude with the prompt below, and say which subject and sections you want new questions for.",
                 "2. Upload Claude's file on Student Desk > Questions > Upload. The portal shows a preview first; existing tests and results are never changed.", "", "Prompt to paste:", prompt, "",
                 "What's in the bank now:"):
        ws.append([line])
    ws.append(["Year", "Subject", "Topic", "Section", "Questions", "Marks (lowest to highest)", "Tests (Assessment Codes)"])
    hdr = ws.max_row
    q = ("SELECT s.year, s.name AS subject, COALESCE(t.name, '') AS topic, COALESCE(q.section, '') AS section, COUNT(*) AS n, MIN(q.marks) AS lo, MAX(q.marks) AS hi, "
         "GROUP_CONCAT(DISTINCT x.code) AS codes FROM questions q JOIN assessments x ON x.id = q.assessment_id JOIN subjects s ON s.id = x.subject_id LEFT JOIN topics t ON t.id = x.topic_id "
         f"WHERE x.id IN ({','.join(str(int(i)) for i in ids) or '-1'}) GROUP BY s.year, s.name, t.name, q.section ORDER BY s.year, s.name, t.pos, q.section")
    for r in con.execute(q): put(ws, [r["year"], r["subject"], r["topic"], r["section"], r["n"], f"{r['lo']:g} to {r['hi']:g}", r["codes"]])
    for c in ws[hdr]: c.font = Font(bold=True)
    ws["A1"].font = Font(bold=True, size=14); ws.column_dimensions["A"].width = 12
    for col, w in zip("BCDEFG", (20, 30, 30, 11, 22, 50)): ws.column_dimensions[col].width = w
    defuse(wb); bio = io.BytesIO(); wb.save(bio); return bio.getvalue()


def defuse(wb, keep=()):
    """Text that looks like a spreadsheet formula (=, +, -, @) is kept as plain text, so a typed answer can never run as a formula in Excel.
    `keep` lists the portal's own formulas as (sheet title, cell), which stay formulas (V38-B7: the Summary sheet's 'Marks obtained' adds up again)."""
    keep = set(keep)
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and c.value[:1] in ("=", "+", "-", "@") and len(c.value) > 1 and (ws.title, c.coordinate) not in keep:
                    c.data_type = "s"
    return wb
