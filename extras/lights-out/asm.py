"""An assembler for the Game Boy's processor, just big enough for lights-out.asm.

Labels end in a colon, `name = value` names a number, numbers are $ff, %1010 or
255, and lo() and hi() take a word apart. `org`, `db`, `dw` and `ds` do what
they usually do, and `text "..."` writes letters as tiles.
"""

import re

R = ["b", "c", "d", "e", "h", "l", "(hl)", "a"]
CC = ["nz", "z", "nc", "c"]
ALU = ["add a,", "adc a,", "sub ", "sbc a,", "and ", "xor ", "or ", "cp "]


def _table():
    """{"ld b,n": (bytes, what follows)} where n is a byte, w a word and e a jump."""
    t = {}
    for i, name in enumerate(("nop", "ld (w),sp", "stop", "jr e", *(f"jr {c},e" for c in CC))):
        t[name] = [i * 8]
    for i, rp in enumerate(("bc", "de", "hl", "sp")):
        t[f"ld {rp},w"], t[f"add hl,{rp}"], t[f"inc {rp}"], t[f"dec {rp}"] = [1 + i * 16], [9 + i * 16], [3 + i * 16], [11 + i * 16]
    for i, at in enumerate(("(bc)", "(de)", "(hl+)", "(hl-)")):
        t[f"ld {at},a"], t[f"ld a,{at}"] = [2 + i * 16], [10 + i * 16]
    for i, r in enumerate(R):
        t[f"inc {r}"], t[f"dec {r}"], t[f"ld {r},n"] = [4 + i * 8], [5 + i * 8], [6 + i * 8]
        for j, s in enumerate(R):
            t[f"ld {r},{s}"] = [0x40 + i * 8 + j]
        for j, op in enumerate(ALU):
            t[op + r] = [0x80 + j * 8 + i]
        for j, op in enumerate(("rlc", "rrc", "rl", "rr", "sla", "sra", "swap", "srl")):
            t[f"{op} {r}"] = [0xCB, j * 8 + i]
        for j, op in enumerate(("bit", "res", "set")):
            for n in range(8):
                t[f"{op} {n},{r}"] = [0xCB, 0x40 + j * 64 + n * 8 + i]
    for i, name in enumerate(("rlca", "rrca", "rla", "rra", "daa", "cpl", "scf", "ccf")):
        t[name] = [7 + i * 8]
    for i, c in enumerate(CC):
        t[f"ret {c}"], t[f"jp {c},w"], t[f"call {c},w"] = [0xC0 + i * 8], [0xC2 + i * 8], [0xC4 + i * 8]
    for i, rp in enumerate(("bc", "de", "hl", "af")):
        t[f"pop {rp}"], t[f"push {rp}"] = [0xC1 + i * 16], [0xC5 + i * 16]
    for j, op in enumerate(ALU):
        t[op + "n"] = [0xC6 + j * 8]
    t.update({"halt": [0x76], "ldh (n),a": [0xE0], "ldh a,(n)": [0xF0], "ldh (c),a": [0xE2], "ldh a,(c)": [0xF2], "ld (w),a": [0xEA],
              "ld a,(w)": [0xFA], "ret": [0xC9], "reti": [0xD9], "jp hl": [0xE9], "ld sp,hl": [0xF9], "jp w": [0xC3], "call w": [0xCD],
              "di": [0xF3], "ei": [0xFB]})
    return t


TABLE = _table()
WORDS = {w for k in TABLE for w in re.split(r"[ ,()+-]", k) if w and not w.isdigit()} - {"n", "w"}


def assemble(source, size=0x8000, names=None, letters=None):
    """The bytes, and {label: address}."""
    names = dict(names or {}, lo=lambda v: v & 255, hi=lambda v: v >> 8 & 255)
    lines = []
    for n, raw in enumerate(source.splitlines(), 1):
        ln = re.sub(r"\s+", " ", raw.split(";")[0]).strip() if '"' not in raw else raw.strip()
        while m := re.match(r"([a-z_][\w]*):\s*", ln):
            lines.append((n, "label", m[1]))
            ln = ln[m.end():]
        if ln:
            lines.append((n, "line", ln))
    rom = bytearray(size)

    def value(text, final):
        text = re.sub(r"%([01]+)\b", lambda m: str(int(m[1], 2)), re.sub(r"\$([0-9a-fA-F]+)", lambda m: str(int(m[1], 16)), text))
        try:
            return int(eval(text, {"__builtins__": {}}, names))  # noqa: S307  our own source
        except NameError:
            if final:
                raise
            return 0

    def match(ln):
        """(the opcode's bytes, "n" | "w" | "e" | "", the operand's words) for a line."""
        op, _, rest = ln.partition(" ")
        parts = [p.strip() for p in rest.split(",")] if rest else []
        key = op + (" " + ",".join(parts) if parts else "")
        if key in TABLE:
            return TABLE[key], "", ""
        for i, p in enumerate(parts):
            if p in WORDS:
                continue
            inside = p.startswith("(") and p.endswith(")")
            for kind in "nwe":
                key = op + " " + ",".join([*parts[:i], f"({kind})" if inside else kind, *parts[i + 1:]])
                if key in TABLE:
                    return TABLE[key], kind, p[1:-1] if inside else p
        raise SyntaxError(ln)
    for final in (False, True):
        at = 0
        for n, what, ln in lines:
            try:
                if what == "label":
                    names[ln] = at
                    continue
                if m := re.match(r"([a-z_]\w*) = (.+)", ln):
                    names[m[1]] = value(m[2], final)
                    continue
                op, _, rest = ln.partition(" ")
                if op == "org":
                    at = value(rest, True)
                    continue
                if op == "ds":
                    at += value(rest, True)
                    continue
                if op == "text":
                    out = [letters[c] for c in re.match(r'\s*"(.*)"', rest)[1]]
                elif op == "db":
                    out = [value(v, final) & 255 for v in rest.split(",")]
                elif op == "dw":
                    out = [b for v in rest.split(",") for b in (value(v, final) & 255, value(v, final) >> 8 & 255)]
                else:
                    code, kind, arg = match(ln)
                    v = value(arg, final) if kind else 0
                    if kind == "e":
                        v -= at + 2
                        if final and not -128 <= v <= 127:
                            raise ValueError(f"{arg} is too far to jump")
                    out = [*code, *([] if not kind else [v & 255] if kind in "ne" else [v & 255, v >> 8 & 255])]
                if final:
                    if any(rom[at:at + len(out)]):
                        raise ValueError(f"there's already something at {at:04x}")
                    rom[at:at + len(out)] = bytes(out)
                at += len(out)
            except Exception as exc:
                raise SystemExit(f"line {n}: {ln}\n    {type(exc).__name__}: {exc}") from exc
    return bytes(rom), {k: v for k, v in names.items() if isinstance(v, int)}
