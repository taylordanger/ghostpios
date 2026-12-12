"""Signal variants: every card comes in eight prints. Clear is the card as
drawn; the rarer ones look different on the panel and each bends the rules a
little (the engine applies the twists; the online club knows them too).

222 cards x 8 prints = 1,776 to collect, and every new pack multiplies in.
"""

import random

from PIL import Image, ImageChops, ImageFilter

from . import cards

# key, name, weight out of 1000 in a pack, twist
PRINTS = [
    ("clear", "Clear", 700, ""),
    ("static", "Static", 100, "Interference: the first damage it takes each duel is 1 less."),
    ("broadcast", "Broadcast", 80, "Boosted: +1 max HP."),
    ("misprint", "Misprint", 45, "Wrong channel: its Echo is the next one on the dial."),
    ("halftone", "Halftone", 45, "Overcharge: its first Strike each duel deals 1 more."),
    ("negative", "Negative", 15, "Afterimage: when it falls, its Echo goes off anyway."),
    ("ghost", "Ghost", 12, "Haunt: when it falls, the enemy's active card takes 1 damage."),
    ("night", "Night Print", 3, "Contempt: its Strikes ignore the opposing ordinance."),
]
KEYS = [p[0] for p in PRINTS]
NAME = {p[0]: p[1] for p in PRINTS}
TWIST = {p[0]: p[3] for p in PRINTS}
WEIGHT = {p[0]: p[2] for p in PRINTS}
RARITY = {"clear": "common", "static": "uncommon", "broadcast": "uncommon", "misprint": "rare",
          "halftone": "rare", "negative": "very rare", "ghost": "very rare", "night": "legendary"}


def roll(rng, floor=None):
    """A print, by weight. `floor` makes Clear impossible (a guaranteed rare slot)."""
    keys = KEYS[1:] if floor else KEYS
    total = sum(WEIGHT[k] for k in keys)
    n = rng.randrange(total)
    for k in keys:
        n -= WEIGHT[k]
        if n < 0:
            return k
    return keys[-1]


def echo(card, print_key):
    """The Echo this print of `card` actually has."""
    e = card.echo
    if print_key == "misprint":
        return cards.ECHOES[(cards.ECHOES.index(e) + 1) % len(cards.ECHOES)]
    return e


def max_hp(card, print_key):
    return card.health + (1 if print_key == "broadcast" else 0)


# -- how they look -------------------------------------------------------------------------------------
_cache = {}


def _ink(img):
    """Mask (mode 1) where the art has ink."""
    return ImageChops.invert(img.convert("L")).point(lambda v: 255 if v > 127 else 0).convert("1")


def render(cid, print_key="clear", size=96):
    key = (cid, print_key, size)
    if key in _cache:
        return _cache[key]
    base = cards.art(cid, 96)
    if base is None:
        return None
    img = _effect(base, print_key, cid)
    if size != 96:
        img = img.resize((size, size), Image.NEAREST)
    _cache[key] = img
    return img


def _effect(base, p, cid):
    rng = random.Random(cid * 7919 + KEYS.index(p) if p in KEYS else 0)
    w, h = base.size
    if p == "static":
        img = base.copy()
        px = img.load()
        for _ in range(3):                                          # torn scanlines
            y0, n, dx = rng.randrange(h - 6), rng.randrange(2, 5), rng.choice((-3, -2, 2, 3))
            band = base.crop((0, y0, w, y0 + n))
            img.paste(1, (0, y0, w, y0 + n))
            img.paste(band, (dx, y0))
        for _ in range(w * h // 18):                                # snow
            x, y = rng.randrange(w), rng.randrange(h)
            px[x, y] = 0 if px[x, y] else 1
        return img
    if p == "broadcast":
        img = base.copy()
        px = img.load()
        for y in range(1, h, 4):                                    # a CRT's lines, on the paper only
            for x in range(0, w, 2):
                if px[x, y]:
                    px[x, y] = 0
        img.paste(0, (0, 0, w, 1))
        img.paste(0, (0, h - 1, w, h))
        return img
    if p == "misprint":
        flipped = base.transpose(Image.FLIP_LEFT_RIGHT)
        ghost = ImageChops.offset(flipped, 3, 2)
        return ImageChops.logical_and(flipped, ghost)                # double-struck, back to front
    if p == "halftone":
        img = base.copy()
        px = img.load()
        for y in range(h):
            for x in range(w):
                if px[x, y] and y % 2 == 0 and (x + y) % 4 == 0:   # a fine screen of dots
                    px[x, y] = 0
        for i in range(0, w, 2):                                    # foil edge
            px[i, 0] = px[i, h - 1] = 0
        for j in range(0, h, 2):
            px[0, j] = px[w - 1, j] = 0
        return img
    if p == "negative":
        return ImageChops.invert(base.convert("L")).convert("1")
    if p in ("ghost", "night"):
        ink = _ink(base)                                            # 1 where there's ink
        grown = ink.convert("L").filter(ImageFilter.MaxFilter(3)).point(lambda v: 255 if v else 0)
        edge = ImageChops.subtract(grown, ink.convert("L")).convert("1")     # just outside the ink
        if p == "ghost":
            img = Image.new("1", (w, h), 1)
            px, ip = img.load(), ink.load()
            for y in range(h):
                for x in range(w):
                    if ip[x, y] and (x + y) % 2 == 0:
                        px[x, y] = 0
            img.paste(0, mask=edge)
            return img
        img = Image.new("1", (w, h), 0)                             # chalk lines on a night sky
        img.paste(1, mask=edge)
        px = img.load()
        for _ in range(14):
            x, y = rng.randrange(w), rng.randrange(h)
            if not px[x, y]:
                px[x, y] = 1
        return img
    return base
