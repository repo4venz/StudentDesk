"""Charts drawn on the server as plain SVG: no scripts, work offline on the home network, print well, and can link to pages."""
import html, math

def band(p): return "#2E7D32" if p >= 70 else ("#A97400" if p >= 50 else "#C62828")     # the light set: the fallback when the stylesheet isn't there
def band_class(p): return "b-hi" if p >= 70 else ("b-mid" if p >= 50 else "b-lo")        # the theme's colour (--band-hi/mid/lo), right in light and dark (38.0 R7)
TOKEN_HEX = {"chart-1": "#257DE0", "chart-2": "#D9560F", "chart-3": "#00896E", "chart-4": "#A97400", "chart-5": "#C9407F", "chart-6": "#2F7D1F", "chart-7": "#6B4FD8", "chart-neutral": "#475467"}
def _e(s): return html.escape(str(s), quote=True)

def _role(rows):
    """A chart is one image unless it has links: an image can't contain links (screen readers skip them), so then it is a named group (SD-021)."""
    return 'role="group"' if any(r[-1] for r in rows) else 'role="img"'

def pie(segs, title):
    """segs: [(label, value, colour, link or None)] -> a donut with a legend; each slice and legend row links to its list."""
    total = sum(v for _, v, _, _ in segs)
    if not total: return '<p class="muted">Nothing to show yet.</p>'
    C = 2 * math.pi * 45; off = 0.0; rows = len([s for s in segs if s[1]]); gap = 2.0 if rows > 1 else 0.0      # a 2 px gap between slices
    out = [f'<svg class="chart pie" viewBox="0 0 330 {max(150, 26 * rows + 20)}" {_role(segs)} aria-label="{_e(title)}"><title>{_e(title)}</title>']
    for label, v, col, href in segs:
        if v <= 0: continue
        L = C * v / total; cls, hexc = (f' class="k-{col}"', TOKEN_HEX[col]) if col in TOKEN_HEX else ("", col)   # a theme token (38.0 R7) or a fixed colour
        d = max(1.0, L - gap)
        arc = (f'<circle r="45" cx="75" cy="75" fill="none" stroke="{hexc}"{cls} stroke-width="28" stroke-dasharray="{d:.2f} {C - d:.2f}" '
               f'stroke-dashoffset="{-off:.2f}" transform="rotate(-90 75 75)"><title>{_e(label)}: {v}</title></circle>')
        out.append(f'<a href="{_e(href)}" tabindex="-1" aria-hidden="true">{arc}</a>' if href else arc); off += L    # the legend row is the keyboard and screen-reader link
    out.append(f'<text x="75" y="80" text-anchor="middle" class="pie-total">{total}</text>')
    y = 24
    for label, v, col, href in segs:
        if v <= 0: continue
        cls, hexc = (f' class="k-{col}"', TOKEN_HEX[col]) if col in TOKEN_HEX else ("", col)
        row = f'<rect x="165" y="{y - 12}" width="14" height="14" rx="3" fill="{hexc}"{cls}/><text x="186" y="{y}" class="lg">{_e(label)} ({v})</text>'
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
                   f'<rect x="0" y="{y + 19}" width="{w}" height="16" rx="4" fill="{band(p)}" class="{band_class(p)}"/>'
                   f'<text x="{min(366, 6 + w)}" y="{y + 31}" class="val">{p}%</text>')
        else:
            w = max(2, round(2.2 * pc))
            row = (f'<text x="2" y="{y + 15}" class="lg">{_e(label)} </text><rect x="170" y="{y + 3}" width="220" height="16" rx="4" class="track" fill="#EEF1F6"/>'
                   f'<rect x="170" y="{y + 3}" width="{w}" height="16" rx="4" fill="{band(p)}" class="{band_class(p)}"/>'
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
    out.append('<polyline fill="none" stroke="#257DE0" class="line" stroke-width="2.5" points="' + " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys)) + '"/>')
    from .routes_v37 import uk_date                                # dates on pages the UK way (SD-015)
    for (lab, p), x, y in zip(points, xs, ys): out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{band(p)}" class="{band_class(p)}"><title>{_e(uk_date(lab))}: {p}%</title></circle>')
    out.append("</svg>"); return "".join(out)

def _bar_path(x, w, y, base):
    """A vertical bar with a 4 px rounded top (the data end) and a square foot on the baseline."""
    r = min(4.0, w / 2, max(0.0, base - y))
    return (f"M{x:.1f},{base:.1f}V{y + r:.1f}Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f}H{x + w - r:.1f}"
            f"Q{x + w:.1f},{y:.1f} {x + w:.1f},{y + r:.1f}V{base:.1f}Z")

def month_bars(d, title):
    """d: app.subject_months() -> {"months": [{"key", "label", "long"}], "series": [{"name", "n", "cells": {key: (got, max)}}]}.
    A grouped bar chart of the percentage of marks scored each month, one colour per subject (theme tokens --chart-1..6, which follow
    the subject, not its rank), with a legend, a tooltip on each bar and the same numbers as a table (38.0, D38-49)."""
    months, series = (d or {}).get("months") or [], (d or {}).get("series") or []
    if not series: return '<p class="muted">The chart appears once some work from the last six months has been marked.</p>'
    W, H, L, R, T, B = 440, 230, 40, 6, 12, 30
    base = H - B; ph = base - T; band = (W - L - R) / max(1, len(months)); k = len(series)
    bw = max(3.0, min(24.0, (band * 0.84) / k - 2)); gw = k * bw + (k - 1) * 2
    def y_of(p): return base - ph * max(0, min(100, p)) / 100
    out = [f'<svg class="chart mbars" viewBox="0 0 {W} {H}" role="img" aria-label="{_e(title)}"><title>{_e(title)}</title>']
    for g_ in (0, 25, 50, 75, 100):
        y = y_of(g_)
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{y:.1f}" y2="{y:.1f}" class="{"base" if g_ == 0 else "grid"}"/>'
                   f'<text x="{L - 6}" y="{y + 4:.1f}" class="ax" text-anchor="end">{g_}%</text>')
    for i, m in enumerate(months):
        x0 = L + band * i; gx = x0 + (band - gw) / 2
        out.append(f'<text x="{x0 + band / 2:.1f}" y="{H - 10}" class="ax" text-anchor="middle">{_e(m["label"])}</text>')
        for j, s in enumerate(series):
            cell = s["cells"].get(m["key"])
            if not cell or not cell[1]: continue
            got, mx = cell; p = round(100.0 * got / mx); x = gx + j * (bw + 2)
            y = min(y_of(p), base - 2)                                       # a 0% month still shows a 2 px stub to hover
            tip = f'{s["name"]}, {m["long"]}: {p}% ({got:g} of {mx:g} marks)'
            out.append(f'<g class="hit"><title>{_e(tip)}</title><rect x="{x - 1:.1f}" y="{T}" width="{bw + 2:.1f}" height="{ph:.1f}" class="hit-area"/>'
                       f'<path class="s{s["n"]}" d="{_bar_path(x, bw, y, base)}"/></g>')
    out.append("</svg>")
    if k >= 2:
        out.append('<ul class="chart-legend">' + "".join(f'<li><span class="sw sw-{s["n"]}" aria-hidden="true"></span>{_e(s["name"])}</li>' for s in series) + "</ul>")
    else:
        out.append(f'<p class="muted small">Only {_e(series[0]["name"])} has marked work in these months.</p>')
    rows = []
    for m in months:
        tds = []
        for s in series:
            cell = s["cells"].get(m["key"])
            tds.append(f'<td class="num">{round(100.0 * cell[0] / cell[1])}% <span class="muted small">({cell[0]:g} of {cell[1]:g})</span></td>'
                       if cell and cell[1] else '<td class="num muted">none</td>')
        rows.append(f'<tr><th scope="row">{_e(m["long"])}</th>{"".join(tds)}</tr>')
    out.append('<details class="chart-table"><summary>Show as a table</summary><div class="tscroll"><table class="data">'
               f'<caption class="sr-only">{_e(title)}</caption><thead><tr><th scope="col">Month</th>'
               + "".join(f'<th scope="col" class="num">{_e(s["name"])}</th>' for s in series) + f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div></details>')
    return "".join(out)
