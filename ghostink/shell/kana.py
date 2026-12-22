"""A handful of 8x8 katakana, placed by hand, for neon signs and title bars.

  ゴースト ghost   シグナル signal   デンパ radio waves   ナビ navi   チズ map   カンカク senses
"""

GLYPHS = {
    "ゴ": ["     X X", "XXXXX X ", "    X   ", "    X   ", "    X   ", "    X   ", "XXXXX   ", "    X   "],
    "ー": ["        ", "        ", "        ", "XXXXXXX ", "        ", "        ", "        ", "        "],
    "|": ["   X    ", "   X    ", "   X    ", "   X    ", "   X    ", "   X    ", "   X    ", "        "],
    "ス": ["XXXXXX  ", "     X  ", "     X  ", "    X   ", "   XX   ", "  X  X  ", " X    X ", "X     X "],
    "ト": ["  X     ", "  X     ", "  X     ", "  XXX   ", "  X  XX ", "  X     ", "  X     ", "  X     "],
    "シ": ["XX      ", "  X   X ", "XX    X ", "  X  X  ", "     X  ", "    X   ", "  XX    ", "XX      "],
    "グ": ["  X  X X", " XXXXX X", " X   X  ", "X    X  ", "    X   ", "    X   ", "   X    ", " XX     "],
    "ナ": ["   X    ", "   X    ", "XXXXXXX ", "   X    ", "   X    ", "   X    ", "  X     ", "XX      "],
    "ル": ["  X X   ", "  X X   ", "  X X   ", "  X X   ", "  X X  X", "  X X X ", " X  XX  ", "X   X   "],
    "デ": [" XXXX X ", "     X X", "XXXXXXX ", "   X    ", "   X    ", "   X    ", "  X     ", "XX      "],
    "ン": ["XX    X ", "  X   X ", "      X ", "     X  ", "     X  ", "    X   ", "  XX    ", "XX      "],
    "パ": ["      X ", "  X  X X", "  X X X ", "  X  X  ", " X   X  ", " X    X ", "X     X ", "        "],
    "ビ": ["X   X X ", "X    X X", "X  XX   ", "XXX     ", "X       ", "X       ", "XXXXXX  ", "        "],
    "カ": ["  X     ", "XXXXXX  ", "  X  X  ", "  X  X  ", "  X  X  ", " X   X  ", " X  X   ", "X  XX   "],
    "ク": ["  X     ", " XXXXX  ", " X   X  ", "X    X  ", "    X   ", "    X   ", "   X    ", " XX     "],
    "チ": ["   XXX  ", "XXX     ", "  X     ", "XXXXXXX ", "   X    ", "   X    ", "  X     ", "XX      "],
    "ズ": ["XXXXX X ", "    X  X", "    X   ", "   X    ", "  XX    ", " X  X   ", "X    X  ", "        "],
}


def draw(d, x, y, text, fill, vertical=False):
    """Text in the hand-set kana. Returns where it stopped."""
    for ch in text:
        for r, row in enumerate(GLYPHS.get("|" if vertical and ch == "ー" else ch, ())):
            for c, v in enumerate(row):
                if v == "X":
                    d.point((x + c, y + r), fill=fill)
        if vertical:
            y += 9
        else:
            x += 9
    return y if vertical else x


def sign(d, x, y, text, ink, paper, inverse=False):
    """A vertical neon sign, top left at (x, y). Returns its size."""
    w, h = 13, 9 * len(text) + 5
    a, b = (paper, ink) if inverse else (ink, paper)
    d.rectangle([x, y, x + w, y + h], fill=a)
    d.rectangle([x + 1, y + 1, x + w - 1, y + h - 1], outline=b)
    draw(d, x + 3, y + 4, text, b, vertical=True)
    return w, h
