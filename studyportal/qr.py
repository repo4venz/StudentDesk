"""QR codes for setting up 2-step sign-in (scan with Authy, Google or Microsoft Authenticator and others).
A small, dependency-free encoder (byte mode, error correction level M, versions 1 to 10), drawn as an SVG.
The method follows the QR code standard (ISO/IEC 18004), as in Project Nayuki's reference implementation."""

ECC_PER_BLOCK_M = (-1, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26)
BLOCKS_M = (-1, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5)
FORMAT_M = 0
MASKS = (lambda x, y: (x + y) % 2, lambda x, y: y % 2, lambda x, y: x % 3, lambda x, y: (x + y) % 3,
         lambda x, y: (x // 3 + y // 2) % 2, lambda x, y: x * y % 2 + x * y % 3, lambda x, y: (x * y % 2 + x * y % 3) % 2,
         lambda x, y: ((x + y) % 2 + x * y % 3) % 2)


def _raw_modules(ver):
    r = (16 * ver + 128) * ver + 64
    if ver >= 2:
        n = ver // 7 + 2; r -= (25 * n - 10) * n - 55
        if ver >= 7: r -= 36
    return r


def _data_codewords(ver): return _raw_modules(ver) // 8 - ECC_PER_BLOCK_M[ver] * BLOCKS_M[ver]


def _mul(x, y):
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D); z ^= ((y >> i) & 1) * x
    return z


def _divisor(degree):
    r = [0] * (degree - 1) + [1]; root = 1
    for _ in range(degree):
        for j in range(degree):
            r[j] = _mul(r[j], root)
            if j + 1 < degree: r[j] ^= r[j + 1]
        root = _mul(root, 2)
    return r


def _remainder(data, div):
    r = [0] * len(div)
    for b in data:
        f = b ^ r.pop(0); r.append(0)
        for i, c in enumerate(div): r[i] ^= _mul(c, f)
    return r


def _codewords(text_bytes):
    for ver in range(1, 11):
        cap = _data_codewords(ver) * 8; cb = 8 if ver <= 9 else 16          # the length field is 16 bits from version 10
        if 4 + cb + 8 * len(text_bytes) <= cap: break
    else: raise ValueError("Too long for a QR code here")
    bits = []
    def put(v, n): bits.extend((v >> i) & 1 for i in reversed(range(n)))
    put(4, 4); put(len(text_bytes), cb)
    for b in text_bytes: put(b, 8)
    put(0, min(4, cap - len(bits)))
    put(0, (-len(bits)) % 8)
    pad = 0xEC
    while len(bits) < cap: put(pad, 8); pad ^= 0xEC ^ 0x11
    data = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    nb, ecl = BLOCKS_M[ver], ECC_PER_BLOCK_M[ver]; raw = _raw_modules(ver) // 8
    short = nb - raw % nb; slen = raw // nb; div = _divisor(ecl); blocks = []; k = 0
    for i in range(nb):
        d = data[k:k + slen - ecl + (0 if i < short else 1)]; k += len(d)
        e = _remainder(d, div)
        if i < short: d = d + [0]
        blocks.append(d + e)
    out = []
    for i in range(len(blocks[0])):
        for j, b in enumerate(blocks):
            if i != slen - ecl or j >= short: out.append(b[i])
    return ver, out


def _matrix(ver, words, mask):
    n = ver * 4 + 17; m = [[False] * n for _ in range(n)]; fn = [[False] * n for _ in range(n)]
    def setf(x, y, v): m[y][x] = v; fn[y][x] = True
    for i in range(n): setf(6, i, i % 2 == 0); setf(i, 6, i % 2 == 0)
    for cx, cy in ((3, 3), (n - 4, 3), (3, n - 4)):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                if 0 <= cx + dx < n and 0 <= cy + dy < n: setf(cx + dx, cy + dy, max(abs(dx), abs(dy)) not in (2, 4))
    if ver > 1:
        na = ver // 7 + 2; step = (ver * 8 + na * 3 + 5) // (na * 4 - 4) * 2
        pos = list(reversed([n - 7 - i * step for i in range(na - 1)] + [6]))
        for i in range(na):
            for j in range(na):
                if (i, j) in ((0, 0), (0, na - 1), (na - 1, 0)): continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3): setf(pos[i] + dx, pos[j] + dy, max(abs(dx), abs(dy)) != 1)
    def format_bits(mk):
        d = FORMAT_M << 3 | mk; r = d
        for _ in range(10): r = (r << 1) ^ ((r >> 9) * 0x537)
        b = (d << 10 | r) ^ 0x5412; bit = lambda i: (b >> i) & 1 != 0
        for i in range(6): setf(8, i, bit(i))
        setf(8, 7, bit(6)); setf(8, 8, bit(7)); setf(7, 8, bit(8))
        for i in range(9, 15): setf(14 - i, 8, bit(i))
        for i in range(8): setf(n - 1 - i, 8, bit(i))
        for i in range(8, 15): setf(8, n - 15 + i, bit(i))
        setf(8, n - 8, True)
    format_bits(0)
    if ver >= 7:
        r = ver
        for _ in range(12): r = (r << 1) ^ ((r >> 11) * 0x1F25)
        b = ver << 12 | r
        for i in range(18):
            v = (b >> i) & 1 != 0; a, c = n - 11 + i % 3, i // 3; setf(a, c, v); setf(c, a, v)
    i = 0; right = n - 1
    while right >= 1:
        if right == 6: right = 5
        for vert in range(n):
            for j in range(2):
                x = right - j; up = (right + 1) & 2 == 0; y = n - 1 - vert if up else vert
                if not fn[y][x] and i < len(words) * 8:
                    m[y][x] = (words[i >> 3] >> (7 - (i & 7))) & 1 != 0; i += 1
        right -= 2
    for y in range(n):
        for x in range(n):
            if not fn[y][x] and MASKS[mask](x, y) == 0: m[y][x] = not m[y][x]
    format_bits(mask)
    return m


def _penalty(m):
    n = len(m); p = 0
    for rows in (m, [list(c) for c in zip(*m)]):
        for row in rows:
            run, last = 0, None
            for v in row:
                if v == last: run += 1
                else:
                    if run >= 5: p += run - 2
                    run, last = 1, v
            if run >= 5: p += run - 2
    for y in range(n - 1):
        for x in range(n - 1):
            if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]: p += 3
    dark = sum(map(sum, m)); p += abs(dark * 20 - n * n * 10) // (n * n) * 10
    return p


def matrix(text):
    ver, words = _codewords(text.encode("utf-8"))
    return min((_matrix(ver, words, k) for k in range(8)), key=_penalty)


def svg(text, px=4, label="QR code"):
    """An SVG of the QR code, black on white with the standard quiet zone (so it scans in dark mode too)."""
    from html import escape
    m = matrix(text); n = len(m); q = 4; size = (n + 2 * q) * px
    path = "".join(f"M{(x + q) * px},{(y + q) * px}h{px}v{px}h-{px}z" for y in range(n) for x in range(n) if m[y][x])
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" width="{size}" height="{size}" role="img" aria-label="{escape(label)}" class="qr" shape-rendering="crispEdges">'
            f'<rect width="{size}" height="{size}" fill="#fff"/><path fill="#000" d="{path}"/></svg>')
