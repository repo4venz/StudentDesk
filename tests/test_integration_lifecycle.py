"""Integration: the whole journey across roles, from first sign-in to the parent's charts."""
import io, re, json, datetime
import pytest
from openpyxl import load_workbook
import tests.run_all as R
from studyportal import db, themes
from tests.conftest import csrf_of, text


def test_full_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "TMP", str(tmp_path))
    app, d = R.new_portal("life"); con = db.connect(app.config["DB_PATH"]); anon = R.Client(app)
    assert "First sign-in" in text(anon.get("/setup")) or "Set up" in text(anon.get("/setup"))
    R.setup_portal(app)                                                   # first sign-in: admin, parent and child created
    assert anon.get("/setup", follow=False).status_code in (302, 303, 404)          # and the set-up page closes
    p = R.Client(app); p.login("parent", R.PW_PARENT); s = R.Client(app); s.login("student", R.PW_STUDENT)
    sid = con.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]
    picks = {k: con.execute("SELECT id FROM assessments WHERE kind = ? AND generated = 0 AND active = 1 ORDER BY id LIMIT 1", (k,)).fetchone()[0] for k in ("Homework", "Activity", "Practice Test")}
    for k, aid in picks.items(): p.post("/parent/assign", {"csrf": csrf_of(p, "/parent/students"), "sid": sid, "aid": aid, "due": ""})
    bio = con.execute("SELECT id FROM subjects WHERE name = 'Biology'").fetchone()[0]
    p.post("/parent/set-test", {"csrf": csrf_of(p, "/parent/set-test"), "student": sid, "what": f"s:{bio}", "kind": "quiz"})
    kinds = {r[0] for r in con.execute("SELECT x.kind FROM assignments a JOIN assessments x ON x.id = a.assessment_id WHERE a.student_id = ?", (sid,))}
    assert {"Homework", "Activity", "Practice Test", "Quiz"} <= kinds                     # tests, quizzes, homework and activity sheets scheduled
    tst = con.execute("SELECT test_id FROM assignments WHERE student_id = ? AND assessment_id = ?", (sid, picks["Homework"])).fetchone()[0]
    assert re.fullmatch(r"TST-\d{8}-[A-Z2-9]{4}", tst)
    jp = text(s.get(f"/go?id=  {tst.lower()} "))                                         # the child jumps in by test ID
    assert "Start" in jp and tst in jp
    h = s.text(s.post(f"/start/{picks['Homework']}", {"csrf": csrf_of(s, "/student")})); t = con.execute("SELECT * FROM attempts ORDER BY id DESC LIMIT 1").fetchone()
    assert t["test_id"] == tst and t["attempt_id"].startswith("ATT-")
    tok = re.search(r'data-csrf="([0-9a-f]+)"', h).group(1)
    qids = [r[0] for r in con.execute("SELECT id FROM questions WHERE assessment_id = ? ORDER BY pos", (picks["Homework"],))]
    con.execute("UPDATE attempts SET started_at = ? WHERE id = ?", ((datetime.datetime.now() - datetime.timedelta(minutes=20)).isoformat(sep=" ", timespec="seconds"), t["id"])); con.commit()
    r = s.c.post(f"/attempt/{t['id']}/heartbeat", json={"active": 300, "idle": 60, "q": {str(qids[0]): 120}, "qi": {str(qids[0]): 20}}, headers={"X-CSRF": tok}, environ_base=s.env(None))
    assert r.status_code == 200
    form = {"csrf": tok, "flags_sent": "1", "action": "submit"}
    for q in qids: form[f"q{q}"] = "My answer"
    s.post(f"/attempt/{t['id']}/save", form)
    assert con.execute("SELECT status FROM attempts WHERE id = ?", (t["id"],)).fetchone()[0] == "submitted"
    r = p.get(f"/go?id={t['attempt_id'].lower()}", follow=False)                       # the parent finds it by attempt ID
    assert f"/parent/attempt/{t['id']}" in r.headers["Location"]
    x = p.get(f"/parent/attempt/{t['id']}/download"); wb = load_workbook(io.BytesIO(x.data)); e = wb["Evaluation"]; hd = [c.value for c in e[1]]
    assert tst in x.headers["Content-Disposition"] and t["attempt_id"] in x.headers["Content-Disposition"]
    for row in range(2, e.max_row + 1):                                                  # Claude marks it offline
        e.cell(row, hd.index("Marks awarded") + 1, value=max(0, (e.cell(row, hd.index("Max marks") + 1).value or 1) - 1)); e.cell(row, hd.index("Feedback") + 1, value="Nearly")
    b = io.BytesIO(); wb.save(b); b.seek(0)
    page = text(p.post("/parent/upload-evaluation", {"csrf": csrf_of(p, "/parent/upload-evaluation"), "file": (b, "back.xlsx")}, content_type="multipart/form-data"))
    assert "Upload complete" in page and con.execute("SELECT status FROM attempts WHERE id = ?", (t["id"],)).fetchone()[0] == "evaluated"
    pr = text(p.get(f"/parent/progress?student={sid}"))
    assert "Recent scores" in pr and "Marks over time" in pr and "Performance by subject" in pr and "Strengths and gaps" in pr
    tm = text(p.get(f"/parent/time?student={sid}"))
    assert t["attempt_id"] in tm and "5 min active" in tm or "active" in tm
    for scheme in themes.NAMES:                                                          # every colour scheme persists across reloads
        for mode in ("light", "dark"):
            p.post("/account/display", {"csrf": csrf_of(p), "text": "normal", "font": "standard", "theme": mode, "scheme": scheme, "read_aloud": "1"})
            look = themes.resolve(scheme, mode, None)[0]
            assert f'data-theme="{look}"' in p.get("/parent").get_data(as_text=True) and f'data-theme="{look}"' in p.get("/parent/progress").get_data(as_text=True)
    assert s.get("/student").status_code == 200 and con.execute("SELECT COUNT(*) FROM responses WHERE attempt_id = ? AND marks IS NOT NULL", (t["id"],)).fetchone()[0] == len(qids)
