"""Every URL rule of the portal: rule, method, endpoint, module, line and the capability its @login_required asks for.
Run:  python tests/route_inventory.py [output.csv]   (default: ..\\test-results\\p3\\routes.csv next to the study_portal folder)
Also imported by tests/test_route_matrix.py, so the matrix always covers exactly the rules create_app() registers."""
import csv, inspect, os, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); APP = os.path.dirname(HERE)
if APP not in sys.path: sys.path.insert(0, APP)

NO_DECORATOR = "(own checks)"


def required_cap(view):
    """The capability login_required(cap) was given: None = any signed-in account; NO_DECORATOR = the view checks for itself (or is public)."""
    names = getattr(getattr(view, "__code__", None), "co_freevars", ())
    cells = dict(zip(names, [c.cell_contents for c in (view.__closure__ or ())]))
    return cells["cap"] if "fn" in cells and "cap" in cells else NO_DECORATOR


def inventory(app):
    out = []
    for r in sorted(app.url_map.iter_rules(), key=lambda r: r.rule):
        view = app.view_functions[r.endpoint]; real = inspect.unwrap(view)
        try: line = inspect.getsourcelines(real)[1]
        except (OSError, TypeError): line = ""
        for m in sorted(r.methods - {"HEAD", "OPTIONS"}):
            out.append({"rule": r.rule, "method": m, "endpoint": r.endpoint, "module": getattr(real, "__module__", ""), "line": line, "cap": required_cap(view)})
    return out


def main(argv):
    os.environ.setdefault("STUDYDESK_NO_THREADS", "1")
    with tempfile.TemporaryDirectory() as d:
        os.environ["STUDYDESK_DATA"] = d
        from studyportal.app import create_app
        rows = inventory(create_app(os.path.join(d, "portal.db")))
    dest = argv[1] if len(argv) > 1 else os.path.join(os.path.dirname(APP), "test-results", "p3", "routes.csv")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    print(f"{len({r['rule'] for r in rows})} rules, {len(rows)} rule and method pairs -> {dest}")


if __name__ == "__main__":
    main(sys.argv)
