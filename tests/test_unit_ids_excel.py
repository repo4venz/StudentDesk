"""Unit tests: test and attempt IDs, and the Excel round trip with Claude."""
import io, re
import pytest
from openpyxl import load_workbook
from studyportal import ids as IDS, excel_io, db
from tests.conftest import csrf_of, text


@pytest.mark.parametrize("raw, expected", [("TST-20261214-A7K2", "TST-20261214-A7K2"), ("  tst-20261214-a7k2 ", "TST-20261214-A7K2"), ("att_20261214_m9p4", "ATT-20261214-M9P4"),
                                           ("TST-2026121-A7K2", None), ("ABC-20261214-A7K2", None), ("", None), ("<script>", None), ("TST-20261214-A7K2; DROP", None)])
def test_normalise(raw, expected):
    assert IDS.normalise(raw) == expected


@pytest.mark.parametrize("subject, kind, slug_part, code", [("Biology", "Activity", "biology", "ACT"), ("Maths / Further: Ünïcode", "Homework", "maths-further-n-code", "HWK"),
                                                            ("../../etc/passwd", "Quiz", "etc-passwd", "QUZ"), ("", "Surprise Test", "subject", "SUR"), ("Physics", "Practice Test", "physics", "TST")])
def test_filename_is_safe(subject, kind, slug_part, code):
    name = IDS.filename("TST-20261214-A7K2", "att-20261214-m9p4", subject, kind)
    assert name == f"TST-20261214-A7K2_ATT-20261214-M9P4_{slug_part}_{code}.xlsx"
    assert "/" not in name and "\\" not in name and ".." not in name


def test_collisions_are_retried_and_duplicates_refused(portal, monkeypatch):
    taken = portal.one("SELECT attempt_id FROM attempts LIMIT 1")[0]
    seq = iter([taken[-4:], taken[-4:], "ZZZZ"])
    monkeypatch.setattr(IDS, "_suffix", lambda: next(seq))
    fresh = IDS._new(portal.con, "ATT", taken[4:12], IDS.ATT_TAKEN)
    assert fresh == f"ATT-{taken[4:12]}-ZZZZ"
    with pytest.raises(Exception):
        portal.con.execute("UPDATE attempts SET attempt_id = ? WHERE id = (SELECT MAX(id) FROM attempts)", (taken,))
    portal.con.rollback()


def test_every_row_has_ids_and_scheduled_attempts_share_the_test_id(portal):
    assert portal.one("SELECT COUNT(*) FROM attempts WHERE attempt_id IS NULL OR test_id IS NULL")[0] == 0
    assert portal.one("SELECT COUNT(*) FROM assignments WHERE test_id IS NULL")[0] == 0
    n = portal.one("SELECT COUNT(DISTINCT attempt_id) FROM attempts")[0]
    assert n == portal.one("SELECT COUNT(*) FROM attempts")[0]


def test_backfill_fills_only_gaps_and_keeps_pairs(portal):
    con = portal.con; a = portal.one("SELECT id, attempt_id, test_id FROM attempts ORDER BY id LIMIT 1")
    con.execute("UPDATE attempts SET attempt_id = NULL WHERE id = ?", (a[0],)); con.commit()
    assert IDS.ensure(con, "20261214") == 1
    assert portal.one("SELECT test_id FROM attempts WHERE id = ?", (a[0],))[0] == a[2]


@pytest.mark.parametrize("typed", ["{id}", "{id_lower}", "  {id}  ", "{id_lower}\t"])
def test_student_opens_own_attempt_case_insensitive(portal, clients, typed):
    tid = portal.ids["in_progress"]; aid_ = portal.one("SELECT attempt_id FROM attempts WHERE id = ?", (tid,))[0]
    r = clients["student"].get("/go?id=" + typed.format(id=aid_, id_lower=aid_.lower()), follow=False)
    assert r.status_code in (302, 303) and f"/attempt/{tid}" in r.headers["Location"]


def export(portal, clients, tid):
    x = clients["parent"].get(f"/parent/attempt/{tid}/download")
    return x, load_workbook(io.BytesIO(x.data))


def upload(clients, wb):
    b = io.BytesIO(); wb.save(b); b.seek(0); p = clients["parent"]
    return text(p.post("/parent/upload-evaluation", {"csrf": csrf_of(p, "/parent/upload-evaluation"), "file": (b, "back.xlsx")}, content_type="multipart/form-data"))


def fill(wb, value=1):
    e = wb["Evaluation"]; h = [c.value for c in e[1]]
    for r in range(2, e.max_row + 1): e.cell(r, h.index("Marks awarded") + 1, value=value)
    return e, h


@pytest.mark.parametrize("edit, message", [
    (lambda e, h: e.cell(2, h.index("Test ID") + 1, value="TST-20200101-AAAA"), "Row 2, Test ID"),
    (lambda e, h: e.cell(2, h.index("Attempt ID") + 1, value="ATT-20200101-AAAA"), "isn't in the portal"),
    (lambda e, h: e.cell(2, h.index("Question ID") + 1, value="Y9-XX-Q99999"), "Row 2, Question ID"),
    (lambda e, h: e.cell(3, h.index("Marks awarded") + 1, value=-1), "outside 0 to"),
    (lambda e, h: e.cell(3, h.index("Marks awarded") + 1, value=999), "outside 0 to"),
    (lambda e, h: e.cell(3, h.index("Marks awarded") + 1, value="lots"), "isn't a number"),
    (lambda e, h: e.cell(3, h.index("Q no") + 1, value="Q99"), "Don't change the ID columns")])
def test_excel_mismatches_change_nothing(portal, clients, edit, message):
    tid = portal.ids["submitted"]; other = portal.ids["evaluated"]
    before_other = portal.q("SELECT question_id, marks, feedback FROM responses WHERE attempt_id = ? ORDER BY question_id", (other,))
    x, wb = export(portal, clients, tid); e, h = fill(wb); edit(e, h)
    page = upload(clients, wb)
    assert "Nothing was changed" in page and message in page
    assert portal.one("SELECT status FROM attempts WHERE id = ?", (tid,))[0] == "submitted"
    assert portal.one("SELECT COUNT(*) FROM responses WHERE attempt_id = ? AND marks IS NOT NULL", (tid,))[0] == 0      # rolled back: not even the good rows
    assert portal.q("SELECT question_id, marks, feedback FROM responses WHERE attempt_id = ? ORDER BY question_id", (other,)) == before_other


@pytest.mark.parametrize("mark", ["zero", "max"])
def test_excel_boundary_marks_are_accepted(portal, clients, mark):
    tid = portal.ids["submitted"]
    x, wb = export(portal, clients, tid); e, h = fill(wb, 0)
    if mark == "max":
        for r in range(2, e.max_row + 1): e.cell(r, h.index("Marks awarded") + 1, value=e.cell(r, h.index("Max marks") + 1).value)
    page = upload(clients, wb)
    assert "Upload complete" in page and portal.one("SELECT status FROM attempts WHERE id = ?", (tid,))[0] == "evaluated"
    sc = portal.one("SELECT score, max_score FROM attempts WHERE id = ?", (tid,))
    assert sc[0] == (0 if mark == "zero" else sc[1])


def test_excel_file_name_and_contents(portal, clients):
    tid = portal.ids["submitted"]; t = portal.one("SELECT test_id, attempt_id FROM attempts WHERE id = ?", (tid,))
    x, wb = export(portal, clients, tid)
    name = re.search(r'filename="?([^";]+)', x.headers["Content-Disposition"]).group(1)
    assert re.fullmatch(rf"{t[0]}_{t[1]}_[a-z0-9-]+_(TST|QUZ|HWK|ACT|SUR|PRC)\.xlsx", name)
    assert wb.sheetnames == ["How to use", "Details", "Evaluation", "Summary"]
    rows = list(wb["Evaluation"].iter_rows(min_row=2, values_only=True))
    assert rows and all(r[0] == t[0] and r[1] == t[1] and r[2] == "student" and r[10] for r in rows)


def test_another_family_cannot_mark_with_the_file(portal, clients):
    tid = portal.ids["submitted"]; x, wb = export(portal, clients, tid); fill(wb)
    b = io.BytesIO(); wb.save(b); b.seek(0); o = clients["parent2"]
    page = text(o.post("/parent/upload-evaluation", {"csrf": csrf_of(o, "/parent/upload-evaluation"), "file": (b, "x.xlsx")}, content_type="multipart/form-data"))
    # 38.0 (V38-B8): another family's attempt gets the same answer as an attempt that doesn't exist, so a file can't be used to probe IDs
    assert "isn't in the portal as one of your children's attempts" in page and "isn't linked to your account" not in page and portal.one("SELECT status FROM attempts WHERE id = ?", (tid,))[0] == "submitted"
