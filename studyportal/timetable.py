"""Weekly timetables: what a child should be doing at each time of each day.
Blocks are (day 0=Monday..6=Sunday, start "HH:MM", end "HH:MM" (end may be "24:00"), activity, category)."""
import base64, datetime, io, json, re, urllib.request

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
CATEGORIES = {  # category: (label, colour like the printed sheet)
    "study": ("Study", "#8DBF4A"), "play": ("Play", "#F2B630"), "meal": ("Meal", "#2E8FD6"), "activity": ("Activity or club", "#2E8FD6"),
    "care": ("Shower or care", "#F7E03B"), "family": ("Family time", "#FFFFFF"), "sleep": ("Bed time", "#FFFFFF"), "other": ("Other", "#E6EBF3")}

def guess_category(activity):
    a = (activity or "").lower()
    for words, cat in ((("study", "homework", "revision", "reading", "tuition"), "study"), (("bed", "sleep"), "sleep"), (("dinner", "lunch", "breakfast", "meal", "snack"), "meal"),
                       (("play", "potty", "free", "games"), "play"), (("shower", "bath", "wash"), "care"), (("family",), "family")):
        if any(w in a for w in words): return cat
    return "activity"

# ---------------------------------------------------------------- the timetable from the photo of "Prangshu's Weekly Study Time Table"
def _photo_blocks():
    b = []
    def add(days, start, end, act, cat=None):
        for d in days: b.append({"day": d, "start": start, "end": end, "activity": act, "category": cat or guess_category(act)})
    MT, WF, WE = (0, 1), (2, 3, 4), (5, 6)
    add(range(5), "16:30", "17:30", "Potty or Play", "play")
    add(MT, "17:30", "18:30", "NACTICS", "activity")
    add(MT, "18:30", "19:00", "Play", "play")
    add(MT, "19:00", "19:30", "Dinner", "meal")
    add(MT, "19:30", "20:30", "Study", "study")
    add(WF, "17:30", "18:30", "Potty or Play", "play")
    add(WF, "18:30", "19:00", "Dinner", "meal")
    add(WF, "19:00", "20:30", "Study", "study")
    add(range(5), "20:30", "21:00", "Family Time", "family")
    add(range(5), "21:00", "24:00", "Bed Time", "sleep")
    add(WE, "10:30", "12:30", "Study", "study")
    add(WE, "12:30", "13:00", "Lunch", "meal")
    add(WE, "13:00", "13:15", "Shower", "care")
    add(WE, "13:15", "18:00", "Potty or Play", "play")
    add(WE, "18:00", "19:30", "Study", "study")
    add(WE, "19:30", "20:00", "Dinner", "meal")
    add(WE, "20:00", "21:00", "Potty or Play", "play")
    add(WE, "21:00", "24:00", "Bed Time", "sleep")
    return b

PHOTO_TIMETABLE = {"name": "Prangshu's Weekly Study Time Table", "blocks": _photo_blocks()}

# ---------------------------------------------------------------- times and checking
def parse_time(v):
    """'4:30 PM', '16:30', '4.30pm', '9 PM', Excel time or datetime -> 'HH:MM' (or None)."""
    if v is None or v == "": return None
    if isinstance(v, (datetime.time, datetime.datetime)): return f"{v.hour:02d}:{v.minute:02d}"
    if isinstance(v, (int, float)) and 0 <= v < 1:                      # Excel fraction of a day
        m = int(round(v * 1440)); return f"{m // 60:02d}:{m % 60:02d}"
    s = str(v).strip().lower().replace(".", ":").replace(" ", "")
    if s in ("midnight", "24:00", "12:00am(midnight)"): return "24:00"
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?(am|pm)?", s)
    if not m: return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ap == "pm" and h < 12: h += 12
    if ap == "am" and h == 12: h = 0
    if not (0 <= h <= 24 and 0 <= mi < 60) or (h == 24 and mi): return None
    return f"{h:02d}:{mi:02d}"

def minutes(t): h, m = t.split(":"); return int(h) * 60 + int(m)

def fmt(t):
    if t == "24:00": return "midnight"
    h, m = map(int, t.split(":")); return f"{(h % 12) or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"

def validate(blocks):
    """Returns a list of plain-language problems (empty when the timetable is fine)."""
    errs = []
    for i, b in enumerate(blocks, 1):
        where = f"{DAYS[b['day']] if isinstance(b.get('day'), int) and 0 <= b['day'] < 7 else 'Unknown day'} {b.get('start') or '?'}-{b.get('end') or '?'}"
        if not isinstance(b.get("day"), int) or not 0 <= b["day"] < 7: errs.append(f"Block {i}: the day isn't valid."); continue
        if not b.get("start") or not b.get("end"): errs.append(f"{where}: the start and end times must be real times, like 4:30 PM."); continue
        if minutes(b["start"]) >= minutes(b["end"]): errs.append(f"{where}: the block must end after it starts (blocks can't go past midnight; split them)."); continue
        if minutes(b["end"]) - minutes(b["start"]) < 5: errs.append(f"{where}: blocks must be at least 5 minutes long.")
        if not (b.get("activity") or "").strip(): errs.append(f"{where}: say what the activity is.")
        if b.get("category") not in CATEGORIES: errs.append(f"{where}: unknown type '{b.get('category')}'.")
    for d in range(7):
        day = sorted([b for b in blocks if b.get("day") == d and b.get("start") and b.get("end") and minutes(b["start"]) < minutes(b["end"])], key=lambda x: minutes(x["start"]))
        for a, b in zip(day, day[1:]):
            if minutes(b["start"]) < minutes(a["end"]):
                errs.append(f"Clash on {DAYS[d]}: '{a['activity']}' ({fmt(a['start'])} to {fmt(a['end'])}) overlaps '{b['activity']}' ({fmt(b['start'])} to {fmt(b['end'])}).")
    return errs

def now_next(blocks, when):
    """What should be happening at `when` (a datetime), and what comes next (looking ahead up to a week)."""
    d, m = when.weekday(), when.hour * 60 + when.minute
    today = sorted([b for b in blocks if b["day"] == d], key=lambda b: minutes(b["start"]))
    now = next((b for b in today if minutes(b["start"]) <= m < minutes(b["end"])), None)
    nxt = None
    for k in range(8):
        dd = (d + k) % 7
        cands = sorted([b for b in blocks if b["day"] == dd and (k > 0 or minutes(b["start"]) > m)], key=lambda b: minutes(b["start"]))
        if now and k == 0: cands = [b for b in cands if minutes(b["start"]) >= minutes(now["end"])]
        if cands: nxt = dict(cands[0], days_ahead=k); break
    left = (minutes(now["end"]) - m) if now else None
    return {"now": now, "next": nxt, "minutes_left": left}

def totals(blocks):
    t = {}
    for b in blocks: t[b["category"]] = t.get(b["category"], 0) + minutes(b["end"]) - minutes(b["start"])
    return t

def grid(blocks, days):
    """Rows of time slots (from every start and end time on those days), like the printed sheet."""
    marks = sorted({minutes(b[k]) for b in blocks if b["day"] in days for k in ("start", "end")})
    rows = []
    for a, z in zip(marks, marks[1:]):
        cells = []
        for d in days:
            c = next((b for b in blocks if b["day"] == d and minutes(b["start"]) <= a < minutes(b["end"])), None)
            cells.append(c)
        if any(cells):
            rows.append({"start": f"{a // 60:02d}:{a % 60:02d}", "end": f"{z // 60:02d}:{z % 60:02d}", "mins": z - a, "cells": cells})
    return rows

# ---------------------------------------------------------------- Excel: list layout (one block per row) or grid layout (like the printed sheet)
DAY_WORDS = {"mon": [0], "tue": [1], "wed": [2], "thu": [3], "fri": [4], "sat": [5], "sun": [6], "weekday": [0, 1, 2, 3, 4], "weekdays": [0, 1, 2, 3, 4],
             "mon-fri": [0, 1, 2, 3, 4], "weekend": [5, 6], "weekends": [5, 6], "sat-sun": [5, 6], "every day": list(range(7)), "everyday": list(range(7)), "daily": list(range(7))}

def parse_days(v):
    s = str(v or "").strip().lower()
    if s in DAY_WORDS: return DAY_WORDS[s]
    out = []
    for part in re.split(r"[,/&]| and ", s):
        p = part.strip()[:3] if part.strip()[:3] in DAY_WORDS else part.strip()
        if p in DAY_WORDS: out += DAY_WORDS[p]
        elif p: return None
    return sorted(set(out)) or None

def from_excel(data):
    """Returns (blocks, problems). Accepts the list template or a grid like the printed timetable."""
    from openpyxl import load_workbook
    try: wb = load_workbook(io.BytesIO(data), data_only=True)
    except Exception: return [], ["That isn't an Excel (.xlsx) file."]
    blocks, errs = [], []
    sheets = [ws for ws in wb.worksheets if ws.title == "Blocks"] or wb.worksheets        # the portal's own download: read its block list only
    for ws in sheets:
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        for hi, row in enumerate(rows[:10]):
            heads = [str(c or "").strip().lower() for c in row]
            day_cols = {i: DAYS.index(h.title()) for i, h in enumerate(heads) if h.title() in DAYS}
            if "from" in heads and "to" in heads and day_cols:                               # grid layout
                fi, ti = heads.index("from"), heads.index("to")
                for n, r in enumerate(rows[hi + 1:], hi + 2):
                    st, en = parse_time(r[fi] if fi < len(r) else None), parse_time(r[ti] if ti < len(r) else None)
                    if not st: continue
                    if not en: en = "24:00"
                    for ci, d in day_cols.items():
                        act = str(r[ci] or "").strip() if ci < len(r) else ""
                        if act:
                            prev = next((b for b in reversed(blocks) if b["day"] == d), None)
                            if prev and prev["activity"] == act and prev["end"] == st: prev["end"] = en      # join repeated half-hours
                            else: blocks.append({"day": d, "start": st, "end": en, "activity": act, "category": guess_category(act)})
                break
            if "day" in heads and "from" in heads and "to" in heads and "activity" in heads:       # list layout
                ix = {k: heads.index(k) for k in ("day", "from", "to", "activity")}; ci = heads.index("type") if "type" in heads else (heads.index("category") if "category" in heads else None)
                for n, r in enumerate(rows[hi + 1:], hi + 2):
                    if not any(c not in (None, "") for c in r): continue
                    days = parse_days(r[ix["day"]]); st, en = parse_time(r[ix["from"]]), parse_time(r[ix["to"]]); act = str(r[ix["activity"]] or "").strip()
                    if str(r[ix["day"]] or "").upper().startswith("EXAMPLE"): continue
                    if days is None: errs.append(f"{ws.title} row {n}: '{r[ix['day']]}' isn't a day (use Monday, Mon-Fri, Weekend, Every day or a list)."); continue
                    if not st or not en: errs.append(f"{ws.title} row {n}: the times must look like 4:30 PM or 16:30."); continue
                    cat = str(r[ci] or "").strip().lower() if ci is not None else ""
                    cat = next((k for k, (lab, _) in CATEGORIES.items() if cat in (k, lab.lower())), None) or guess_category(act)
                    for d in days: blocks.append({"day": d, "start": st, "end": en, "activity": act, "category": cat})
                break
    if not blocks and not errs: errs.append("No timetable found. Use the template: columns Day, From, To, Activity, Type (or a grid with From, To and day names).")
    return blocks, errs

def to_excel(name, blocks):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from .excel_io import put
    wb = Workbook(); ws = wb.active; ws.title = "Timetable"
    ws.append(["Day", "From", "To", "Activity", "Type"]); 
    for c in ws[1]: c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="14306F")
    for b in sorted(blocks, key=lambda b: (b["day"], minutes(b["start"]))):
        put(ws, [DAYS[b["day"]], fmt(b["start"]) if b["end"] else "", fmt(b["end"]) if b["end"] != "24:00" else "midnight", b["activity"], CATEGORIES[b["category"]][0]])
    for col, w in zip("ABCDE", (12, 11, 11, 26, 18)): ws.column_dimensions[col].width = w
    h = wb.create_sheet("How to use")
    for line in (name, "", "One row per block. Day can be Monday, Mon-Fri, Weekend, Every day, or a list such as Mon, Wed, Fri.",
                 "From and To look like 4:30 PM or 16:30. A block can't go past midnight (use 'midnight' as the end).",
                 "Type is one of: " + ", ".join(lab for lab, _ in CATEGORIES.values()) + " (or leave it empty and the portal will guess).",
                 "Blocks on the same day must not overlap: the portal checks for clashes when you upload.",
                 "You can also upload a grid laid out like the printed timetable: columns From, To, Monday ... Sunday, one row per time slot."):
        put(h, [line])
    h.column_dimensions["A"].width = 110; h["A1"].font = Font(bold=True, size=14)
    from .excel_io import defuse
    defuse(wb); bio = io.BytesIO(); wb.save(bio); return bio.getvalue()

# ---------------------------------------------------------------- a photo of a timetable, read by Claude (optional)
API_URL = "https://api.anthropic.com/v1/messages"

def from_image(key, model, image_bytes, media_type="image/jpeg", timeout=120):
    """Asks Claude to read a timetable photo. Returns (blocks, problems); the parent checks the result before saving."""
    prompt = ("This is a photo of a child's weekly timetable. Return ONLY JSON: a list of blocks, each {\"day\": \"Monday\", \"from\": \"4:30 PM\", \"to\": \"5:00 PM\", \"activity\": \"Study\"}. "
              "Include every day and every block; join consecutive identical half-hours into one block; for a final open-ended item such as Bed Time use \"to\": \"midnight\".")
    body = json.dumps({"model": model, "max_tokens": 4000, "messages": [{"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": base64.b64encode(image_bytes).decode()}}, {"type": "text", "text": prompt}]}]}).encode()
    req = urllib.request.Request(API_URL, data=body, method="POST", headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r: data = json.loads(r.read())
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    return parse_claude(text)

def parse_claude(text):
    m = re.search(r"\[.*\]", text or "", re.S)
    if not m: return [], ["Claude's answer didn't contain a timetable."]
    try: items = json.loads(m.group(0))
    except ValueError: return [], ["Claude's answer couldn't be read."]
    blocks, errs = [], []
    for it in items:
        days = parse_days(it.get("day")); st, en = parse_time(it.get("from")), parse_time(it.get("to") or "midnight")
        if days is None or not st or not en: errs.append(f"Skipped an unclear block: {it}"); continue
        for d in days: blocks.append({"day": d, "start": st, "end": en, "activity": str(it.get("activity", "")).strip(), "category": guess_category(it.get("activity"))})
    return blocks, errs


def to_excel_grid(name, blocks):
    """The timetable as on the printed sheet: coloured grids for Monday to Friday and the weekend, plus a block list that can be uploaded again."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    wb = Workbook(); ws = wb.active; ws.title = "Timetable"
    thin = Side(style="thin", color="2B2B2B"); box = Border(left=thin, right=thin, top=thin, bottom=thin)
    from .excel_io import put, cell_text
    ws["A1"] = cell_text(name); ws["A1"].font = Font(bold=True, size=16); ws.row_dimensions[1].height = 26
    row = 3
    for days, label in (([0, 1, 2, 3, 4], "Monday to Friday"), ([5, 6], "Saturday and Sunday")):
        rows = grid(blocks, days)
        if not rows: continue
        ws.cell(row, 1, label).font = Font(bold=True, size=12); row += 1
        for c, h in enumerate(["From", "To"] + [DAYS[d] for d in days], 1):
            cell = ws.cell(row, c, h); cell.font = Font(bold=True, color="FFFFFF"); cell.fill = PatternFill("solid", fgColor="14306F"); cell.alignment = Alignment(horizontal="center"); cell.border = box
        row += 1
        for r in rows:
            for c, v in enumerate([fmt(r["start"]), fmt(r["end"])], 1):
                cell = ws.cell(row, c, v); cell.alignment = Alignment(horizontal="center"); cell.border = box
            for c, b in enumerate(r["cells"], 3):
                cell = ws.cell(row, c, cell_text(b["activity"]) if b else ""); cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True); cell.border = box
                if b: cell.fill = PatternFill("solid", fgColor=CATEGORIES[b["category"]][1].lstrip("#")); cell.font = Font(bold=b["category"] in ("study", "activity"))
            ws.row_dimensions[row].height = 20; row += 1
        row += 1
    ws.column_dimensions["A"].width = 11; ws.column_dimensions["B"].width = 11
    for c in range(3, 10): ws.column_dimensions[get_column_letter(c)].width = 17
    ws.page_setup.orientation = "landscape"; ws.page_setup.fitToWidth = 1; ws.sheet_properties.pageSetUpPr.fitToPage = True
    lst = wb.create_sheet("Blocks"); lst.append(["Day", "From", "To", "Activity", "Type"])
    for c in lst[1]: c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="14306F")
    for b in sorted(blocks, key=lambda b: (b["day"], minutes(b["start"]))):
        put(lst, [DAYS[b["day"]], fmt(b["start"]), fmt(b["end"]) if b["end"] != "24:00" else "midnight", b["activity"], CATEGORIES[b["category"]][0]])
        lst.cell(lst.max_row, 4).fill = PatternFill("solid", fgColor=CATEGORIES[b["category"]][1].lstrip("#"))
    for col, w in zip("ABCDE", (12, 11, 11, 26, 18)): lst.column_dimensions[col].width = w
    h = wb.create_sheet("How to use")
    for line in (name, "", "The 'Timetable' sheet is for printing. To change the timetable, edit the 'Blocks' sheet (one row per block) and upload this file on Timetables."): put(h, [line])
    h.column_dimensions["A"].width = 110
    from .excel_io import defuse
    defuse(wb); bio = io.BytesIO(); wb.save(bio); return bio.getvalue()
