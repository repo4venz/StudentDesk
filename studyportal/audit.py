"""Tamper-evident audit log: one JSON line per event in daily files (logs/audit-YYYY-MM-DD.jsonl).
Each line carries the hash of the line before it, so any edited or deleted line breaks the chain and is detected by verify()."""
import csv, datetime, hashlib, io, json, os, threading, time, zipfile

FIELDS_V1 = ["ts", "seq", "ip", "user", "role", "category", "action", "detail", "method", "path", "status", "agent"]
# version 2 entries also record the device (MAC address and name), this laptop's name, the time zone and UTC time, and more
FIELDS = FIELDS_V1 + ["v", "utc", "zone", "mac", "device", "client", "server", "port", "session", "forwarded", "referrer"]

class AuditLog:
    def __init__(self, folder):
        self.folder = folder; os.makedirs(folder, exist_ok=True); self.lock = threading.Lock()
        self.head_file = os.path.join(folder, ".chain"); self.lock_file = os.path.join(folder, ".lock")
        self._checked, self._checked_lock = {}, threading.Lock()          # V38-B51: what verify() has already checked, file by file (memory only)

    def _file_lock(self):
        """A lock shared by every process (the portal, manage.py, tests), so the chain never forks."""
        for _ in range(400):
            try:
                fd = os.open(self.lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY); os.close(fd); return True
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.lock_file) > 10: os.remove(self.lock_file)   # left behind by a crash
                except OSError: pass
                time.sleep(0.01)
        return False

    @staticmethod
    def digest(prev, entry):
        keys = FIELDS if entry.get("v") == 2 else FIELDS_V1          # older lines keep verifying
        body = json.dumps({k: entry.get(k) for k in keys}, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256((prev + body).encode("utf-8")).hexdigest()

    def write(self, **kw):
        with self.lock:
            got = self._file_lock()
            try:
                return self._write(kw)
            finally:
                if got:
                    try: os.remove(self.lock_file)
                    except OSError: pass

    def _write(self, kw):
        if True:
            try: self.seq, self.prev = json.load(open(self.head_file))
            except Exception: self.seq, self.prev = 0, "0" * 64
            self.seq += 1
            e = {k: kw.get(k, "") for k in FIELDS}
            from . import timekeeper
            e["ts"] = timekeeper.now().isoformat(timespec="seconds"); e["seq"] = self.seq; e["v"] = 2
            u = timekeeper.utcnow(); e["utc"] = u.strftime("%Y-%m-%dT%H:%M:%SZ")
            z = timekeeper.STATE.get("tz") or "local"; loc = timekeeper.clock_in(z) if timekeeper.STATE.get("tz") else u.astimezone()
            e["zone"] = f"{z} (UTC{loc.strftime('%z')[:3]}:{loc.strftime('%z')[3:]})"
            for k in ("mac", "device", "client", "server", "port", "session", "forwarded", "referrer"): e[k] = str(e.get(k) or "")[:200]
            from .v36 import scrub
            e["detail"] = scrub(str(e["detail"]))[:500]; e["agent"] = str(e["agent"])[:160]
            for k in ("action", "path", "referrer"): e[k] = scrub(str(e.get(k) or ""))                 # no single-use link ever reaches the log, whoever wrote the entry
            e["prev"] = self.prev; e["hash"] = self.digest(self.prev, e); self.prev = e["hash"]
            with open(os.path.join(self.folder, f"audit-{e['ts'][:10]}.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
            with open(self.head_file, "w") as f: json.dump([self.seq, self.prev], f)
        return e

    def files(self, d1=None, d2=None):
        out = []
        for fn in sorted(os.listdir(self.folder)):
            if fn.startswith("audit-") and fn.endswith(".jsonl"):
                day = fn[6:16]
                if (not d1 or day >= d1) and (not d2 or day <= d2): out.append(os.path.join(self.folder, fn))
        return out

    @staticmethod
    def _lines_with(data, needle):
        """The lines of one day's file that contain needle, newest first."""
        end = len(data)
        while end > 0:
            k = data.rfind(needle, 0, end)
            if k < 0: return
            s = data.rfind(b"\n", 0, k) + 1; e = data.find(b"\n", k)
            yield data[s:len(data) if e < 0 else e]
            end = s

    def read(self, d1=None, d2=None, user="", category="", ip="", text="", limit=500):
        """Entries newest first. V38-B51 (SD-046): with a type or an account to match, only the lines holding it (as the log writes it, a JSON string)
        are parsed, so finding the latest 15 security events doesn't parse every line of every day kept."""
        rows = []
        needle = next((json.dumps(v, ensure_ascii=False).encode("utf-8") for v in (category, user) if v and str(v).isascii()), None)
        for fp in reversed(self.files(d1, d2)):
            if needle:
                with open(fp, "rb") as f: lines = self._lines_with(f.read(), needle)
            else:
                with open(fp, encoding="utf-8") as f: lines = reversed(f.readlines())
            for line in lines:
                try: e = json.loads(line)
                except ValueError: continue
                if user and e.get("user") != user: continue
                if category and e.get("category") != category: continue
                if ip and not str(e.get("ip", "")).startswith(ip): continue
                if text and text.lower() not in json.dumps(e, ensure_ascii=False).lower(): continue
                rows.append(e)
                if len(rows) >= limit: return rows
        return rows

    def verify(self, fresh=False):
        """Re-computes the whole chain, and checks that the line the log last wrote (its number and hash are kept in logs/.chain) is still
        there, so removing the newest lines is found too (V38-B27, SD-033). Returns (ok, lines_checked, problem).
        The saved head is read first: a line written while this runs is newer than it, so it can't look like a removal. Pruning removes
        only the oldest days, so the head is still found.
        V38-B51 (SD-046): the Security page runs this on every view, and it parsed and re-hashed every line of every day kept. Now each day's
        file is fingerprinted (SHA-256 of its bytes) and lines already checked in a file that hasn't changed by a single byte aren't checked
        again: a file that only grew is checked from where the last check ended; any other change, even one that keeps the size and the
        modified time, checks that file again from its first line. What was checked is kept only in this program's memory. The answer is
        the same as checking everything. fresh=True checks every line again (the 'Check the audit log' button, downloads)."""
        try:
            head_seq, head_hash = json.load(open(self.head_file))
            head_seq = int(head_seq); head_hash = str(head_hash)
        except Exception:
            head_seq = head_hash = None                       # no head saved (an older or brand-new log): nothing to compare
        prev, n, at_head, last_seq = None, 0, None, None
        names = set()
        for fp in self.files():
            names.add(os.path.basename(fp))
            with open(fp, "rb") as f: data = f.read()
            r = self._check_file(os.path.basename(fp), data, prev, n, head_seq, fresh)
            n = r["n"]
            if r["problem"]: return False, n, r["problem"]
            if r["lines"]: prev, last_seq = r["last_hash"], r["last_seq"]
            if r["at_head"] is not None: at_head = r["at_head"]
        with self._checked_lock:
            for k in [k for k in self._checked if k not in names]: del self._checked[k]          # pruned days
        if n and head_hash:
            if at_head is None:
                if isinstance(last_seq, int) and last_seq < head_seq:
                    k = head_seq - last_seq
                    return False, n, (f"the newest {k} lines were removed" if k > 1 else "the newest line was removed") + f" (the log last wrote line {head_seq}; the newest left is line {last_seq})"
                return False, n, f"line {head_seq}, the last one the log wrote, is missing: lines were removed or replaced"
            if at_head != head_hash: return False, n, f"line {head_seq}, the last one the log wrote, was replaced"
        return True, n, ""

    def _check_file(self, name, data, prev, n, head_seq, fresh):
        """verify() for one day's file: its lines from the first one not yet checked (V38-B51). prev is the last hash before this file, n the lines
        counted so far. Returns the new count, the problem found (if any), and what the next file and the head check need."""
        st = {"lines": 0, "first_prev": None, "last_hash": None, "last_seq": None, "lo": None, "hi": None, "odd": False}
        at_head = None; start = 0; view = memoryview(data); h = None
        c = None if fresh else self._checked.get(name)
        if c and len(data) >= c["size"]:
            h = hashlib.sha256(view[:c["size"]])
            cs = c["state"]
            same = h.hexdigest() == c["sha"]
            if same and cs["lines"] and head_seq is not None and head_seq != cs["last_seq"] and (cs["odd"] or cs["lo"] <= head_seq <= cs["hi"]):
                same = False                                   # the line the log last wrote is inside what was checked: look for it again
            if same:
                if cs["lines"] and prev is not None and cs["first_prev"] != prev:
                    return {"n": n + 1, "problem": f"{name} line 1: a line before it was removed or changed"}
                st = dict(cs); start = c["size"]; n += cs["lines"]
                if cs["lines"]: prev = cs["last_hash"]
                if cs["lines"] and head_seq is not None and cs["last_seq"] == head_seq: at_head = cs["last_hash"]
            else: h = None
        i = st["lines"]; pos = start; end = len(data)
        while pos < end:
            nl = data.find(b"\n", pos); stop = end if nl < 0 else nl
            i += 1; n += 1
            try: e = json.loads(data[pos:stop])
            except (ValueError, RecursionError): e = None
            if not isinstance(e, dict): return {"n": n, "problem": f"{name} line {i} is not valid"}          # (a line that isn't an object used to end in a 500)
            if prev is not None and e.get("prev") != prev: return {"n": n, "problem": f"{name} line {i}: a line before it was removed or changed"}
            if self.digest(e.get("prev", ""), e) != e.get("hash"): return {"n": n, "problem": f"{name} line {i} was edited"}
            if st["lines"] == 0: st["first_prev"] = e.get("prev")
            prev = e["hash"]; seq = e.get("seq"); st["lines"] += 1; st["last_hash"], st["last_seq"] = prev, seq
            if isinstance(seq, int) and not isinstance(seq, bool):
                st["lo"] = seq if st["lo"] is None else min(st["lo"], seq); st["hi"] = seq if st["hi"] is None else max(st["hi"], seq)
            else: st["odd"] = True
            if head_seq is not None and seq == head_seq: at_head = prev
            pos = stop + 1
        if start < end and data.endswith(b"\n"):                  # remembered up to a whole line only (a line being written is checked again next time)
            if h is None: h = hashlib.sha256(view[:start])
            h.update(view[start:])
            with self._checked_lock: self._checked[name] = {"size": end, "sha": h.hexdigest(), "state": st}
        return {"n": n, "problem": "", "lines": st["lines"], "last_hash": st["last_hash"], "last_seq": st["last_seq"], "at_head": at_head}

    def csv_bytes(self, rows):
        b = io.StringIO(); w = csv.writer(b); w.writerow(FIELDS + ["hash"])
        from .problems import defuse_csv                      # a typed search that looks like a formula can't run in Excel
        for e in rows: w.writerow([defuse_csv(e.get(k, "")) for k in FIELDS] + [e.get("hash", "")])
        return b.getvalue().encode("utf-8-sig")

    def zip_bytes(self, d1=None, d2=None):
        ok, n, problem = self.verify(fresh=True)          # V38-B51: a downloaded copy's INTEGRITY.txt always checks every line
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
            for fp in self.files(d1, d2): z.write(fp, os.path.basename(fp))
            z.writestr("INTEGRITY.txt", f"Checked {n} log lines on {datetime.datetime.now():%Y-%m-%d %H:%M}: " + ("chain intact, no edits or deletions found." if ok else "PROBLEM: " + problem))
        return b.getvalue()

    def prune(self, keep_days, today=None):
        """Deletes whole days older than keep_days (never today's). The chain still verifies: it starts again at the oldest day kept."""
        from . import timekeeper
        today = today or timekeeper.now().date()
        cut = (today - datetime.timedelta(days=int(keep_days))).isoformat(); n = 0
        for fp in self.files(None, cut):
            if os.path.basename(fp)[6:16] < cut and os.path.basename(fp)[6:16] < today.isoformat():
                try: os.remove(fp); n += 1
                except OSError: pass
        return n
