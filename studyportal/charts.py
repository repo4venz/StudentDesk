"""Charts drawn on the server as plain SVG: no scripts, work offline on the home network, print well, and can link to pages."""
import html, math

def band(p): return "#2E7D32" if p >= 70 else ("#E0A100" if p >= 50 else "#C62828")
def _e(s): return html.escape(str(s), quote=True)

def _role(rows):
    """A chart is one image unless it has links: an image can't contain links (screen readers skip them), so then it is a named group (SD-021)."""
    return 'role="group"' if any(r[-1] for r in rows) else 'role="img"'

def pie(segs, title):
    """segs: [(label, value, colour, link or None)] -> a donut with a legend; each slice and legend row links to its list."""
    total = sum(v for _, v, _, _ in segs)
    if not total: return '<p class="muted">Nothing to show yet.</p>'
    C = 2 * math.pi * 45; off = 0.0; rows = len([s for s in segs if s[1]])
    out = [f'<svg class="chart pie" viewBox="0 0 330 {max(150, 26 * rows + 20)}" {_role(segs)} aria-label="{_e(title)}"><title>{_e(title)}</title>']
    for label, v, col, href in segs:
        if v <= 0: continue
        L = C * v / total
        arc = (f'<circle r="45" cx="75" cy="75" fill="none" stroke="{col}" stroke-width="28" stroke-dasharray="{L:.2f} {C - L:.2f}" '
               f'stroke-dashoffset="{-off:.2f}" transform="rotate(-90 75 75)"><title>{_e(label)}: {v}</title></circle>')
        out.append(f'<a href="{_e(href)}" tabindex="-1" aria-hidden="true">{arc}</a>' if href else arc); off += L    # the legend row is the keyboard and screen-reader link
    out.append(f'<text x="75" y="80" text-anchor="middle" class="pie-total">{total}</text>')
    y = 24
    for label, v, col, href in segs:
        if v <= 0: continue
        row = f'<rect x="165" y="{y - 12}" width="14" height="14" rx="3" fill="{col}"/><text x="186" y="{y}" class="lg">{_e(label)} ({v})</text>'
        out.append(f'<a href="{_e(href)}" aria-label="{_e(label)} ({v})">{row}</a>' if href else row); y += 26
    out.append("</svg>"); return "".join(out)

def bars(items, title):
    """items: [(label, percent, note, link or None)] -> horizontal bars coloured by how well it's going.
    Names are shown whole: if one is too long for the 165 px column, each name goes on its own line above its bar (SD-021a)."""
    if not items: return '<p class="muted">No marked work yet.</p>'
    stack = max(len(str(it[0])) for it in items) > 26
    step = 42 if stack else 30
    h = step * len(items) + 12
    out = [f'<svg class="chart bars" viewBox="0 0 420 {h}" {_role(items)} aria-label="{_e(title)}"><title>{_e(title)}</title>']
    for i, (label, p, note, href) in enumerate(items):
        y = 8 + step * i; pc = max(0, min(100, p))
        if stack:
            w = max(2, round(3.6 * pc)); fit = ' textLength="408" lengthAdjust="spacingAndGlyphs"' if len(label) > 62 else ""     # names start 2 in, so an A or W isn't cut at the edge (SD-024)
            row = (f'<text x="2" y="{y + 12}" class="lg"{fit}>{_e(label)} </text><rect x="0" y="{y + 19}" width="360" height="16" rx="4" class="track" fill="#EEF1F6"/>'
                   f'<rect x="0" y="{y + 19}" width="{w}" height="16" rx="4" fill="{band(p)}"/>'
                   f'<text x="{min(366, 6 + w)}" y="{y + 31}" class="val">{p}%</text>')
        else:
            w = max(2, round(2.2 * pc))
            row = (f'<text x="2" y="{y + 15}" class="lg">{_e(label)} </text><rect x="170" y="{y + 3}" width="220" height="16" rx="4" class="track" fill="#EEF1F6"/>'
                   f'<rect x="170" y="{y + 3}" width="{w}" height="16" rx="4" fill="{band(p)}"/>'
                   + (f'<text x="{176 + w}" y="{y + 15}" class="val">{p}%</text>' if 176 + w + 7.5 * len(f"{p}%") + 2 <= 420
                      else f'<text x="{164 + w}" y="{y + 15}" class="val in" text-anchor="end">{p}%</text>'))   # no room after the bar: inside its end (SD-024)
        tip = f'<title>{_e(label)}: {p}% {_e(note)}</title>'
        if href:     # the tooltip sits outside the link, so the link holds only the words shown, all in its name (SD-021a, WCAG 2.5.3)
            name = f"{label} {p}%" + (f", {note}" if note else "")
            out.append(f'<g role="none">{tip}<a href="{_e(href)}" aria-label="{_e(name)}">{row}</a></g>')
        else:
            out.append(f'<g role="none">{tip}{row}</g>')
    out.append("</svg>"); return "".join(out)

def trend(points, title):
    """points: [(label, percent)] oldest first -> a small line chart."""
    if len(points) < 2: return '<p class="muted">The trend appears after two marked tests.</p>'
    W, H, n = 420, 150, len(points); xs = [20 + i * (W - 40) / (n - 1) for i in range(n)]; ys = [H - 20 - (H - 40) * max(0, min(100, p)) / 100 for _, p in points]
    out = [f'<svg class="chart trend" viewBox="0 0 {W} {H}" role="img" aria-label="{_e(title)}"><title>{_e(title)}</title>']
    for g_ in (0, 50, 100):
        y = H - 20 - (H - 40) * g_ / 100; out.append(f'<line x1="20" x2="{W - 20}" y1="{y:.1f}" y2="{y:.1f}" class="grid"/><text x="0" y="{y + 4:.1f}" class="ax">{g_}</text>')
    out.append('<polyline fill="none" stroke="#1C3F94" stroke-width="2.5" points="' + " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys)) + '"/>')
    from .routes_v37 import uk_date                                # dates on pages the UK way (SD-015)
    for (lab, p), x, y in zip(points, xs, ys): out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{band(p)}"><title>{_e(uk_date(lab))}: {p}%</title></circle>')
    out.append("</svg>"); return "".join(out)
