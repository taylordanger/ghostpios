"""A small QR code maker: bytes in, a square of True/False out.

Byte mode, error correction M, versions 1 to 10 (up to 213 bytes), which is
plenty for a Wi-Fi password or a web address.
"""

# version -> (data codewords, ec codewords per block, [(blocks, data per block), ...])  for level M
BLOCKS = {1: (16, 10, [(1, 16)]), 2: (28, 16, [(1, 28)]), 3: (44, 26, [(1, 44)]), 4: (64, 18, [(2, 32)]),
          5: (86, 24, [(2, 43)]), 6: (108, 16, [(4, 27)]), 7: (124, 18, [(4, 31)]),
          8: (154, 22, [(2, 38), (2, 39)]), 9: (182, 22, [(3, 36), (2, 37)]), 10: (216, 26, [(4, 43), (1, 44)])}
ALIGN = {1: (), 2: (6, 18), 3: (6, 22), 4: (6, 26), 5: (6, 30), 6: (6, 34), 7: (6, 22, 38), 8: (6, 24, 42),
         9: (6, 26, 46), 10: (6, 28, 50)}

_exp, _log = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    _exp[_i], _log[_x] = _x, _i
    _x = (_x << 1) ^ (0x11D if _x & 0x80 else 0)
for _i in range(255, 512):
    _exp[_i] = _exp[_i - 255]


def _mul(a, b):
    return _exp[_log[a] + _log[b]] if a and b else 0


def _ec(data, n):
    gen = [1]
    for i in range(n):
        nxt = [0] * (len(gen) + 1)
        for j, g in enumerate(gen):
            nxt[j] ^= g
            nxt[j + 1] ^= _mul(g, _exp[i])
        gen = nxt
    rem = list(data) + [0] * n
    for i in range(len(data)):
        k = rem[i]
        if k:
            for j, g in enumerate(gen):
                rem[i + j] ^= _mul(g, k)
    return rem[-n:]


def _bch(value, poly, bits):
    v = value << bits
    for i in range(value.bit_length() + bits, bits, -1):
        if v >> (i - 1) & 1:
            v ^= poly << (i - 1 - bits)
    return (value << bits) | v


MASKS = (lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0,
         lambda r, c: (r + c) % 3 == 0, lambda r, c: (r // 2 + c // 3) % 2 == 0,
         lambda r, c: r * c % 2 + r * c % 3 == 0, lambda r, c: (r * c % 2 + r * c % 3) % 2 == 0,
         lambda r, c: ((r + c) % 2 + r * c % 3) % 2 == 0)


def _penalty(m):
    n = len(m)
    score = 0
    for grid in (m, [list(r) for r in zip(*m)]):
        for row in grid:
            run = 1
            for a, b in zip(row, row[1:] + [None]):
                if a == b:
                    run += 1
                else:
                    score += run - 2 if run >= 5 else 0
                    run = 1
            bits = "".join("1" if v else "0" for v in row)
            score += 40 * (bits.count("10111010000") + bits.count("00001011101"))
    for r in range(n - 1):
        for c in range(n - 1):
            if m[r][c] == m[r][c + 1] == m[r + 1][c] == m[r + 1][c + 1]:
                score += 3
    dark = sum(map(sum, m)) * 100 // (n * n)
    return score + 10 * (abs(dark - 50) // 5)


def make(data):
    """Rows of booleans (True is dark), without the quiet zone."""
    if isinstance(data, str):
        data = data.encode()
    for ver, (cap, ecn, groups) in BLOCKS.items():
        lenbits = 8 if ver < 10 else 16
        if 4 + lenbits + 8 * len(data) <= cap * 8:
            break
    else:
        raise ValueError("too long for a QR code this size")
    bits = "0100" + format(len(data), f"0{lenbits}b") + "".join(format(b, "08b") for b in data)
    bits += "0" * min(4, cap * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    words = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    pad = (0xEC, 0x11)
    words += [pad[i % 2] for i in range(cap - len(words))]
    blocks, at = [], 0
    for count, size in groups:
        for _ in range(count):
            blocks.append(words[at:at + size])
            at += size
    ecs = [_ec(b, ecn) for b in blocks]
    out = [b[i] for i in range(max(map(len, blocks))) for b in blocks if i < len(b)]
    out += [e[i] for i in range(ecn) for e in ecs]
    stream = "".join(format(w, "08b") for w in out)

    n = 17 + 4 * ver
    base = [[None] * n for _ in range(n)]

    def finder(r0, c0):
        for r in range(-1, 8):
            for c in range(-1, 8):
                if 0 <= r0 + r < n and 0 <= c0 + c < n:
                    base[r0 + r][c0 + c] = (0 <= r <= 6 and 0 <= c <= 6
                                            and (r in (0, 6) or c in (0, 6) or (2 <= r <= 4 and 2 <= c <= 4)))
    finder(0, 0)
    finder(0, n - 7)
    finder(n - 7, 0)
    for r in ALIGN[ver]:
        for c in ALIGN[ver]:
            if base[r][c] is None:
                for dr in range(-2, 3):
                    for dc in range(-2, 3):
                        base[r + dr][c + dc] = max(abs(dr), abs(dc)) != 1
    for i in range(8, n - 8):
        if base[6][i] is None:
            base[6][i] = i % 2 == 0
        if base[i][6] is None:
            base[i][6] = i % 2 == 0
    fmt = [(8, i) for i in (0, 1, 2, 3, 4, 5, 7, 8)] + [(i, 8) for i in (7, 5, 4, 3, 2, 1, 0)]
    fmt2 = [(n - 1 - i, 8) for i in range(7)] + [(8, n - 8 + i) for i in range(8)]
    for r, c in fmt + fmt2 + [(n - 8, 8)]:
        base[r][c] = False
    base[n - 8][8] = True
    if ver >= 7:
        v = _bch(ver, 0x1F25, 12)
        for i in range(18):
            bit = bool(v >> i & 1)
            base[i // 3][n - 11 + i % 3] = bit
            base[n - 11 + i % 3][i // 3] = bit

    spots, up, c = [], True, n - 1
    while c > 0:
        if c == 6:
            c -= 1
        for r in (range(n - 1, -1, -1) if up else range(n)):
            for cc in (c, c - 1):
                if base[r][cc] is None:
                    spots.append((r, cc))
        up = not up
        c -= 2
    best = None
    for k, mask in enumerate(MASKS):
        m = [[bool(v) for v in row] for row in base]
        for i, (r, cc) in enumerate(spots):
            m[r][cc] = (i < len(stream) and stream[i] == "1") != mask(r, cc)
        f = _bch(k, 0x537, 10) ^ 0x5412                    # level M is 00
        for i, ((r1, c1), (r2, c2)) in enumerate(zip(fmt, fmt2)):
            m[r1][c1] = m[r2][c2] = bool(f >> (14 - i) & 1)
        p = _penalty(m)
        if best is None or p < best[0]:
            best = (p, m)
    return best[1]


def draw(d, box, data, ink=0, paper=1):
    """The biggest crisp code that fits in the box, with its quiet zone. Returns its box."""
    m = make(data)
    x0, y0, x1, y1 = box
    n = len(m) + 8
    s = max(1, min(x1 - x0, y1 - y0) // n)
    side = s * n
    x, y = x0 + (x1 - x0 - side) // 2, y0 + (y1 - y0 - side) // 2
    d.rectangle([x, y, x + side - 1, y + side - 1], fill=paper)
    for r, row in enumerate(m):
        for c, v in enumerate(row):
            if v:
                xx, yy = x + (c + 4) * s, y + (r + 4) * s
                d.rectangle([xx, yy, xx + s - 1, yy + s - 1], fill=ink)
    return x, y, x + side, y + side
