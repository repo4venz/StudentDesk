"""A small runner for this suite when real pytest can't be installed (for example, a machine with no internet).
It supports only what these tests use: conftest fixtures (function and session scope, generator teardown), tmp_path, monkeypatch, request,
pytestconfig, stacked @pytest.mark.parametrize (with ids and pytest.param), markers with -m expressions, -k, -x, pytest.skip/fail/raises/approx.
With real pytest installed, run `python -m pytest` instead: the test files are ordinary pytest files.
Usage: python tests/minipytest.py [-v] [-m "not browser"] [-k text] [-x] [--browser chromium] [paths]"""
import sys, os, re, time, types, inspect, itertools, importlib.util, tempfile, traceback, contextlib, shutil

try:
    import pytest as _real            # real pytest present: use it
    if not getattr(_real, "_mini", False) and __name__ == "__main__":
        sys.exit(_real.main(sys.argv[1:]))
except ImportError: pass


class Skipped(Exception): pass
class Failed(AssertionError): pass


class _Mark:
    def __init__(self, name, args=(), kwargs=None): self.name, self.args, self.kwargs = name, args, kwargs or {}
    def __call__(self, *a, **k):
        # pytest.mark.browser(f) applies a bare marker; pytest.mark.parametrize(...)(f) applies a marker that already has its arguments
        if len(a) == 1 and not k and inspect.isfunction(a[0]) and (self.args or self.kwargs or self.name not in ("parametrize", "skipif")):
            f = a[0]; f.__dict__.setdefault("_marks", []).append(self); return f
        return _Mark(self.name, a, k)


class _MarkGen:
    def __getattr__(self, name): return _Mark(name)


class _Param:
    def __init__(self, values, id=None, marks=()): self.values, self.id, self.marks = values, id, marks


def fixture(func=None, *, scope="function", autouse=False, params=None, name=None):
    def deco(f): f._fixture = {"scope": scope, "autouse": autouse, "name": name or f.__name__}; return f
    return deco(func) if callable(func) else deco


def skip(msg=""): raise Skipped(msg)
def fail(msg=""): raise Failed(msg)


@contextlib.contextmanager
def raises(exc, match=None):
    class Info: value = None
    info = Info()
    try: yield info
    except exc as e:
        info.value = e
        if match and not re.search(match, str(e)): raise Failed(f"Raised {e!r}, which doesn't match {match!r}")
    else: raise Failed(f"Did not raise {exc}")


class approx:
    def __init__(self, v, rel=1e-6, abs=1e-12): self.v, self.rel, self.abs = v, rel, abs
    def __eq__(self, o): return abs(o - self.v) <= max(self.abs, self.rel * abs(self.v))


def param(*values, id=None, marks=()): return _Param(values, id, marks)


mod = types.ModuleType("pytest"); mod._mini = True
mod.fixture, mod.mark, mod.skip, mod.fail, mod.raises, mod.approx, mod.param = fixture, _MarkGen(), skip, fail, raises, approx, param
mod.skip.Exception = Skipped
sys.modules.setdefault("pytest", mod)


class MonkeyPatch:
    _NO = object()
    def __init__(self): self._undo = []
    def setattr(self, target, name, value=_NO, raising=True):
        if value is self._NO:                                       # monkeypatch.setattr("pkg.mod.attr", value)
            value = name; modname, _, attr = target.rpartition("."); target = importlib.import_module(modname); name = attr
        old = getattr(target, name, self._NO)
        if old is self._NO and raising: raise AttributeError(name)
        self._undo.append(lambda t=target, n=name, o=old: (delattr(t, n) if o is self._NO else setattr(t, n, o))); setattr(target, name, value)
    def delattr(self, target, name, raising=True):
        old = getattr(target, name, self._NO)
        if old is self._NO:
            if raising: raise AttributeError(name)
            return
        self._undo.append(lambda: setattr(target, name, old)); delattr(target, name)
    def setitem(self, d, k, v):
        old = d.get(k, self._NO); self._undo.append(lambda: (d.pop(k, None) if old is self._NO else d.__setitem__(k, old))); d[k] = v
    def delitem(self, d, k, raising=True):
        if k not in d:
            if raising: raise KeyError(k)
            return
        old = d[k]; self._undo.append(lambda: d.__setitem__(k, old)); del d[k]
    def setenv(self, k, v):
        old = os.environ.get(k); self._undo.append(lambda: (os.environ.pop(k, None) if old is None else os.environ.__setitem__(k, old))); os.environ[k] = str(v)
    def delenv(self, k, raising=True):
        if k not in os.environ:
            if raising: raise KeyError(k)
            return
        old = os.environ[k]; self._undo.append(lambda: os.environ.__setitem__(k, old)); del os.environ[k]
    def undo(self):
        for f in reversed(self._undo): f()
        self._undo = []


class Config:
    def __init__(self, opts): self.opts = opts; self.inis = []
    def getoption(self, name, default=None): return self.opts.get(name.lstrip("-").replace("-", "_"), default)
    def addinivalue_line(self, k, v): self.inis.append((k, v))


class Parser:
    def __init__(self, cfg): self.cfg = cfg; self.known = {}
    def addoption(self, name, action=None, default=None, help=None, **k):
        key = name.lstrip("-").replace("-", "_")
        if key in self.known: raise ValueError(f"option {name} already added")
        self.known[key] = (action, default)


def main(argv):
    opts = {"m": None, "k": None, "x": False, "v": False, "browser": []}; paths = []
    it = iter(argv)
    for a in it:
        if a == "-m": opts["m"] = next(it)
        elif a == "-k": opts["k"] = next(it)
        elif a in ("-x", "--exitfirst"): opts["x"] = True
        elif a in ("-v", "-vv"): opts["v"] = True
        elif a.startswith("--tb"): continue
        elif a == "--browser": opts["browser"].append(next(it))
        elif a.startswith("-"): continue
        else: paths.append(a)
    here = os.path.dirname(os.path.abspath(__file__)); root = os.path.dirname(here)
    sys.path.insert(0, root); os.chdir(root)
    cfg = Config(opts); parser = Parser(cfg)
    conf = importlib.import_module("tests.conftest")
    if hasattr(conf, "pytest_addoption"): conf.pytest_addoption(parser)
    if hasattr(conf, "pytest_configure"): conf.pytest_configure(cfg)
    fixtures = {f._fixture["name"]: f for f in vars(conf).values() if callable(f) and hasattr(f, "_fixture")}
    files = []
    for p in (paths or ["tests"]):
        p = p.split("::")[0]
        if os.path.isdir(p): files += sorted(os.path.join(p, f) for f in os.listdir(p) if re.match(r"test_.*\.py$", f))
        else: files.append(p)
    items = []
    for fp in files:
        name = "tests." + os.path.splitext(os.path.basename(fp))[0]
        m = importlib.import_module(name)
        local = {f._fixture["name"]: f for f in vars(m).values() if callable(f) and hasattr(f, "_fixture")}
        for fname, fn in vars(m).items():
            if fname.startswith("test_") and not inspect.isfunction(fn):            # never drop a test silently
                items.append((f"{fp}::{fname}", None, {}, [], local)); continue
            if not (fname.startswith("test_") and inspect.isfunction(fn)): continue
            marks = getattr(fn, "_marks", []) + getattr(m, "pytestmark", [])
            combos = [((), {}, "", [])]
            for mk in [x for x in reversed(getattr(fn, "_marks", [])) if x.name == "parametrize"]:
                names = [n.strip() for n in (mk.args[0].split(",") if isinstance(mk.args[0], str) else mk.args[0])]
                vals, ids = mk.args[1], mk.kwargs.get("ids")
                new = []
                for (_, kw, idp, mks) in combos:
                    for i, v in enumerate(vals):
                        extra = []
                        if isinstance(v, _Param): extra = list(v.marks) if isinstance(v.marks, (list, tuple)) else [v.marks]; pid = v.id; v = v.values if len(names) > 1 else v.values[0]
                        else: pid = None
                        vv = v if len(names) > 1 else (v,)
                        label = pid or (ids[i] if isinstance(ids, (list, tuple)) else (ids(v) if callable(ids) else "-".join(str(x)[:30] for x in vv)))
                        new.append(((), dict(kw, **dict(zip(names, vv))), (idp + "-" if idp else "") + str(label), mks + extra))
                combos = new
            for (_, kw, idp, mks) in combos:
                items.append((f"{fp}::{fname}" + (f"[{idp}]" if idp else ""), fn, kw, marks + mks, local))
    def selected(nodeid, marks):
        names = {mk.name for mk in marks}
        if opts["m"]:
            expr = re.sub(r"\b(?!and\b|or\b|not\b)([A-Za-z_]\w*)\b", lambda x: str(x.group(1) in names), opts["m"])
            if not eval(expr): return False
        if opts["k"] and opts["k"].lower() not in nodeid.lower(): return False
        return True
    session_cache, results = {}, {"passed": 0, "failed": 0, "skipped": 0, "deselected": 0}; fails = []; t0 = time.time()
    for nodeid, fn, kw, marks, local in items:
        if not selected(nodeid, marks): results["deselected"] += 1; continue
        cache, teardowns, mp = {}, [], MonkeyPatch(); tmp = tempfile.mkdtemp(prefix="pt-")
        class Request:
            config = cfg; node = types.SimpleNamespace(name=nodeid, get_closest_marker=lambda n: next((x for x in marks if x.name == n), None)); param = None
        def get(name):
            if name in kw: return kw[name]
            if name in cache: return cache[name]
            if name == "tmp_path":
                import pathlib; cache[name] = pathlib.Path(tmp); return cache[name]
            if name == "monkeypatch": return mp
            if name == "request": return Request
            if name == "pytestconfig": return cfg
            f = local.get(name) or fixtures.get(name)
            if f is None: raise LookupError(f"fixture '{name}' not found")
            if f._fixture["scope"] == "session" and name in session_cache: return session_cache[name]
            args = {a: get(a) for a in inspect.signature(f).parameters}
            v = f(**args)
            if inspect.isgenerator(v):
                gen = v; v = next(gen)
                (session_teardowns if f._fixture["scope"] == "session" else teardowns).append(gen)
            (session_cache if f._fixture["scope"] == "session" else cache)[name] = v
            return v
        status, err = "passed", ""
        try:
            for af in list(fixtures.values()) + list(local.values()):
                if af._fixture["autouse"]: get(af._fixture["name"])
            for mk in marks:
                if mk.name == "skip": raise Skipped(mk.kwargs.get("reason", ""))
                if mk.name == "skipif" and mk.args and mk.args[0]: raise Skipped(mk.kwargs.get("reason", ""))
            if fn is None: raise Failed("not a test function: a decorator returned something else")
            fn(**{a: get(a) for a in inspect.signature(fn).parameters})
        except Skipped as e: status, err = "skipped", str(e)
        except Exception: status, err = "failed", traceback.format_exc(limit=6)
        finally:
            for gen in reversed(teardowns):
                try: next(gen)
                except StopIteration: pass
                except Exception: status, err = "failed", traceback.format_exc(limit=4)
            mp.undo(); shutil.rmtree(tmp, ignore_errors=True)
        results[status] += 1
        if opts["v"] or status == "failed": print(f"{nodeid} {status.upper()}" + (f"  ({err})" if status == "skipped" else ""))
        if status == "failed":
            fails.append((nodeid, err)); print("    " + err.strip().splitlines()[-1][:400])
            if opts["x"]: break
    for gen in reversed(session_teardowns):
        try: next(gen)
        except StopIteration: pass
    print("=" * 70)
    for nodeid, err in fails: print(f"FAILED {nodeid}\n{err[-1500:]}")
    print(f"{results['passed']} passed, {results['failed']} failed, {results['skipped']} skipped, {results['deselected']} deselected in {time.time() - t0:.1f}s")
    return 1 if results["failed"] else 0


session_teardowns = []
if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
