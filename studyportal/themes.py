"""Colour schemes (themes). One definition per scheme of the semantic colour tokens every page uses; the allow-list is checked on the
server, so an unknown or missing value always falls back to the Student Desk brand scheme. Light schemes pair with a dark scheme for
'Dark' mode (and for 'Same as my device' when the device is dark); the two dark schemes are always dark."""

DEFAULT = "classic-navy-teal"
NAMES = {"classic-navy-teal": "Classic navy and teal (Student Desk)", "warm-slate": "Warm slate", "sage-parchment": "Sage and parchment",
         "royal-indigo": "Royal indigo", "dark-study": "Dark study", "charcoal-espresso": "Charcoal espresso"}
DARK = ("dark-study", "charcoal-espresso")
PAIR = {"classic-navy-teal": "dark-study", "warm-slate": "slate-night", "sage-parchment": "sage-night", "royal-indigo": "royal-night", "dark-study": "dark-study", "charcoal-espresso": "charcoal-espresso"}
LIGHT = {"dark-study": "study-light", "charcoal-espresso": "espresso-light"}             # the dark schemes' light looks, for Mode: Light
RENDER_DARK = ("dark-study", "charcoal-espresso", "slate-night", "sage-night", "royal-night")       # the dark looks pages can be drawn in

_STATUS_LIGHT = {"success-bg": "#ECFDF3", "success-fg": "#067647", "success-border": "#ABEFC6", "warning-bg": "#FFFAEB", "warning-fg": "#93370D", "warning-border": "#FEDF89",
                 "error-bg": "#FEF3F2", "error-fg": "#B42318", "error-border": "#FECDCA", "info-bg": "#F0F9FF", "info-fg": "#075985", "info-border": "#B9E6FE"}
_STATUS_DARK = {"success-bg": "#0F2E22", "success-fg": "#6CE9A6", "success-border": "#1F5B40", "warning-bg": "#2E230F", "warning-fg": "#FDCB6E", "warning-border": "#6B4E17",
                "error-bg": "#3A1716", "error-fg": "#FDA29B", "error-border": "#7A2B26", "info-bg": "#0E2A3A", "info-fg": "#7CD4FD", "info-border": "#1F4D66"}

TOKENS = {
    "classic-navy-teal": dict(_STATUS_LIGHT, **{"bg-canvas": "#F8FAFC", "bg-surface": "#FFFFFF", "bg-subtle": "#F1F5F9", "bg-hover": "#EEF2F6", "bg-selected": "#E6F4F2",
        "text-primary": "#0F1F2E", "text-secondary": "#3D5266", "text-muted": "#55657A", "text-heading": "#0B2536", "text-on-accent": "#FFFFFF",
        "border-subtle": "#E2E8F0", "border-strong": "#CBD5E1", "accent-primary": "#0F766E", "accent-hover": "#115E59", "accent-indicator": "#0D9488", "focus-ring": "#0D9488",
        "focus-ring-soft": "rgba(13, 148, 136, .30)", "highlight-bg": "#FDF4E3", "highlight-fg": "#7A5108", "highlight-border": "#D99B26", "logo-plate": "transparent", "scheme": "light"}),
    "warm-slate": dict(_STATUS_LIGHT, **{"bg-canvas": "#F6F5F2", "bg-surface": "#FDFCFA", "bg-subtle": "#F0EEEA", "bg-hover": "#EBE8E2", "bg-selected": "#E6EDF5",
        "text-primary": "#1F2933", "text-secondary": "#3E4C59", "text-muted": "#58646F", "text-heading": "#1F2933", "text-on-accent": "#FFFFFF",
        "border-subtle": "#E4E0D8", "border-strong": "#CFC9BE", "accent-primary": "#2B547E", "accent-hover": "#1E3F61", "accent-indicator": "#2B547E", "focus-ring": "#2B547E",
        "focus-ring-soft": "rgba(43, 84, 126, .28)", "highlight-bg": "#FAF1E1", "highlight-fg": "#6F4C12", "highlight-border": "#C9913B", "logo-plate": "transparent", "scheme": "light"}),
    "sage-parchment": dict(_STATUS_LIGHT, **{"bg-canvas": "#F4F6F4", "bg-surface": "#FCFDFC", "bg-subtle": "#EDF1EE", "bg-hover": "#E7EDE9", "bg-selected": "#E1EEE6",
        "text-primary": "#1B2E26", "text-secondary": "#384B42", "text-muted": "#52645B", "text-heading": "#1B2E26", "text-on-accent": "#FFFFFF",
        "border-subtle": "#DDE5DF", "border-strong": "#C4D0C7", "accent-primary": "#2D6A4F", "accent-hover": "#1F4E3A", "accent-indicator": "#2D6A4F", "focus-ring": "#2D6A4F",
        "focus-ring-soft": "rgba(45, 106, 79, .28)", "highlight-bg": "#F7F0DD", "highlight-fg": "#664B11", "highlight-border": "#B78727", "logo-plate": "transparent", "scheme": "light"}),
    "royal-indigo": dict(_STATUS_LIGHT, **{"bg-canvas": "#F6F7FB", "bg-surface": "#FFFFFF", "bg-subtle": "#EEF0F7", "bg-hover": "#E9ECF5", "bg-selected": "#ECEBFA",
        "text-primary": "#171E3A", "text-secondary": "#3B4366", "text-muted": "#555E82", "text-heading": "#171E3A", "text-on-accent": "#FFFFFF",
        "border-subtle": "#E1E4EF", "border-strong": "#C9CEE0", "accent-primary": "#3730A3", "accent-hover": "#2E2785", "accent-indicator": "#3730A3", "focus-ring": "#3730A3",
        "focus-ring-soft": "rgba(55, 48, 163, .26)", "highlight-bg": "#FAF0DC", "highlight-fg": "#6E4A0C", "highlight-border": "#C88A1E", "logo-plate": "transparent", "scheme": "light"}),
    "dark-study": dict(_STATUS_DARK, **{"bg-canvas": "#0D1720", "bg-surface": "#13212E", "bg-subtle": "#101C27", "bg-hover": "#1A2C3B", "bg-selected": "#123236",
        "text-primary": "#E8EEF3", "text-secondary": "#B9C5D0", "text-muted": "#93A3B2", "text-heading": "#E8EEF3", "text-on-accent": "#071917",
        "border-subtle": "#203244", "border-strong": "#30495C", "accent-primary": "#2DD4BF", "accent-hover": "#5EEAD4", "accent-indicator": "#2DD4BF", "focus-ring": "#2DD4BF",
        "focus-ring-soft": "rgba(45, 212, 191, .35)", "highlight-bg": "#2A2314", "highlight-fg": "#F3C46B", "highlight-border": "#D99B26", "logo-plate": "#FFFFFF", "scheme": "dark"}),
    "charcoal-espresso": dict(_STATUS_DARK, **{"bg-canvas": "#161514", "bg-surface": "#201E1C", "bg-subtle": "#1B1A18", "bg-hover": "#2A2724", "bg-selected": "#1E302C",
        "text-primary": "#EDE9E3", "text-secondary": "#CBC4BA", "text-muted": "#A59D92", "text-heading": "#EDE9E3", "text-on-accent": "#0B1A17",
        "border-subtle": "#2F2C29", "border-strong": "#47423C", "accent-primary": "#5EB5A6", "accent-hover": "#7CC9BB", "accent-indicator": "#5EB5A6", "focus-ring": "#5EB5A6",
        "focus-ring-soft": "rgba(94, 181, 166, .35)", "highlight-bg": "#2C2416", "highlight-fg": "#F0C36D", "highlight-border": "#D99B26", "logo-plate": "#FFFFFF", "scheme": "dark"}),
}


def _tune(key, **kw):
    TOKENS[key].update(kw)

# status colours in each scheme's own tones (all still green, amber, red and the accent for information)
_tune("warm-slate", **{"success-bg": "#EEF4EA", "success-fg": "#356628", "success-border": "#C9DCBF", "warning-bg": "#FBF3E4", "warning-fg": "#7A5108", "warning-border": "#E6CB94",
                       "error-bg": "#FBEEEB", "error-fg": "#A13A2B", "error-border": "#EBC6BE"})
_tune("sage-parchment", **{"success-bg": "#E6F0EA", "success-fg": "#24593F", "success-border": "#BFD8C9", "warning-bg": "#F8F1E0", "warning-fg": "#6E4F0F", "warning-border": "#E2CF9C",
                           "error-bg": "#F9ECEA", "error-fg": "#9B3326", "error-border": "#E8C3BD"})
_tune("royal-indigo", **{"success-bg": "#EAF5EF", "success-fg": "#1D6B45", "success-border": "#BFE0CD", "warning-bg": "#FBF2E2", "warning-fg": "#7A4F08", "warning-border": "#E9CF9F",
                         "error-bg": "#FCEEF0", "error-fg": "#A8243A", "error-border": "#F0C3CB"})
_tune("charcoal-espresso", **{"success-bg": "#1F2A20", "success-fg": "#9AD8A6", "success-border": "#3B5A40", "warning-bg": "#2E2617", "warning-fg": "#F0C36D", "warning-border": "#6B5225",
                              "error-bg": "#33201C", "error-fg": "#F4A99A", "error-border": "#6E3A30"})
TOKENS["sage-night"] = dict(TOKENS["dark-study"], **{"bg-canvas": "#101914", "bg-surface": "#16221C", "bg-subtle": "#121D17", "bg-hover": "#1F2E26", "bg-selected": "#1D3A2C",
    "text-primary": "#E6EEE9", "text-secondary": "#B9C9BF", "text-muted": "#93A69A", "text-heading": "#E6EEE9", "text-on-accent": "#0A1A12", "border-subtle": "#23352B", "border-strong": "#355043",
    "accent-primary": "#74C69D", "accent-hover": "#95D5B2", "accent-indicator": "#74C69D", "focus-ring": "#74C69D", "focus-ring-soft": "rgba(116, 198, 157, .35)",
    "highlight-bg": "#2A2616", "highlight-fg": "#E9C46A", "highlight-border": "#B78727"})
TOKENS["royal-night"] = dict(TOKENS["dark-study"], **{"bg-canvas": "#10121F", "bg-surface": "#171A2C", "bg-subtle": "#131627", "bg-hover": "#20243A", "bg-selected": "#25264A",
    "text-primary": "#E8E9F5", "text-secondary": "#BEC1DB", "text-muted": "#9A9EBF", "text-heading": "#E8E9F5", "text-on-accent": "#12112B", "border-subtle": "#262A42", "border-strong": "#3A3F60",
    "accent-primary": "#A5A3F5", "accent-hover": "#C0BEF8", "accent-indicator": "#A5A3F5", "focus-ring": "#A5A3F5", "focus-ring-soft": "rgba(165, 163, 245, .35)",
    "highlight-bg": "#2C2414", "highlight-fg": "#F0C36D", "highlight-border": "#C88A1E"})
TOKENS["slate-night"] = dict(TOKENS["dark-study"], **{"bg-canvas": "#14171B", "bg-surface": "#1B2026", "bg-subtle": "#171B20", "bg-hover": "#242A31", "bg-selected": "#1F2D3D",
    "text-primary": "#E9ECEF", "text-secondary": "#C2C8CF", "text-muted": "#9AA3AD", "text-heading": "#E9ECEF", "text-on-accent": "#0D1722", "border-subtle": "#283038", "border-strong": "#3B4550",
    "accent-primary": "#8DB4DE", "accent-hover": "#A9C7E8", "accent-indicator": "#8DB4DE", "focus-ring": "#8DB4DE", "focus-ring-soft": "rgba(141, 180, 222, .35)",
    "highlight-bg": "#2C2617", "highlight-fg": "#E8C07A", "highlight-border": "#C9913B"})
TOKENS["study-light"] = dict(TOKENS["classic-navy-teal"], **{"bg-canvas": "#F1F7F7", "bg-surface": "#FFFFFF", "bg-subtle": "#E8F1F1", "bg-hover": "#E2EEEE", "bg-selected": "#DDF1EE",
    "text-primary": "#0F2229", "text-secondary": "#33505A", "text-muted": "#4F6A73", "text-heading": "#0D1720", "border-subtle": "#D6E5E5", "border-strong": "#B9D0D0",
    "accent-primary": "#0E766C", "accent-hover": "#0B5C54", "accent-indicator": "#0E9384", "focus-ring": "#0E9384", "focus-ring-soft": "rgba(14, 147, 132, .30)"})
TOKENS["espresso-light"] = dict(TOKENS["warm-slate"], **{"bg-canvas": "#F5F1EB", "bg-surface": "#FCFAF7", "bg-subtle": "#EFE9E1", "bg-hover": "#E9E2D8", "bg-selected": "#E3EFEB",
    "text-primary": "#2A241E", "text-secondary": "#4A4239", "text-muted": "#655B50", "text-heading": "#201B16", "border-subtle": "#E2DACF", "border-strong": "#CDC2B4",
    "accent-primary": "#2F6E64", "accent-hover": "#24564E", "accent-indicator": "#2F6E64", "focus-ring": "#2F6E64", "focus-ring-soft": "rgba(47, 110, 100, .28)",
    "highlight-bg": "#F8EFDD", "highlight-fg": "#6E4D12", "highlight-border": "#D99B26"})
for _k, _t in TOKENS.items():                                     # information banners use the scheme's accent
    _t.update({"info-bg": _t["bg-selected"], "info-fg": _t["accent-primary"], "info-border": _t["accent-indicator"]})

# chart series colours (38.0, subject-wise marks chart): one fixed order, a light and a dark set, chosen so neighbours stay apart for
# colour-blind readers and every colour has 3:1 against the chart's surfaces in every scheme (checked in PAIRS_AA below)
_SERIES_LIGHT = {"chart-1": "#257DE0", "chart-2": "#D9560F", "chart-3": "#00896E", "chart-4": "#A97400", "chart-5": "#C9407F", "chart-6": "#2F7D1F"}
_SERIES_DARK = {"chart-1": "#338CED", "chart-2": "#E76624", "chart-3": "#00A888", "chart-4": "#D28E05", "chart-5": "#E24D8B", "chart-6": "#0AAC23"}
for _k, _t in TOKENS.items():
    _t.update(_SERIES_DARK if _t["scheme"] == "dark" else _SERIES_LIGHT)

# how well it's going (bars, trend dots, mastery colours and keys) and the pie's neutral 'To do' slice (38.0 R7, D38-63): fixed colours
# before, some of them invisible on dark cards. Each has 3:1 against every surface in every scheme (PAIRS_AA below); 'on-band' is the value
# written inside a full bar. The pie (Marked, Waiting, In progress, To do, Scheduled = chart-3, chart-4, chart-1, chart-neutral, chart-7)
# passes the palette validator's colour-blind and normal-vision separation for every pair of touching slices (the ring included) in both
# sets; the neutral is deliberately grey and set apart by lightness.
_BANDS_LIGHT = {"band-hi": "#2E7D32", "band-mid": "#A97400", "band-lo": "#C62828", "band-none": "#7D8798", "on-band": "#FFFFFF", "chart-neutral": "#475467", "chart-7": "#6B4FD8"}
_BANDS_DARK = {"band-hi": "#3FB46A", "band-mid": "#E0A100", "band-lo": "#F0605D", "band-none": "#8A96A8", "on-band": "#0D1720", "chart-neutral": "#B4BECC", "chart-7": "#8B74F0"}
for _k, _t in TOKENS.items():
    _t.update(_BANDS_DARK if _t["scheme"] == "dark" else _BANDS_LIGHT)


def valid(key):
    """A scheme a person or admin may choose (the six in NAMES); anything else is refused."""
    return key if key in NAMES else None


def resolve(user_scheme, mode, portal_default):
    """(data-theme, data-mode, data-dark): the look to draw, the person's mode, and the dark look to use when their device is dark.
    Light schemes: Light, Dark or the device decides. Dark schemes (Dark study, Charcoal espresso): their own dark look, or their light companion when Mode is Light."""
    scheme = valid(user_scheme) or valid(portal_default) or DEFAULT
    mode = mode if mode in ("auto", "light", "dark") else "auto"
    if scheme in DARK:
        return (LIGHT[scheme], "light", scheme) if mode == "light" else (scheme, "dark", scheme)
    if mode == "dark": return PAIR[scheme], "dark", PAIR[scheme]
    return scheme, mode, PAIR[scheme]


# ---------------------------------------------------------------- the stylesheet, made from the tokens
MAP = {"--bg": "bg-canvas", "--surface": "bg-surface", "--surface-2": "bg-subtle", "--surface-hover": "bg-hover", "--border": "border-subtle", "--border-strong": "border-strong",
       "--text": "text-primary", "--text-2": "text-secondary", "--text-3": "text-muted", "--navy": "text-heading", "--primary": "accent-primary", "--primary-hover": "accent-hover",
       "--primary-soft": "bg-selected", "--primary-ring": "focus-ring-soft", "--on-primary": "text-on-accent", "--brand-teal": "accent-indicator", "--amber": "highlight-border",
       "--amber-soft": "highlight-bg", "--success": "success-fg", "--success-soft": "success-bg", "--success-line": "success-border", "--warning": "warning-fg",
       "--warning-soft": "warning-bg", "--warning-line": "warning-border", "--danger": "error-fg", "--danger-soft": "error-bg", "--danger-line": "error-border",
       "--info-soft": "info-bg", "--info-line": "info-border", "--ink": "text-primary", "--muted": "text-muted", "--line": "border-subtle", "--brand": "accent-primary",
       "--brand-dark": "accent-hover", "--card": "bg-surface", "--accent": "bg-selected"}


def _block(key):
    t = TOKENS[key]
    own = "; ".join(f"--{k}: {v}" for k, v in t.items() if k != "scheme")
    return own + f"; color-scheme: {t['scheme']}"


def css():
    out = ["/* Colour schemes: made by studyportal/themes.py from one table of semantic tokens (do not edit by hand) */",
           ":root, html[data-theme] { " + "; ".join(f"{a}: var(--{b})" for a, b in MAP.items()) + "; --danger-ring: var(--focus-ring-soft); }",
           ":root { " + _block(DEFAULT) + " }"]
    for k in TOKENS: out.append(f'html[data-theme="{k}"] {{ {_block(k)} }}')
    out.append("@media (prefers-color-scheme: dark) {")
    for k in RENDER_DARK: out.append(f'  html[data-mode="auto"][data-dark="{k}"] {{ {_block(k)} }}')
    out.append("}")
    return "\n".join(out) + "\n"


def _lum(h):
    h = h.lstrip("#"); c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def ratio(a, b):
    la, lb = _lum(a), _lum(b); return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


PAIRS_AA = [("text-primary", "bg-canvas", 4.5), ("text-primary", "bg-surface", 4.5), ("text-primary", "bg-subtle", 4.5), ("text-secondary", "bg-surface", 4.5), ("text-secondary", "bg-canvas", 4.5),
            ("text-secondary", "bg-subtle", 4.5), ("text-muted", "bg-surface", 4.5), ("text-muted", "bg-canvas", 4.5), ("text-muted", "bg-subtle", 4.5), ("text-heading", "bg-surface", 4.5),
            ("text-on-accent", "accent-primary", 4.5), ("text-on-accent", "accent-hover", 4.5), ("accent-primary", "bg-surface", 4.5), ("accent-primary", "bg-canvas", 4.5),
            ("accent-primary", "bg-selected", 4.5), ("text-primary", "bg-selected", 4.5), ("focus-ring", "bg-surface", 3.0), ("accent-indicator", "bg-surface", 3.0),
            ("highlight-fg", "highlight-bg", 4.5), ("success-fg", "success-bg", 4.5), ("warning-fg", "warning-bg", 4.5), ("error-fg", "error-bg", 4.5), ("info-fg", "info-bg", 4.5),
            ("text-primary", "highlight-bg", 4.5), ("text-primary", "success-bg", 4.5), ("text-primary", "error-bg", 4.5), ("text-primary", "info-bg", 4.5), ("text-primary", "warning-bg", 4.5),
            ("border-strong", "bg-surface", 1.4), ("bg-surface", "success-fg", 3.0), ("bg-surface", "error-fg", 3.0), ("bg-surface", "accent-indicator", 3.0)]
PAIRS_AA += [(f"chart-{n}", bg, 3.0) for n in range(1, 7) for bg in ("bg-surface", "bg-subtle", "bg-canvas")]     # chart bars are graphics: 3:1
PAIRS_AA += [(k, bg, 3.0) for k in ("band-hi", "band-mid", "band-lo", "band-none", "chart-neutral", "chart-7") for bg in ("bg-surface", "bg-subtle", "bg-canvas")]
PAIRS_AA += [("on-band", "band-hi", 4.5), ("warning-fg", "warning-bg", 4.5), ("text-primary", "warning-bg", 4.5)]      # a value inside a full bar; the undo bar


def check():
    """Every important pair in every scheme against WCAG AA (border contrast only needs to be visible). Returns the failures."""
    bad = []
    for k, t in TOKENS.items():
        for a, b, need in PAIRS_AA:
            r = ratio(t[a], t[b])
            if r < need: bad.append(f"{k}: {a} on {b} = {r:.2f} (needs {need})")
    return bad
