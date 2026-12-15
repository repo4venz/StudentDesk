"""Optional real-time marking with the Claude API (Messages API, called directly with urllib)."""
import json, re, threading, time, urllib.request, urllib.error
from . import db, excel_io, problems, config
from .friendly import Problem, why, details

API_URL = "https://api.anthropic.com/v1/messages"
MODELS = [("claude-sonnet-5-5", "Claude Sonnet 5.5 (recommended)"), ("claude-haiku-5-5", "Claude Haiku 5.5 (fastest, lowest cost)"), ("claude-opus-5-5", "Claude Opus 5.5 (most thorough)")]

SYSTEM = ("You are an experienced, encouraging UK secondary-school science teacher marking a Year 7 student's work. "
          "Mark each answer strictly against its mark scheme, but accept correct answers written in the student's own words and ignore spelling unless the word itself is being tested. "
          "Give half marks only when the mark scheme allows them. An unanswered question scores 0. Write feedback directly to the student in plain, kind language. "
          "Reply with JSON only, no other text, in exactly this form: "
          '{"questions": [{"qno": "Q1", "marks": 1, "feedback": "...", "model_answer": "..."}], '
          '"strengths": "...", "improvements": "...", "overall": "..."}')

RETRY = {429, 500, 502, 503, 504, 529}

def call_claude(key, model, system, user, max_tokens=12000, timeout=240, tries=3):
    """One Messages API call over HTTPS (certificate checked by Python). Retries when the service is busy."""
    body = json.dumps({"model": model, "max_tokens": max_tokens, "system": system, "messages": [{"role": "user", "content": user}]}).encode("utf-8")
    last = None
    for attempt in range(tries):
        req = urllib.request.Request(API_URL, data=body, method="POST", headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            if e.code in (401, 403): raise Problem("The Claude API key wasn't accepted. Check it in Settings > Claude API key.", f"Claude API {e.code}: {detail}")
            if "credit balance" in detail.lower(): raise Problem("The Claude account behind this key has run out of credit. Top it up at console.anthropic.com, then try again.", f"Claude API {e.code}: {detail}")
            if e.code == 429: last = Problem("Claude is busy, or this key reached its limit for now. Try again in a few minutes.", f"Claude API {e.code}: {detail}")
            elif e.code >= 500: last = Problem("Claude's service is busy or having problems. Try again in a few minutes.", f"Claude API {e.code}: {detail}")
            else: last = Problem("Claude didn't accept the request. If it keeps happening, try a different model in Settings.", f"Claude API {e.code}: {detail}")
            if e.code not in RETRY: raise last
        except urllib.error.URLError as e:
            last = Problem("The laptop couldn't reach Claude. Check the internet connection and try again.", f"URLError: {e.reason}")
        time.sleep(2 ** attempt * 3)
    else:
        raise last
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    if data.get("stop_reason") == "max_tokens": raise Problem("Claude's reply was too long and was cut off. Try a smaller piece of work or a different model.")
    return text

def used_today(con):
    return con.execute("SELECT COUNT(*) FROM api_usage WHERE substr(ts, 1, 10) = ?", (db.now()[:10],)).fetchone()[0]

def parse_json(text):
    t = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j < 0: raise Problem("Claude's reply couldn't be read. Try again; if it keeps happening, use the spreadsheet marking instead.", "No JSON in Claude's reply")
    return json.loads(t[i:j + 1])

def build_prompt(con, attempt_id):
    a = con.execute("SELECT t.*, x.code, x.title, s.name AS subject FROM attempts t JOIN assessments x ON x.id = t.assessment_id JOIN subjects s ON s.id = x.subject_id WHERE t.id = ?", (attempt_id,)).fetchone()
    items = []
    for q in con.execute("SELECT q.*, r.answer AS given, r.working FROM questions q LEFT JOIN responses r ON r.question_id = q.id AND r.attempt_id = ? WHERE q.assessment_id = ? ORDER BY q.pos", (attempt_id, a["assessment_id"])):
        items.append({"qno": q["qno"], "section": q["section"], "max_marks": q["marks"], "question": excel_io.question_as_text(q), "mark_scheme": q["answer"],
                      "question_type": q["qtype"], "student_answer": (q["given"] or "(not answered)") + (f"\nRough work shown: {q['working']}" if q["working"] else "")})
    user = (f"Subject: {a['subject']}. Assessment: {a['code']}: {a['title'] or ''}.\n"
            "Mark every question below. For MCQ questions the mark_scheme is the correct letter. "
            "Then summarise the student's strengths, the areas to improve (be specific about topics and skills), and give overall feedback with next steps.\n\n"
            + json.dumps(items, ensure_ascii=False, indent=1))
    return user

def family_of(con, user_id, role):
    """A family is counted by the lowest id of the parents linked to its children (admins: 0)."""
    if role == "student":
        r = con.execute("SELECT MIN(parent_id) FROM parent_links WHERE student_id = ?", (user_id,)).fetchone()
        return r[0] or 0
    if role in ("parent",) or role == "admin_parent":
        r = con.execute("SELECT MIN(pl2.parent_id) FROM parent_links pl JOIN parent_links pl2 ON pl2.student_id = pl.student_id WHERE pl.parent_id = ?", (user_id,)).fetchone()
        return r[0] or user_id
    return 0


def month_used(con, family):
    start = __import__("studyportal.timekeeper", fromlist=["now"]).now().strftime("%Y-%m-01")
    return con.execute("SELECT COUNT(*) FROM api_usage WHERE family_id = ? AND ts >= ?", (family, start)).fetchone()[0]


def check_family_limit(con, s, family, db_path=None):
    """Stops Claude once a family reaches its monthly limit; warns its parents once a month at 80%."""
    cap = int(s.get(f"claude_month_cap_{family}") or 0)
    if not cap or not family: return
    used = month_used(con, family); month = __import__("studyportal.timekeeper", fromlist=["now"]).now().strftime("%Y-%m")
    if used >= cap: raise Problem(f"Your family's Claude limit for this month ({cap}) has been reached. A parent can raise it in Settings > Claude API key, or mark with the spreadsheet.")
    if used + 1 >= 0.8 * cap and s.get(f"claude_warned_{family}") != month:
        db.set_setting(con, f"claude_warned_{family}", month, db_path)
        kid = con.execute("SELECT student_id FROM parent_links WHERE parent_id = ? LIMIT 1", (family,)).fetchone()
        if kid: db.notify(con, f"Your family has used {used + 1} of its {cap} Claude uses this month.", "/settings/claude", student_id=kid[0], audience="parents", level="important")   # only this family's parents


def evaluate(attempt_id, db_path=None, key=None):
    con = db.connect(db_path)
    try:
        s = db.get_settings(con, db_path)
        if key is not None: s = dict(s, claude_key=key)          # the family's own key (never another parent's)
        if not s.get("claude_key"):
            raise Problem("There's no Claude API key to use. Save one in Settings > Claude API key, or mark the work with the spreadsheet instead.")
        cap = int(s.get("claude_daily_cap") or 0)
        if cap and used_today(con) >= cap: raise Problem(f"Today's limit of {cap} Claude markings has been reached. Mark with the spreadsheet instead, or try again tomorrow.")
        fam = family_of(con, con.execute("SELECT student_id FROM attempts WHERE id = ?", (attempt_id,)).fetchone()[0], "student")
        check_family_limit(con, s, fam, db_path)
        con.execute("INSERT INTO api_usage(ts, attempt_id, ok, detail, family_id) VALUES (?, ?, 0, 'started', ?)", (db.now(), attempt_id, fam)); con.commit()
        con.execute("UPDATE attempts SET eval_status = 'running' WHERE id = ?", (attempt_id,)); con.commit()
        result = parse_json(call_claude(s["claude_key"], s.get("claude_model") or "claude-sonnet-5-5", SYSTEM, build_prompt(con, attempt_id)))
        a = con.execute("SELECT * FROM attempts WHERE id = ?", (attempt_id,)).fetchone()
        qs = {q["qno"]: q for q in con.execute("SELECT * FROM questions WHERE assessment_id = ?", (a["assessment_id"],))}
        for item in result.get("questions", []):
            q = qs.get(str(item.get("qno", "")).strip())
            if not q: continue
            try: marks = max(0.0, min(float(item.get("marks", 0)), q["marks"] or 0))
            except (TypeError, ValueError): marks = 0.0
            prev = con.execute("SELECT marks FROM responses WHERE attempt_id = ? AND question_id = ?", (attempt_id, q["id"])).fetchone()
            if q["qtype"] == "MCQ" and prev and prev["marks"] is not None: marks = prev["marks"]   # keep the automatic MCQ mark
            con.execute("INSERT INTO responses(attempt_id, question_id, marks, feedback, model_answer) VALUES (?,?,?,?,?) ON CONFLICT(attempt_id, question_id) DO UPDATE SET "
                        "marks = excluded.marks, feedback = excluded.feedback, model_answer = excluded.model_answer", (attempt_id, q["id"], marks, str(item.get("feedback", "")), str(item.get("model_answer", ""))))
        con.execute("UPDATE attempts SET strengths = ?, improvements = ?, overall = ? WHERE id = ?", (str(result.get("strengths", "")), str(result.get("improvements", "")), str(result.get("overall", "")), attempt_id))
        complete, got, mx = db.recompute_attempt(con, attempt_id)
        con.execute("UPDATE attempts SET status = ?, eval_source = 'claude_api', eval_status = 'done', evaluated_at = ? WHERE id = ?", ("evaluated" if complete else "submitted", db.now(), attempt_id))
        sid = con.execute("SELECT student_id FROM attempts WHERE id = ?", (attempt_id,)).fetchone()[0]
        db.notify(con, f"Claude marked attempt {attempt_id}: {got:g} / {mx:g}", f"/parent/attempt/{attempt_id}", student_id=sid, audience="parents")
        con.execute("UPDATE api_usage SET ok = 1, detail = 'done' WHERE id = (SELECT MAX(id) FROM api_usage WHERE attempt_id = ?)", (attempt_id,))
        con.commit()
    except Exception as e:
        con.rollback()
        plain = why(e, "Claude")
        con.execute("UPDATE attempts SET eval_status = ? WHERE id = ?", ("error: Claude couldn't mark this. " + plain, attempt_id)); con.commit()
        db.log(con, None, "Claude marking failed", plain[:200]); con.commit()
        try: problems.write(db.data_dir_of(db_path or config.paths()["db"]), "Marking with Claude failed", details(e), user="(background)", told="Claude couldn't mark this. " + plain, kind="operation", area="CLAUDE")
        except Exception: pass
    finally:
        con.close()

def evaluate_in_background(attempt_id, db_path=None, key=None):
    threading.Thread(target=evaluate, args=(attempt_id, db_path, key), daemon=True).start()

def test_key(key, model):
    text = call_claude(key, model, "Reply with the single word OK.", "Say OK.", max_tokens=10, timeout=60)
    return text.strip()
