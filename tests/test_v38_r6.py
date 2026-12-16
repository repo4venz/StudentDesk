"""38.0 R6: the name Student Desk everywhere, and the data folder's one-time move into StudentDesk (decisions D38-51 to D38-58).

Every test builds its own home folders (LOCALAPPDATA and PROGRAMDATA point into pytest's tmp_path) and removes STUDYDESK_DATA and STUDENTDESK_DATA,
so the move is tested exactly as a real start would run it, without touching any real folder. The check for another running portal and the
icacls lock for an all-users install are replaced by fakes: a real icacls on a temporary folder would lock this (non-administrator) account out."""
import gc, hashlib, io, json, os, re, shutil, sqlite3, sys, time, types, zipfile
import pytest

import tests.run_all as R
from tests.conftest import text
from studyportal import config, datafolder as DF, db, backup, offsite, problems

# ---------------------------------------------------------------------------------------------- isolated homes
@pytest.fixture
def homes(tmp_path, monkeypatch):
    for v in ("STUDYDESK_DATA", "STUDENTDESK_DATA"): monkeypatch.delenv(v, raising=False)
    local, prog, home = tmp_path / "Local", tmp_path / "ProgramData", tmp_path / "home"
    for d in (local, prog, home): d.mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(local)); monkeypatch.setenv("PROGRAMDATA", str(prog)); monkeypatch.setenv("ALLUSERSPROFILE", str(prog))
    monkeypatch.setenv("HOME", str(home)); monkeypatch.setenv("USERPROFILE", str(home)); monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setattr(R, "TMP", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", config.DATA_DIR); monkeypatch.setattr(config, "PENDING_MOVE", None)    # restored after the test
    monkeypatch.setattr(DF, "IN_USE", lambda src: "")                  # never asks the real port 5000 (the local copy may be running there)
    locks = []
    def fake_lock(folder):
        locks.append((folder, sorted(os.listdir(folder))))            # what was in it when it was locked
    monkeypatch.setattr(DF, "_lock_machine", fake_lock)
    ns = types.SimpleNamespace(tmp=str(tmp_path), local=str(local), prog=str(prog), home=str(home), locks=locks)
    ns.user_new = os.path.join(ns.local, "StudentDesk"); ns.user_old = os.path.join(ns.local, "StudyDesk")
    ns.machine_new = os.path.join(ns.prog, "StudentDesk"); ns.machine_old = os.path.join(ns.prog, "StudyDesk")
    return ns


def refresh():
    """What a fresh start of the program sees (config resolves the folder when it is imported)."""
    config.DATA_DIR = config.default_data_dir(); return config.DATA_DIR, config.PENDING_MOVE


def make_portal(folder, machine=False, extra_rows=3):
    """A portal as an older version left it: database with people and history, keys, pictures, certificates, logs and a backup."""
    from studyportal.app import create_app
    os.makedirs(folder, exist_ok=True)
    app = create_app(os.path.join(folder, "portal.db"))
    con = db.connect(os.path.join(folder, "portal.db"))
    R.mkuser(con, folder, "boss", "Boss", "admin", R.PW_ADMIN)              # a new portal already has the default "admin"
    R.mkuser(con, folder, "kid", "Kid", "student", "Kid-Pass-2026x", None, "Year 7")
    R.mkuser(con, folder, "auditor", "Auditor", "admin", "Audit-Pass-2026x", "auditor")
    for i in range(extra_rows): db.notify(con, f"History before the move {i}", "", audience="admin")
    con.commit(); con.close()
    files = {"media/q1.png": b"\x89PNG fake picture", "media/sub/deep.txt": b"nested file", "certs/portal.crt": b"certificate",
             "logs/audit-2026-12-01.jsonl": b'{"action": "old entry"}\n', "uploads/keep.txt": b"an upload"}
    for rel, data in files.items():
        p = os.path.join(folder, *rel.split("/")); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "wb").write(data)
    bk = backup.make_backup(folder, "daily")
    os.replace(bk, os.path.join(os.path.dirname(bk), "StudyDesk-backup-20261201-010203-daily.zip"))      # named as before 38.0
    if machine: open(os.path.join(folder, "machine.flag"), "w").write("Installed for all users")
    del app; gc.collect()
    return folder


def tree(folder, skip=(DF.NOTE, "portal.db-wal", "portal.db-shm")):
    out = {}
    for root, _d, names in os.walk(folder):
        for n in names:
            rel = os.path.relpath(os.path.join(root, n), folder).replace(os.sep, "/")
            if rel in skip: continue
            out[rel] = hashlib.sha256(open(os.path.join(root, n), "rb").read()).hexdigest()
    return out


def counts(path):
    c = sqlite3.connect(path)
    try: return DF._counts(c)
    finally: c.close()


def start(db_path=None):
    from studyportal.app import create_app
    app = create_app(db_path); return app


def admin_notices(path):
    c = sqlite3.connect(path)
    try: return [r[0] for r in c.execute("SELECT text FROM notifications WHERE audience = 'admin' ORDER BY id")]
    finally: c.close()


def audit_actions(folder):
    out = []
    for fn in os.listdir(os.path.join(folder, "logs")):
        if fn.startswith("audit-"):
            for line in open(os.path.join(folder, "logs", fn), encoding="utf-8"):
                try: out.append(json.loads(line).get("action", ""))
                except ValueError: pass
    return out


def no_staging(parent): return not [n for n in os.listdir(parent) if n.startswith(DF.STAGING)]


# ============================================================================================== fresh installs
def test_fresh_install_uses_the_studentdesk_folder(homes):
    folder, pending = refresh()
    assert (folder, pending) == (homes.user_new, None)
    app = start()
    assert app.config["PATHS"]["data"] == homes.user_new and os.path.isfile(os.path.join(homes.user_new, "portal.db"))
    assert not os.path.exists(homes.user_old) and not os.path.exists(os.path.join(homes.user_new, DF.MARKER))
    assert not any("data folder" in n.lower() for n in admin_notices(os.path.join(homes.user_new, "portal.db")))
    assert DF.status(homes.user_new) is None


def test_an_all_users_install_uses_programdata_studentdesk(homes):
    os.makedirs(homes.machine_new); open(os.path.join(homes.machine_new, "machine.flag"), "w").write("x")
    assert refresh() == (homes.machine_new, None)
    assert config.machine_data_dir() == homes.machine_new


# ============================================================================================== the one-time move
def test_an_older_folder_is_copied_checked_used_and_kept_untouched(homes):
    make_portal(homes.user_old)
    before, rows = tree(homes.user_old), counts(os.path.join(homes.user_old, "portal.db"))
    assert refresh() == (homes.user_old, (homes.user_old, homes.user_new))
    app = start()
    new = app.config["PATHS"]["data"]
    assert new == homes.user_new and config.DATA_DIR == homes.user_new and config.PENDING_MOVE is None, admin_notices(os.path.join(new, "portal.db"))[-1:]
    # every file came across byte for byte, and every row (the new folder's database is then upgraded by adding only)
    after = tree(homes.user_new, skip=(DF.MARKER, "portal.db", "portal.db-wal", "portal.db-shm"))
    for rel, h in before.items():
        if rel == "portal.db": continue
        if rel.startswith("logs/"):                                                    # the started portal adds to its logs: the old entries come first
            assert rel in after, rel
            if rel.endswith(".jsonl"):
                assert open(os.path.join(homes.user_new, *rel.split("/")), "rb").read().startswith(open(os.path.join(homes.user_old, *rel.split("/")), "rb").read()), rel
            continue
        assert after.get(rel) == h, rel
    new_rows = counts(os.path.join(homes.user_new, "portal.db"))
    for t, n in rows.items(): assert new_rows.get(t, 0) >= n, t
    # the older folder: only a note was added
    assert tree(homes.user_old) == before
    note = open(os.path.join(homes.user_old, DF.NOTE), encoding="utf-8").read()
    assert homes.user_new in note
    # the record of what was copied and checked
    info = json.load(open(os.path.join(homes.user_new, DF.MARKER), encoding="utf-8"))
    assert info["from"] == os.path.abspath(homes.user_old) and info["to"] == os.path.abspath(homes.user_new)
    assert info["files"] == len(before) - 1 and info["rows"] == sum(rows.values()) and info["tables"] == len(rows) and info["links_skipped"] == []
    # admins are told, and the audit log says so
    notes = admin_notices(os.path.join(homes.user_new, "portal.db"))
    assert any("The data folder is now" in n and homes.user_new in n for n in notes)
    assert "Data folder moved to StudentDesk" in audit_actions(homes.user_new)
    assert "History before the move 2" in " ".join(notes)                            # the history came with it


def test_the_database_upgrade_happens_in_the_new_folder_only(homes):
    """The older folder keeps the database version an older program can open, so a rollback can use it as it is."""
    make_portal(homes.user_old)
    c = sqlite3.connect(os.path.join(homes.user_old, "portal.db")); c.execute(f"PRAGMA user_version = {db.LATEST - 1}"); c.commit(); c.close()
    refresh(); start()
    v = lambda p: sqlite3.connect(p).execute("PRAGMA user_version").fetchone()[0]
    assert v(os.path.join(homes.user_new, "portal.db")) == db.LATEST
    assert v(os.path.join(homes.user_old, "portal.db")) == db.LATEST - 1


def test_starting_again_changes_nothing_and_never_overwrites_newer_data(homes):
    make_portal(homes.user_old); refresh(); app = start(); del app; gc.collect()
    marker = open(os.path.join(homes.user_new, DF.MARKER), encoding="utf-8").read()
    c = db.connect(os.path.join(homes.user_new, "portal.db")); db.notify(c, "Work after the move", "", audience="admin"); c.commit(); c.close()
    c = db.connect(os.path.join(homes.user_old, "portal.db")); db.notify(c, "Written to the old folder later", "", audience="admin"); c.commit(); c.close()
    assert refresh() == (homes.user_new, None)
    for _ in range(2):
        app = start(); del app; gc.collect()
    notes = " ".join(admin_notices(os.path.join(homes.user_new, "portal.db")))
    assert "Work after the move" in notes and "Written to the old folder later" not in notes
    assert open(os.path.join(homes.user_new, DF.MARKER), encoding="utf-8").read() == marker
    assert sum("The data folder is now" in n for n in admin_notices(os.path.join(homes.user_new, "portal.db"))) == 1


def test_a_failed_move_is_safe_and_tried_again_at_the_next_start(homes, monkeypatch):
    make_portal(homes.user_old); rows = counts(os.path.join(homes.user_old, "portal.db"))
    real = DF.copy_verified
    def broken(*a, **k): raise OSError("the disk is full")
    monkeypatch.setattr(DF, "copy_verified", broken)
    refresh(); app = start()
    assert app.config["PATHS"]["data"] == homes.user_old and config.PENDING_MOVE == (homes.user_old, homes.user_new)
    assert not os.path.exists(homes.user_new) and not os.path.exists(os.path.join(homes.user_old, DF.NOTE)) and no_staging(homes.local)
    now_rows = counts(os.path.join(homes.user_old, "portal.db"))                       # the portal carries on in the older folder, with all its data
    assert all(now_rows.get(k, 0) >= n for k, n in rows.items())
    assert not os.path.exists(homes.user_new + ".lock")
    notes = admin_notices(os.path.join(homes.user_old, "portal.db"))
    assert any("couldn't be moved" in n and "the disk is full" in n and "Nothing was lost" in n for n in notes)
    errs = problems.search(homes.user_old, q="Moving the data folder")
    assert errs and errs[0]["title"] == "Moving the data folder to StudentDesk failed"
    assert "Data folder not moved" in audit_actions(homes.user_old)
    # Health says so (amber), for the admin
    c = R.Client(app); c.login("boss", R.PW_ADMIN)
    h = text(c.get("/admin/health"))
    assert "Data folder" in h and f"Still using the older folder {homes.user_old}" in h
    del app, c; gc.collect()
    # the next start tries again, and succeeds
    monkeypatch.setattr(DF, "copy_verified", real)
    app = start(); assert app.config["PATHS"]["data"] == homes.user_new and config.PENDING_MOVE is None


@pytest.mark.parametrize("name", DF.LEGACY_NAMES)
def test_every_older_folder_name_is_found(homes, name):
    src = os.path.join(homes.local, name); make_portal(src)
    folder, pending = refresh()
    assert pending and DF._key(pending[0]) == DF._key(src) and pending[1] == homes.user_new
    msg, ok = config.move_data_folder()
    assert ok and config.DATA_DIR == homes.user_new and os.path.isfile(os.path.join(homes.user_new, "portal.db"))


def test_with_several_older_folders_the_most_recently_used_is_moved_and_the_others_named(homes):
    a = make_portal(os.path.join(homes.local, "Study Desk portal")); b = make_portal(homes.user_old)
    t = time.time(); os.utime(os.path.join(a, "portal.db"), (t - 86400, t - 86400)); os.utime(os.path.join(b, "portal.db"), (t, t))
    folder, pending = refresh()
    assert DF._key(pending[0]) == DF._key(b)
    msg, ok = config.move_data_folder()
    assert ok and "Other old data folders were found and left as they are" in msg and "Study Desk portal" in msg
    assert os.path.isfile(os.path.join(a, "portal.db")) and not os.path.exists(os.path.join(a, DF.NOTE))


def test_a_folder_chosen_with_an_environment_variable_is_never_moved(homes, monkeypatch):
    make_portal(homes.user_old)
    own = os.path.join(homes.tmp, "Mine", "StudyDesk"); os.makedirs(own)
    monkeypatch.setenv("STUDYDESK_DATA", own)
    assert refresh() == (own, None)
    assert DF.migrate(homes.user_old, homes.user_new) == (homes.user_old, None, True) and not os.path.exists(homes.user_new)
    newer = os.path.join(homes.tmp, "Chosen"); monkeypatch.setenv("STUDENTDESK_DATA", newer)
    assert refresh() == (newer, None)                                                   # the new name wins when both are set
    assert config.env("DATA") == newer


@pytest.mark.parametrize("damage", ["not a database", "damaged pages"])
def test_a_damaged_database_stops_the_move_and_leaves_no_half_copy(homes, damage):
    make_portal(homes.user_old); p = os.path.join(homes.user_old, "portal.db")
    if damage == "not a database": open(p, "wb").write(b"this is not an SQLite file" * 100)
    else:
        b = bytearray(open(p, "rb").read()); mid = len(b) // 2
        b[mid:mid + 8192] = b"\xff" * 8192; open(p, "wb").write(bytes(b))
    before = tree(homes.user_old)
    folder, msg, ok = DF.migrate(homes.user_old, homes.user_new)
    assert not ok and folder == homes.user_old and "Nothing was lost" in msg
    assert not os.path.exists(homes.user_new) and no_staging(homes.local) and not os.path.exists(homes.user_new + ".lock")
    assert tree(homes.user_old) == before


def test_not_enough_disk_space_stops_the_move(homes, monkeypatch):
    make_portal(homes.user_old)
    monkeypatch.setattr(DF.shutil, "disk_usage", lambda p: types.SimpleNamespace(total=10 ** 9, used=10 ** 9, free=1024))
    folder, msg, ok = DF.migrate(homes.user_old, homes.user_new)
    assert not ok and "not enough free space" in msg and not os.path.exists(homes.user_new) and no_staging(homes.local)


def test_a_move_already_running_is_left_alone_but_a_stale_lock_is_cleared(homes):
    make_portal(homes.user_old); lock = homes.user_new + ".lock"
    open(lock, "w").write("4242")
    folder, msg, ok = DF.migrate(homes.user_old, homes.user_new)
    assert not ok and "another start of the portal was moving it" in msg and os.path.exists(lock) and not os.path.exists(homes.user_new)
    old = time.time() - DF.LOCK_STALE - 60; os.utime(lock, (old, old))
    folder, msg, ok = DF.migrate(homes.user_old, homes.user_new)
    assert ok and folder == homes.user_new and not os.path.exists(lock)


def test_another_running_portal_postpones_the_move(homes, monkeypatch):
    make_portal(homes.user_old)
    monkeypatch.setattr(DF, "IN_USE", lambda src: "the portal is running from the old folder (process 99)")
    folder, msg, ok = DF.migrate(homes.user_old, homes.user_new)
    assert not ok and "process 99" in msg and not os.path.exists(homes.user_new)


def test_in_use_sees_a_live_portal_pid_but_not_its_own(homes, monkeypatch):
    from studyportal import launcher
    src = make_portal(homes.user_old)
    monkeypatch.setattr(launcher, "answering", lambda *a, **k: False)
    monkeypatch.setattr(launcher, "alive", lambda pid: pid == 4321)
    json.dump({"pid": 4321}, open(os.path.join(src, "portal.pid"), "w"))
    assert "process 4321" in DF.in_use(src)
    json.dump({"pid": os.getpid()}, open(os.path.join(src, "portal.pid"), "w"))
    assert DF.in_use(src) == ""
    monkeypatch.setattr(launcher, "answering", lambda *a, **k: True)
    assert "answering on the portal's port" in DF.in_use(src)


def test_an_empty_studentdesk_folder_is_replaced_and_anything_else_is_set_aside(homes):
    make_portal(homes.user_old)
    os.makedirs(os.path.join(homes.user_new, "media", "empty"))
    folder, msg, ok = DF.migrate(homes.user_old, homes.user_new)
    assert ok and "renamed" not in msg and not [n for n in os.listdir(homes.local) if "set aside" in n]
    # once more, with a StudentDesk folder that holds something (but no portal)
    shutil.rmtree(homes.user_new); os.makedirs(homes.user_new); open(os.path.join(homes.user_new, "notes.txt"), "w").write("mine")
    folder, msg, ok = DF.migrate(homes.user_old, homes.user_new)
    aside = [n for n in os.listdir(homes.local) if n.startswith("StudentDesk (set aside before the move")]
    assert ok and len(aside) == 1 and aside[0] in msg
    assert open(os.path.join(homes.local, aside[0], "notes.txt")).read() == "mine"


def test_a_copy_left_unfinished_by_an_earlier_start_is_cleared(homes):
    make_portal(homes.user_old)
    left = os.path.join(homes.local, DF.STAGING + "20261216-000000-1"); os.makedirs(os.path.join(left, "media")); open(os.path.join(left, "portal.db"), "w").write("half")
    folder, msg, ok = DF.migrate(homes.user_old, homes.user_new)
    assert ok and not os.path.exists(left) and no_staging(homes.local)


def test_rows_still_in_the_write_ahead_log_are_copied(homes):
    make_portal(homes.user_old)
    keep = sqlite3.connect(os.path.join(homes.user_old, "portal.db")); keep.execute("PRAGMA journal_mode = WAL"); keep.execute("PRAGMA wal_autocheckpoint = 0")
    keep.execute("INSERT INTO notifications(ts, text, link, audience) VALUES (?, ?, '', 'admin')", (db.now(), "only in the WAL")); keep.commit()
    try:
        assert os.path.getsize(os.path.join(homes.user_old, "portal.db-wal")) > 0
        folder, msg, ok = DF.migrate(homes.user_old, homes.user_new)
    finally: keep.close()
    assert ok
    c = sqlite3.connect(os.path.join(homes.user_new, "portal.db"))
    assert c.execute("SELECT COUNT(*) FROM notifications WHERE text = 'only in the WAL'").fetchone()[0] == 1; c.close()


def test_links_are_never_followed(homes):
    src = make_portal(homes.user_old)
    outside = os.path.join(homes.tmp, "outside"); os.makedirs(outside); open(os.path.join(outside, "secret.txt"), "w").write("not the portal's")
    made = []
    try: os.symlink(os.path.join(outside, "secret.txt"), os.path.join(src, "media", "link.txt")); made.append("media/link.txt".replace("/", os.sep))
    except (OSError, NotImplementedError): pass
    if os.name == "nt":
        import _winapi
        try: _winapi.CreateJunction(outside, os.path.join(src, "media", "junction")); made.append(os.path.join("media", "junction"))
        except OSError: pass
    else:
        os.symlink(outside, os.path.join(src, "media", "dirlink")); made.append(os.path.join("media", "dirlink"))
    if not made: pytest.skip("this account can't make links")
    folder, msg, ok = DF.migrate(src, homes.user_new)
    info = json.load(open(os.path.join(homes.user_new, DF.MARKER), encoding="utf-8"))
    assert ok and sorted(info["links_skipped"]) == sorted(made) and "linked items weren't followed" in msg
    for rel in made: assert not os.path.lexists(os.path.join(homes.user_new, rel))
    assert not [p for p in tree(homes.user_new) if p.endswith("secret.txt")]


def test_an_all_users_folder_is_locked_before_any_data_goes_in(homes):
    make_portal(homes.machine_old, machine=True)
    assert refresh() == (homes.machine_old, (homes.machine_old, homes.machine_new))
    msg, ok = config.move_data_folder()
    assert ok and config.DATA_DIR == homes.machine_new and os.path.isfile(os.path.join(homes.machine_new, "machine.flag"))
    if os.name == "nt":
        assert len(homes.locks) == 1
        locked, contents = homes.locks[0]
        assert os.path.basename(locked).startswith(DF.STAGING) and contents == []        # locked while still empty
    assert refresh() == (homes.machine_new, None)


def test_if_the_lock_fails_nothing_is_moved(homes, monkeypatch):
    if os.name != "nt": pytest.skip("Windows only")
    make_portal(homes.machine_old, machine=True); refresh()
    def refuse(folder): raise OSError("icacls was refused")
    monkeypatch.setattr(DF, "_lock_machine", refuse)
    msg, ok = config.move_data_folder()
    assert not ok and "icacls was refused" in msg and not os.path.exists(homes.machine_new) and no_staging(homes.prog)
    assert config.DATA_DIR == homes.machine_old


def test_status_spots_an_older_program_still_using_the_old_folder(homes):
    make_portal(homes.user_old); refresh(); app = start()
    st = DF.status(homes.user_new)
    assert st["old_present"] and not st["old_changed"] and st["from"] == os.path.abspath(homes.user_old)
    c = R.Client(app); c.login("boss", R.PW_ADMIN)
    h = text(c.get("/admin/health"))
    assert f"Moved here from {os.path.abspath(homes.user_old)}" in h and "The older folder is kept as a spare copy." in h
    con = db.connect(os.path.join(homes.user_old, "portal.db")); db.notify(con, "an older version wrote this", "", audience="admin"); con.commit(); con.close()
    t = time.time() + 10; os.utime(os.path.join(homes.user_old, "portal.db"), (t, t))
    assert DF.status(homes.user_new)["old_changed"]
    h = text(c.get("/admin/health"))
    assert "has changed since its data was moved here" in h
    au = R.Client(app); au.login("auditor", "Audit-Pass-2026x")
    assert "has changed since its data was moved here" in text(au.get("/admin/health"))         # auditors read Health too


def test_the_data_folder_command_shows_and_moves(homes, monkeypatch, capsys):
    import manage
    from studyportal import launcher
    make_portal(homes.user_old); refresh()
    monkeypatch.setattr(launcher, "answering", lambda *a, **k: False)
    with pytest.raises(SystemExit) as e: manage.main(["manage.py", "data-folder", "--migrate"])
    out = capsys.readouterr().out
    assert e.value.code == 0 and "Waiting to be moved" in out and "The data folder is now" in out and config.DATA_DIR == homes.user_new
    assert any("The data folder is now" in n for n in admin_notices(os.path.join(homes.user_new, "portal.db")))
    manage.main(["manage.py", "data-folder"])
    out = capsys.readouterr().out
    assert f"Data folder: {homes.user_new}" in out and "Moved from" in out and "unchanged (a spare copy)" in out


def test_the_data_folder_command_refuses_while_the_portal_runs(homes, monkeypatch, capsys):
    import manage
    from studyportal import launcher
    make_portal(homes.user_old); refresh()
    monkeypatch.setattr(launcher, "answering", lambda *a, **k: True)
    with pytest.raises(SystemExit) as e: manage.main(["manage.py", "data-folder", "--migrate"])
    assert e.value.code == 1 and "The portal is running" in capsys.readouterr().out and not os.path.exists(homes.user_new)


def test_an_upgrade_from_the_console_moves_the_data_and_reports_the_new_folder(homes, monkeypatch, capsys):
    import manage
    make_portal(homes.user_old); refresh()
    monkeypatch.setattr(manage, "windows_admin", lambda: True); monkeypatch.setenv("STUDENTDESK_NO_THREADS", "1")
    monkeypatch.setattr(sys, "stdin", io.StringIO(R.PW_ADMIN + "\n"))
    manage.main(["manage.py", "upgrade", "--user", "boss", "--password-stdin"])
    out = capsys.readouterr().out
    assert "Upgrade finished" in out and os.path.isfile(os.path.join(homes.user_new, "portal.db")) and config.DATA_DIR == homes.user_new


# ============================================================================================== rollback to a version before 38.0
def test_rollback_uses_the_untouched_old_folder_and_sets_studentdesk_aside(homes):
    make_portal(homes.user_old); before = tree(homes.user_old); refresh(); app = start(); del app; gc.collect()
    old, msg, copied = DF.back_for_rollback(homes.user_new)
    assert old == homes.user_old and not copied and "renamed" in msg
    assert not os.path.exists(homes.user_new) and not os.path.exists(os.path.join(homes.user_old, DF.NOTE)) and tree(homes.user_old) == before
    aside = [n for n in os.listdir(homes.local) if n.startswith("StudentDesk (set aside at rollback")]
    assert len(aside) == 1 and os.path.isfile(os.path.join(homes.local, aside[0], "portal.db"))
    # the next upgrade moves the older folder again, with whatever the older version did meanwhile
    assert refresh() == (homes.user_old, (homes.user_old, homes.user_new))


def test_rollback_copies_the_data_back_when_the_old_folder_was_deleted(homes):
    make_portal(homes.user_old); refresh(); app = start(); del app; gc.collect()
    rows = counts(os.path.join(homes.user_new, "portal.db"))
    shutil.rmtree(homes.user_old)
    old, msg, copied = DF.back_for_rollback(homes.user_new)
    assert old == homes.user_old and copied and counts(os.path.join(homes.user_old, "portal.db")) == rows
    assert not os.path.exists(os.path.join(homes.user_old, DF.MARKER)) and os.path.isfile(os.path.join(homes.user_old, "media", "q1.png"))


def test_rollback_from_an_all_users_folder_goes_to_the_one_older_versions_read(homes):
    """Data copied from this user's folder to ProgramData: a version before 38.0 reads ProgramData\\StudyDesk, so the data goes there."""
    make_portal(homes.user_old); refresh(); app = start(); del app; gc.collect()
    shutil.copytree(homes.user_new, homes.machine_new); open(os.path.join(homes.machine_new, "machine.flag"), "w").write("x")
    old, msg, copied = DF.back_for_rollback(homes.machine_new)
    assert old == homes.machine_old and copied and os.path.isfile(os.path.join(homes.machine_old, "machine.flag"))
    assert os.path.isfile(os.path.join(homes.user_new, "portal.db"))                     # this user's folder is not involved


def test_rollback_needs_nothing_between_38_versions_or_for_a_chosen_folder(homes, monkeypatch):
    assert DF.older_than_38("37.1") and DF.older_than_38("9.4") and not DF.older_than_38("38.0") and not DF.older_than_38("38.1")
    os.makedirs(homes.user_new)
    monkeypatch.setenv("STUDENTDESK_DATA", homes.user_new)
    assert DF.back_for_rollback(homes.user_new) == (homes.user_new, None, False) and os.path.isdir(homes.user_new)


def test_manage_rollback_to_37_puts_the_older_folder_back_in_use(homes, monkeypatch, capsys):
    import manage
    from studyportal import versions
    make_portal(homes.user_old)
    pre = backup.make_backup(homes.user_old, "before-upgrade-from-37.1")
    refresh(); app = start(); del app; gc.collect()
    snap = os.path.join(versions.store(homes.user_new), "37.1-20261216-100000"); os.makedirs(snap)
    json.dump({"version": "37.1", "saved": "2026-12-16T10:00:00", "data_backup": os.path.basename(pre)}, open(os.path.join(snap, "version.json"), "w"))
    put_back = []
    monkeypatch.setattr(versions, "restore_program", lambda data, name, app_dir: put_back.append(name))   # never touches this program folder
    monkeypatch.setattr(manage, "windows_admin", lambda: True)
    monkeypatch.setattr(sys, "stdin", io.StringIO(R.PW_ADMIN + "\n"))
    manage.main(["manage.py", "rollback", "37.1-20261216-100000", "--user", "boss", "--password-stdin"])
    out = capsys.readouterr().out
    assert put_back == ["37.1-20261216-100000"] and "Rolled back to program version 37.1" in out and homes.user_old in out
    assert not os.path.exists(homes.user_new) and not os.path.exists(os.path.join(homes.user_old, "uploads", "pending-restore.zip"))
    assert any("rolled back to version 37.1" in n for n in admin_notices(os.path.join(homes.user_old, "portal.db")))
    assert "Program rolled back to 37.1" in audit_actions(homes.user_old)


def test_manage_rollback_rebuilds_a_deleted_old_folder_and_restores_the_pre_upgrade_backup(homes, monkeypatch, capsys):
    import manage
    from studyportal import versions
    make_portal(homes.user_old)
    pre = backup.make_backup(homes.user_old, "before-upgrade-from-37.1")
    refresh(); app = start(); del app; gc.collect()
    shutil.rmtree(homes.user_old)                                                          # someone tidied the old folder away
    snap = os.path.join(versions.store(homes.user_new), "37.1-20261216-100000"); os.makedirs(snap)
    json.dump({"version": "37.1", "saved": "2026-12-16T10:00:00", "data_backup": os.path.basename(pre)}, open(os.path.join(snap, "version.json"), "w"))
    monkeypatch.setattr(versions, "restore_program", lambda data, name, app_dir: None)
    monkeypatch.setattr(manage, "windows_admin", lambda: True)
    monkeypatch.setattr(sys, "stdin", io.StringIO(R.PW_ADMIN + "\n"))
    manage.main(["manage.py", "rollback", "37.1-20261216-100000", "--user", "boss", "--password-stdin"])
    out = capsys.readouterr().out
    assert "will be restored when the portal starts" in out and os.path.basename(pre) in out
    assert os.path.isfile(os.path.join(homes.user_old, "portal.db")) and os.path.isfile(os.path.join(homes.user_old, "uploads", "pending-restore.zip"))
    assert not os.path.exists(os.path.join(homes.user_old, DF.MARKER)) and not os.path.exists(homes.user_new)


# ============================================================================================== backup and off-site file names
def zip_bytes():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z: z.writestr("portal.db", b"SQLite format 3\x00" + b"\x00" * 100)
    return b.getvalue()


def test_new_backups_are_named_studentdesk_and_older_ones_still_count(portal, clients):
    P = portal.app.config["PATHS"]
    new = backup.make_backup(P["data"], "manual")
    assert os.path.basename(new).startswith("StudentDesk-backup-")
    old = os.path.join(P["backups"], "StudyDesk-backup-20200101-000000-daily.zip"); open(old, "wb").write(zip_bytes())
    items = backup.list_backups(P["data"])
    names = [i["name"] for i in items]
    assert names.index(os.path.basename(new)) < names.index(os.path.basename(old))           # by date, whatever the name
    assert {i["name"]: i["reason"] for i in items}[os.path.basename(old)] == "daily"
    a = clients["admin"]
    assert a.get("/parent/backups/StudyDesk-backup-20200101-000000-daily.zip").status_code == 200
    assert a.get("/parent/backups/Other-backup-20200101-000000-daily.zip").status_code == 404
    r = a.post("/parent/backups", {"csrf": a.csrf("/parent/backups"), "part": "delete", "confirm": "1", "pick": "StudyDesk-backup-20200101-000000-daily.zip"})
    assert r.status_code == 200 and not os.path.exists(old)


def test_pruning_keeps_the_newest_by_date_across_both_names_and_never_touches_other_files(tmp_path):
    d = str(tmp_path / "data"); os.makedirs(os.path.join(d, "backups"))
    names = ["StudyDesk-backup-20261210-000000-daily.zip", "StudyDesk-backup-20261201-000000-daily.zip", "StudentDesk-backup-20261205-000000-daily.zip",
             "StudentDesk-backup-20261211-000000-daily.zip", "StudyDesk-backup-20250101-000000-manual.zip", "family-photos.zip"]
    for n in names: open(os.path.join(d, "backups", n), "wb").write(b"x")
    backup.prune(d, keep=2)
    left = sorted(os.listdir(os.path.join(d, "backups")))
    assert left == sorted(["StudentDesk-backup-20261211-000000-daily.zip", "StudyDesk-backup-20261210-000000-daily.zip",
                           "StudyDesk-backup-20250101-000000-manual.zip", "family-photos.zip"])


def test_off_site_copies_are_named_studentdesk_and_pruned_by_date(tmp_path):
    folder = str(tmp_path / "nas"); os.makedirs(folder)
    for n in ("StudyDesk-offsite-20261210-000000.zip", "StudyDesk-offsite-20261201-000000.sdbk", "StudentDesk-offsite-20261205-000000.zip", "holiday.zip",
              "StudyDesk-offsite-notes.txt"):
        open(os.path.join(folder, n), "wb").write(b"x")
    src = str(tmp_path / "b.zip"); open(src, "wb").write(b"new")
    offsite.to_folder(src, folder, 2, "StudentDesk-offsite-20261216-000000.zip")
    assert sorted(os.listdir(folder)) == sorted(["StudentDesk-offsite-20261216-000000.zip", "StudyDesk-offsite-20261210-000000.zip", "holiday.zip",
                                                 "StudyDesk-offsite-notes.txt"])
    assert offsite._prune(["StudyDesk-offsite-20261210-000000.zip", "StudentDesk-offsite-20261205-000000.zip", "x.zip"], 1) == ["StudentDesk-offsite-20261205-000000.zip"]
    listed = offsite._copies([(n, n, 1) for n in ("StudyDesk-offsite-20261210-000000.zip", "StudentDesk-offsite-20261216-000000.sdbk", "other.zip")])
    assert [c["name"] for c in listed] == ["StudentDesk-offsite-20261216-000000.sdbk", "StudyDesk-offsite-20261210-000000.zip"]


def test_google_drive_lists_and_prunes_both_names_by_date(tmp_path, monkeypatch):
    calls = []
    files = [{"id": "1", "name": "StudyDesk-offsite-20261210-000000.zip"}, {"id": "2", "name": "StudentDesk-offsite-20261205-000000.zip"},
             {"id": "3", "name": "StudentDesk-offsite-20261216-000000.zip"}, {"id": "4", "name": "StudyDesk-offsite-holiday.zip"}]
    def fake_call(method, url, token, data=None, headers=None):
        calls.append((method, url))
        if method == "POST": return {"id": "3"}
        if method == "GET": return {"files": files}
        return {}
    monkeypatch.setattr(offsite, "access_token", lambda s: "t"); monkeypatch.setattr(offsite, "drive_folder", lambda *a: "F"); monkeypatch.setattr(offsite, "_call", fake_call)
    src = str(tmp_path / "b.zip"); open(src, "wb").write(b"x")
    offsite.to_drive({}, src, 2, "StudentDesk-offsite-20261216-000000.zip")
    import urllib.parse
    q = urllib.parse.unquote(next(u for m, u in calls if m == "GET"))
    assert "name contains 'StudentDesk-offsite-'" in q and "name contains 'StudyDesk-offsite-'" in q
    assert [u.rsplit("/", 1)[-1] for m, u in calls if m == "DELETE"] == ["2"]                # the oldest by date; never a file that isn't a copy


def test_new_set_ups_get_studentdesk_folders_and_saved_ones_are_kept(tmp_path, portal, clients):
    assert db.DEFAULTS["gdrive_folder"] == "StudentDesk backups"
    h = text(clients["admin"].get("/admin/offsite"))
    assert "value=\"/StudentDesk\"" in h and "//nas/share/StudentDesk" in h and "value=\"StudentDesk backups\"" in h
    p = str(tmp_path / "old.db"); db.init(p)
    c = sqlite3.connect(p); c.execute("UPDATE settings SET value = 'StudyDesk backups' WHERE key = 'gdrive_folder'"); c.commit(); c.close()
    db.init(p)
    c = sqlite3.connect(p); assert c.execute("SELECT value FROM settings WHERE key = 'gdrive_folder'").fetchone()[0] == "StudyDesk backups"; c.close()
    assert offsite.OLD_DIR == "/StudyDesk" and offsite.OLD_FOLDER == "StudyDesk backups"   # a destination saved without a folder keeps using it


# ============================================================================================== the name
OLD_PROSE = re.compile(r"[Ss]tudy [Dd]esk")
ALLOWED = (re.compile(r"'Study Desk portal'"), re.compile(r'\\"Study Desk portal\\"'), re.compile(r'"Study Desk portal"'))


def _offending(line):
    for a in ALLOWED: line = a.sub("", line)
    return OLD_PROSE.search(line)


def test_no_page_message_or_help_says_study_desk():
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bad = []
    for folder, exts in (("templates", (".html",)), ("static", (".js", ".css")), ("studyportal", (".py",))):
        for fn in sorted(os.listdir(os.path.join(base, folder))):
            if not fn.endswith(exts): continue
            if fn in ("datafolder.py",): continue                                         # the older folder names it looks for
            for i, line in enumerate(open(os.path.join(base, folder, fn), encoding="utf-8"), 1):
                if fn == "db.py" and "UPDATE settings SET value" in line: continue        # migrations that renamed the portal before
                if _offending(line): bad.append(f"{folder}/{fn}:{i}: {line.strip()[:120]}")
    assert not bad, "\n".join(bad)
    from studyportal import help_content
    for a in help_content.A:
        assert not _offending(a["title"] + " " + a["summary"] + " " + a["body"]), a["id"]


def test_the_identifiers_carry_the_new_name():
    from studyportal import app as A, origin, otp, netsetup, pow as P, launcher
    assert A.DEFAULT_ADMIN == ("admin", "StudentDesk-Admin-2026!")
    assert origin.LISTENER_KEY == "studentdesk.listener" and otp.new_topic().startswith("studentdesk-")
    js = open(os.path.join(A.BASE, "static", "app.js"), encoding="utf-8").read()
    assert "window.StudentDeskConfirm = function" in js and "StudyDeskConfirm" not in js
    src = open(launcher.__file__, encoding="utf-8").read()
    assert 'f" Student Desk {config.VERSION} is running"' in src and "Study portal" not in src


def test_a_new_self_signed_certificate_is_for_studentdesk_local(tmp_path):
    from studyportal import netsetup
    from cryptography import x509
    cf, kf = netsetup.make_self_signed(str(tmp_path), None)
    cert = x509.load_pem_x509_certificate(open(cf, "rb").read())
    assert "studentdesk.local" in cert.subject.rfc4514_string()


def test_a_new_default_admin_gets_the_new_password(homes):
    from studyportal import passwords
    folder = os.path.join(homes.tmp, "p"); os.makedirs(folder)
    start(os.path.join(folder, "portal.db"))
    c = db.connect(os.path.join(folder, "portal.db")); R.mkuser(c, folder, "kid", "Kid", "student", "Kid-Pass-2026x", None, "Year 7"); c.close()
    gc.collect(); start(os.path.join(folder, "portal.db"))                                 # accounts but no admin: the default admin is added
    c = db.connect(os.path.join(folder, "portal.db")); u = c.execute("SELECT * FROM users WHERE default_account = 1").fetchone(); c.close()
    assert u and passwords.check_password_hash(u["pw_hash"], "StudentDesk-Admin-2026!", folder)
    assert "StudentDesk-Admin-2026!" in open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "FIRST_SIGN_IN.md"), encoding="utf-8").read()


def test_settings_from_the_environment_accept_both_names(monkeypatch):
    for n in ("STUDENTDESK_NO_THREADS", "STUDYDESK_NO_THREADS"): monkeypatch.delenv(n, raising=False)
    monkeypatch.setenv("STUDYDESK_NO_THREADS", "1"); assert config.env("NO_THREADS") == "1"
    monkeypatch.setenv("STUDENTDESK_NO_THREADS", "0"); assert config.env("NO_THREADS") == "0"
    monkeypatch.delenv("STUDYDESK_NO_THREADS"); assert config.env("NO_THREADS") == "0"


def test_b18_help_paths_show_single_backslashes():
    """V38-B18: the Backups article showed %LOCALAPPDATA%\\\\StudyDesk with doubled backslashes."""
    from studyportal import help_content
    for a in help_content.A: assert "\\\\" not in a["body"], a["id"]
    body = next(a["body"] for a in help_content.A if a["id"] == "admin-backups")
    assert "%LOCALAPPDATA%\\StudentDesk" in body and "C:\\ProgramData\\StudentDesk" in body


def test_the_data_folder_article_is_there_for_admins_and_auditors():
    from studyportal import help_content
    a = next(a for a in help_content.A if a["id"] == "data-folder")
    assert {"admin", "auditor"} <= set(a["roles"].split()) and help_content.section_of("data-folder") == "For admins"
    for words in ("copies that folder into StudentDesk", "left exactly as it was", "data-folder", "Rolling back to a version before 38", "STUDENTDESK_DATA"):
        assert words in a["body"]


def test_the_windows_scripts_use_the_new_names_and_still_find_the_old_ones():
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    read = lambda n: open(os.path.join(base, n), encoding="utf-8").read()
    inst = read("install_autostart.ps1")
    assert 'Join-Path $env:ProgramData "StudentDesk"' in inst and '$TaskName = "Student Desk portal"' in inst and "Unregister-ScheduledTask -TaskName $OldTask" in inst
    assert inst.index("data-folder --migrate") < inst.index("Copy-Item") and '"Student Desk home study portal"' in inst
    for n in ("upgrade_portal.ps1", "rollback_portal.ps1"):
        s = read(n); assert '@("Student Desk portal", "Study Desk portal")' in s and "$Task.TaskName" in s and 'TaskName "Study Desk portal" -ErrorAction' not in s
    assert "studentdesk-upgrade-" in read("upgrade_portal.ps1")
    rb = read("rollback_portal.ps1"); assert "Export-ScheduledTask" in rb and "-lt 38" in rb
    for n in ("uninstall_autostart.ps1", "uninstall_portal.ps1"): assert '@("Student Desk portal", "Study Desk portal")' in read(n)
    un = read("uninstall_portal.ps1"); assert '@("StudentDesk", "StudyDesk")' in un and "STUDENTDESK_DATA" in un and "STUDYDESK_DATA" in un
