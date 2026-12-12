"""The rules of Dead Air, all of them: the original five Echos, Midnight
Court's ordinances, seals, Contest and Appeal, The Night Ferry's abilities,
and the Signal variant twists.

Pure and deterministic: a duel is a dict-able state plus a seeded mulberry32,
so a game can be saved mid-duel, and the online club (server/src/engine.js,
the same rules in JavaScript) plays it out exactly the same way. Change one,
change the other; tests/test_club_engine.py plays both and compares.

Cards are given as a table {id: {"n": name, "a": attack, "h": health,
"e": echo, "o": ordinance, "s": seals, "x": ability}} (table_from_registry),
so the rules don't need the art. A deck is a list of [card id, print].

An action is {"kind": "strike" | "swap" | "contest" | "surface" | "proof" |
"wake" | "passage", "slot": reserve slot (swap), "appeal": bool (strike/swap),
"ability": a swap ability ("checkout", "crosspatch", "claim", "tacet",
"callout", "impress"), "claim": reserve slot (Claim Tag), "target": enemy
reserve slot (Callout) or fallen slot (Wake-up Call), "stamp": true (declare
the active card's impression), "prefer": reserve slot or None (who Apogee
brings in; applied by RivalDuel/Match before the action)}.
"""

ECHOES = ("Spark", "Shield", "Mend", "Recall", "Peek")
PRINT_KEYS = ("clear", "static", "broadcast", "misprint", "halftone", "negative", "ghost", "night")
SWAP_ABILITIES = ("checkout", "crosspatch", "claim", "tacet", "callout", "impress")
SUBSTITUTES = ("checkout", "crosspatch", "tacet")          # replace the departure Echo: one at a time
DECK_MAX = 5
MAX_MOVES = 200          # a live duel that goes this long ends: more HP standing wins
M32 = 0xFFFFFFFF


class Illegal(ValueError):
    pass


def table_from_registry(reg):
    return {c.id: {"n": c.name, "a": c.attack, "h": c.health, "e": c.echo, "o": c.ordinance, "s": c.seals,
                   "x": c.ability} for c in reg.cards.values()}


def validate_deck(deck, table):
    if not 1 <= len(deck) <= DECK_MAX:
        raise Illegal(f"A deck is 1 to {DECK_MAX} cards.")
    seen = set()
    for item in deck:
        cid, pr = int(item[0]), item[1]
        if cid not in table:
            raise Illegal(f"No card {cid}.")
        if pr not in PRINT_KEYS:
            raise Illegal(f"No print {pr!r}.")
        if cid in seen:
            raise Illegal("One copy of each card per deck.")
        seen.add(cid)
    return [[int(c), p] for c, p in deck]


class Rng:
    """mulberry32: small, fast, and the same in Python and JavaScript."""

    def __init__(self, seed):
        self.state = int(seed) & M32

    def next(self):
        self.state = a = (self.state + 0x6D2B79F5) & M32
        t = ((a ^ (a >> 15)) * (a | 1)) & M32
        t = ((t + (((t ^ (t >> 7)) * (t | 61)) & M32)) & M32) ^ t
        return (t ^ (t >> 14)) & M32

    def randrange(self, n):
        return self.next() % n


# -- one side of the table ------------------------------------------------------------------------------
class Side:
    FIELDS = ("active", "reserve", "fallen", "hp", "ink", "guard", "appeal", "last_echo", "interfered", "struck",
              "used", "bonus", "risen", "rest", "wanted", "impress", "prefer")

    def __init__(self, deck, table, state=None, bonus=0):
        self.T = table
        self.deck = [[int(c), p] for c, p in deck]
        self.bonus = int(bonus)                # Heat: extra max HP on every card (rivals only)
        n = len(self.deck)
        self.active = 0
        self.reserve = list(range(1, n))
        self.fallen = []
        self.hp = [self.max_hp(i) for i in range(n)]
        self.ink = [self.card(i)["s"] for i in range(n)]
        self.guard = False
        self.appeal = False
        self.last_echo = None
        self.interfered = [False] * n          # Static's one-off reduction, used
        self.struck = [False] * n              # Halftone's first-strike bonus, used
        self.used = [False] * n                # a set ability, used this duel
        self.risen = None                      # Proof: this slot's next Strike deals 1 more
        self.rest = None                       # Tacet: this slot's next Strike taken is 1 less
        self.wanted = [False] * n              # Callout: 1 damage when it steps in by choice
        self.impress = [None] * n              # Impress: an Echo this slot may declare when it leaves
        self.prefer = None                     # Apogee: who comes in if a Strike or Spark fells it
        if state:                              # a saved duel; fields it predates keep the fresh values
            for k in self.FIELDS:
                if k in state:
                    v = state[k]
                    setattr(self, k, list(v) if isinstance(v, list) else v)

    def state(self):
        out = {"deck": self.deck}
        out.update({k: getattr(self, k) for k in self.FIELDS})
        return out

    # what's in a slot
    def cid(self, i):
        return self.deck[i][0]

    def pr(self, i):
        return self.deck[i][1]

    def card(self, i):
        return self.T[self.deck[i][0]]

    def name(self, i):
        return self.card(i)["n"]

    def ability(self, i):
        return self.card(i).get("x", "")

    def max_hp(self, i):
        return self.card(i)["h"] + (1 if self.pr(i) == "broadcast" else 0) + self.bonus

    def echo(self, i):
        e = self.card(i)["e"]
        if self.pr(i) == "misprint":
            e = ECHOES[(ECHOES.index(e) + 1) % len(ECHOES)]
        return e

    def set_prefer(self, p):
        if p is not None and p not in self.reserve:
            raise Illegal("Apogee can only point at a reserve ally.")
        self.prefer = p

    def _leave(self, i):
        """Slot i leaves active play: its active-only marks go."""
        if self.risen == i:
            self.risen = None
        if self.rest == i:
            self.rest = None
        self.impress[i] = None

    def law(self):
        """The ordinance this side's active card enforces, if it has ink."""
        if self.active is not None and self.ink[self.active] > 0:
            return self.card(self.active)["o"] or None
        return None

    # taking a hit
    def hit(self, damage, enemy, ev, source="strike"):
        if self.guard:
            self.guard = False
            return "Guard absorbed the hit."
        i = self.active
        dmg = damage
        if source == "strike" and self.rest == i:                       # Rest: after Toll, before Ghostie
            dmg = max(0, dmg - 1)
            self.rest = None
        dmg = max(0, dmg - (1 if self.cid(i) == 0 else 0))             # Ghostie's thick glass
        if dmg > 0 and self.pr(i) == "static" and not self.interfered[i]:
            dmg -= 1
            self.interfered[i] = True
        self.hp[i] -= dmg
        if self.hp[i] > 0:
            return f"{self.name(i)} takes {dmg}."
        self.hp[i] = 0
        self.fallen.append(i)
        self._leave(i)
        apogee = (source in ("strike", "spark") and self.ability(i) == "apogee" and not self.used[i]
                  and self.prefer in self.reserve and self.reserve[0] != self.prefer)
        if apogee:
            self.reserve.remove(self.prefer)
            self.active = self.prefer
            self.used[i] = True
        else:
            self.active = self.reserve.pop(0) if self.reserve else None
        if self.active is not None:
            self.wanted[self.active] = False           # a forced entry shrugs off Wanted
        ev.append({"k": "ko", "cid": self.cid(i), "o": self.card(i)["o"]})
        text = f"{self.name(i)} falls."
        if apogee:
            text += f" Apogee: {self.name(self.active)} comes in."
        if self.active is not None:                    # last-card falls end the broadcast before any twist
            if self.pr(i) == "negative":
                text += " Afterimage: " + self._afterimage(i, enemy, ev)
            if self.pr(i) == "ghost" and enemy.active is not None:
                text += " Haunt! " + enemy.hit(1, self, ev, "haunt")
        return text

    def _afterimage(self, i, enemy, ev):
        e = self.echo(i)
        if e == "Spark":
            return enemy.hit(1, self, ev, "spark") if enemy.active is not None else "Spark."
        if e == "Shield":
            self.guard = True
            return "Guard up."
        if e == "Mend":
            a = self.active
            self.hp[a] = min(self.max_hp(a), self.hp[a] + 2)
            return f"{self.name(a)} mended."
        if e == "Recall":
            back = [f for f in self.fallen if f != i]
            if not back:
                return "Recall found no one."
            j = back[-1]
            self.fallen.remove(j)
            self.reserve.append(j)
            self.hp[j] = self.max_hp(j)
            return f"{self.name(j)} returns."
        self.appeal = True
        return "Appeal ready."


def _stamp(foe, ev, law):
    foe.ink[foe.active] -= 1
    ev.append({"k": "stamp", "law": law, "left": foe.ink[foe.active]})


def declared(me, slot, ability, stamp=False):
    """The Echo a swap out of me.active into `slot` declares (None: Tacet's silence)."""
    if ability == "tacet":
        return None
    if stamp:
        return me.impress[me.active]
    if ability == "checkout":
        return me.T[me.cid(me.fallen[-1])]["e"]
    if ability == "crosspatch":
        return me.card(slot)["e"]
    return me.echo(me.active)


def _alone(appeal, ability, stamp, what):
    if appeal or ability or stamp:
        raise Illegal(f"{what} stands alone.")


def act(me, foe, action, ev=None):
    """Resolve one action for `me`. Returns what happened, in words; appends
    what happened, as data, to `ev`."""
    ev = [] if ev is None else ev
    kind = action.get("kind")
    appeal = bool(action.get("appeal"))
    ability = action.get("ability") or None
    stamp = bool(action.get("stamp"))
    if me.active is None or foe.active is None:
        raise Illegal("The duel has ended.")
    law = foe.law()
    live = law
    a = me.active
    slot = None
    if kind == "contest":
        _alone(appeal, ability, stamp, "Contest")
        if not law:
            raise Illegal("Contest needs a live ordinance.")
        foe.ink[foe.active] -= 1
        left = foe.ink[foe.active]
        ev.append({"k": "contest", "law": law, "left": left})
        return f"Contest: {foe.name(foe.active)} loses a seal" + (f", and its {law} goes dark." if left == 0
                                                                    else f" ({left} left).")
    if kind == "surface":
        _alone(appeal, ability, stamp, "Surface")
        if me.ability(a) != "surface" or me.used[a] or me.hp[a] >= me.max_hp(a):
            raise Illegal("Surface needs a wounded Dream Aquarium card with its use left.")
        me.used[a] = True
        me.hp[a] += 1
        ev.append({"k": "surface", "cid": me.cid(a)})
        return f"{me.name(a)} surfaces: {me.hp[a]} HP."
    if kind == "proof":
        _alone(appeal, ability, stamp, "Proof")
        if me.ability(a) != "proof" or me.used[a]:
            raise Illegal("Proof needs a Phantom Bakery card with its use left.")
        me.used[a] = True
        me.risen = a
        ev.append({"k": "proof", "cid": me.cid(a)})
        return f"{me.name(a)} rises: its next Strike deals 1 more."
    if kind == "wake":
        _alone(appeal, ability, stamp, "Wake-up Call")
        t = action.get("target")
        if me.ability(a) != "wake" or me.used[a] or len(me.fallen) < 2 or t not in me.fallen[:-1]:
            raise Illegal("Wake-up Call needs two fallen allies, and an older one to move up.")
        me.used[a] = True
        me.fallen.remove(t)
        me.fallen.append(t)
        ev.append({"k": "wake", "cid": me.cid(t)})
        return f"Wake-up Call: {me.name(t)} is next to come back."
    if kind == "passage":
        _alone(appeal, ability, stamp, "Dawn Passage")
        if me.ability(a) != "passage" or me.used[a] or me.hp[a] < 2 or not me.reserve:
            raise Illegal("Dawn Passage needs a Necropolis card with 2+ HP, its use, and a reserve ally.")
        me.used[a] = True
        me.hp[a] -= 1
        n = me.reserve.pop(0)
        me.reserve.append(a)
        me.active = n
        me.guard = False
        me._leave(a)
        me.wanted[n] = False
        ev.append({"k": "passage", "cid": me.cid(a)})
        return f"Dawn Passage: {me.name(a)} pays 1 HP and trades places with {me.name(n)}."
    if kind == "swap":
        slot = action.get("slot")
        if slot not in me.reserve:
            raise Illegal("That card isn't in reserve.")
        if ability:
            if ability not in SWAP_ABILITIES or ability != me.ability(a) or me.used[a]:
                raise Illegal("That ability isn't available.")
            if ability == "checkout" and not me.fallen:
                raise Illegal("Check Out needs a fallen ally.")
            if ability == "claim":
                after = [r for r in me.reserve if r != slot] + [a]
                if action.get("claim") not in after or action.get("claim") == a:
                    raise Illegal("Claim Tag moves a reserve ally, not the card leaving.")
            if ability == "tacet" and appeal:
                raise Illegal("Tacet and an Appeal can't go together.")
            if ability == "callout":
                t = action.get("target")
                if t not in foe.reserve or foe.wanted[t]:
                    raise Illegal("Callout tags an enemy reserve card that isn't Wanted yet.")
            if ability == "impress" and me.impress[slot]:
                raise Illegal("That ally already carries an impression.")
        if stamp:
            if not me.impress[a]:
                raise Illegal("No impression to declare.")
            if ability in SUBSTITUTES:
                raise Illegal("One Echo substitution at a time.")
    elif kind == "strike":
        if ability or stamp:
            raise Illegal("Strikes don't take an ability.")
    else:
        raise Illegal("Strike, swap, contest, or a card's own action.")
    if appeal:
        if not me.appeal or not law:
            raise Illegal("Appeal needs a token and a live ordinance.")
        me.appeal = False
        law = None
    if kind == "strike":
        card = me.card(a)
        if me.pr(a) == "night":
            law = None                                   # Contempt
        dmg = card["a"] + (1 if me.pr(a) == "halftone" and not me.struck[a] else 0)
        if me.risen == a:                                # Proof: spent on declaring the Strike
            dmg += 1
            me.risen = None
        me.struck[a] = True
        target, guarded = foe.active, foe.guard
        capped = law == "Toll" and card["a"] >= 3 and not foe.guard
        if capped:
            _stamp(foe, ev, law)
            text = "Toll capped the strike. " + foe.hit(1, me, ev, "strike")
        else:
            text = foe.hit(dmg, me, ev, "strike")
        ev.append({"k": "strike", "cid": me.cid(a), "attack": card["a"], "printed_echo": card["e"],
                   "live": live, "appeal": appeal, "capped": capped, "guarded": guarded,
                   "target": foe.cid(target), "target_o": foe.card(target)["o"],
                   "ko": foe.active != target})
        return text
    # a swap
    old = a
    e = declared(me, slot, ability, stamp)
    if ability in ("checkout", "crosspatch", "tacet", "callout", "impress"):
        me.used[old] = True
    if ability == "impress":
        me.impress[slot] = me.T[me.cid(old)]["e"]       # made before the departure resolves
    if ability == "callout":
        foe.wanted[action["target"]] = True
    out = {"k": "echo", "echo": e, "live": live, "appeal": appeal, "incoming": me.cid(slot),
           "incoming_attack": me.card(slot)["a"], "resolved": False, "ability": ability}
    ev.append(out)
    intercepted = e is not None and law == "Precedent" and me.last_echo == e
    if e is not None:
        me.last_echo = e
    me.reserve.remove(slot)
    me.reserve.append(old)
    me.active = slot
    me.guard = False
    me._leave(old)
    lead = f"{me.name(old)} out, {me.name(slot)} in. "
    if ability == "checkout":
        lead += f"Check Out: declares {e}. "
    elif ability == "crosspatch":
        lead += f"Crosspatch: declares {e}. "
    elif ability == "claim":
        c = action["claim"]
        if me.reserve[0] != c:
            me.reserve.remove(c)
            me.reserve.insert(0, c)
            me.used[old] = True
            lead += f"Claim Tag: {me.name(c)} is next. "
    elif ability == "callout":
        lead += f"Callout: {foe.name(action['target'])} is Wanted. "
    elif ability == "impress":
        lead += f"Impress: {me.name(slot)} carries {me.impress[slot]}. "
    if stamp:
        lead += f"Impression: declares {e}. "
    if ability == "tacet":
        me.rest = slot
        text = lead + f"Tacet: no Echo, and {me.name(slot)} rests."
    else:
        text = lead + _resolve(me, foe, slot, e, law, intercepted, ev, out)
    return text + _wanted(me, foe, slot, ev)


def _resolve(me, foe, slot, e, law, intercepted, ev, out):
    if intercepted:
        _stamp(foe, ev, law)
        return f"Precedent canceled the repeated {e}."
    if law == "Embargo" and e == "Mend" and me.hp[slot] < me.max_hp(slot):
        _stamp(foe, ev, law)
        return "Embargo canceled the heal."
    if law == "Redact" and e == "Spark" and not foe.guard:
        _stamp(foe, ev, law)
        return "Redact erased the Spark."
    if law == "Latch" and e == "Shield" and me.card(slot)["a"] >= 2:
        _stamp(foe, ev, law)
        return "Latch denied the Guard."
    out["resolved"] = True
    if e == "Recall":
        if not me.fallen:
            return "Recall found no one."
        i = me.fallen.pop()
        me.reserve.append(i)
        out["recalled"] = me.cid(i)
        if law == "Probate" and me.max_hp(i) > 1:
            _stamp(foe, ev, law)
            me.hp[i] = 1
            out["full"] = False
            return f"Probate: {me.name(i)} returns at 1 HP."
        me.hp[i] = me.max_hp(i)
        out["full"] = True
        out["multi"] = me.max_hp(i) > 1
        return f"Recall: {me.name(i)} returns to reserve."
    if e == "Shield":
        me.guard = True
        return "Shield: Guard up."
    if e == "Spark":
        return "Spark! " + foe.hit(1, me, ev, "spark")
    if e == "Mend":
        me.hp[slot] = min(me.max_hp(slot), me.hp[slot] + 2)
        return f"Mend: {me.name(slot)} at {me.hp[slot]}."
    me.appeal = True
    nxt = foe.name(foe.reserve[0]) if foe.reserve else "none"
    return f"Peek: Appeal ready. Their next reserve: {nxt}."


def _wanted(me, foe, slot, ev):
    """A Wanted card stepping in by choice takes 1, after the departing Echo."""
    if not me.wanted[slot]:
        return ""
    me.wanted[slot] = False
    if me.active != slot or foe.active is None:
        return ""
    return " Wanted! " + me.hit(1, foe, ev, "callout")


def legal(me, foe):
    """Every action `me` could take now."""
    if me.active is None or foe.active is None:
        return []
    law = foe.law()
    a = me.active
    ab = me.ability(a) if not me.used[a] else ""
    appeals = [False, True] if (law and me.appeal) else [False]
    out = [{"kind": "strike", "appeal": ap} for ap in appeals]
    for s in me.reserve:
        for ap in appeals:
            variants = [{}]
            if ab == "checkout" and me.fallen:
                variants.append({"ability": "checkout"})
            elif ab == "crosspatch":
                variants.append({"ability": "crosspatch"})
            elif ab == "claim":
                after = [r for r in me.reserve if r != s] + [a]
                for c in after[1:]:
                    if c != a:
                        variants.append({"ability": "claim", "claim": c})
            elif ab == "tacet" and not ap:
                variants.append({"ability": "tacet"})
            elif ab == "callout":
                for t in foe.reserve:
                    if not foe.wanted[t]:
                        variants.append({"ability": "callout", "target": t})
            elif ab == "impress" and not me.impress[s]:
                variants.append({"ability": "impress"})
            for v in variants:
                m = {"kind": "swap", "slot": s, "appeal": ap}
                m.update(v)
                out.append(m)
                if me.impress[a] and v.get("ability") not in SUBSTITUTES:
                    m2 = dict(m)
                    m2["stamp"] = True
                    out.append(m2)
    if law:
        out.append({"kind": "contest"})
    if ab == "surface" and me.hp[a] < me.max_hp(a):
        out.append({"kind": "surface"})
    if ab == "proof":
        out.append({"kind": "proof"})
    if ab == "wake" and len(me.fallen) >= 2:
        for t in me.fallen[:-1]:
            out.append({"kind": "wake", "target": t})
    if ab == "passage" and me.hp[a] >= 2 and me.reserve:
        out.append({"kind": "passage"})
    return out


def _norm(v):
    return None if v is None or v is False or v == "" else v


ACTION_KEYS = ("kind", "slot", "appeal", "ability", "claim", "target", "stamp")


def same_action(x, y):
    """The same move? (Missing, None, False and "" all count as unset; slot 0 is a slot.)"""
    return all(_norm(x.get(k)) == _norm(y.get(k)) for k in ACTION_KEYS)


def auto_prefer(side):
    """A rival's Apogee preference: its healthiest reserve ally."""
    a = side.active
    if a is None or side.ability(a) != "apogee" or side.used[a] or not side.reserve:
        return None
    best = side.reserve[0]
    for r in side.reserve:
        if side.hp[r] > side.hp[best]:
            best = r
    return best


# -- what the rivals do -----------------------------------------------------------------------------------
def _would_cancel(me, foe, slot, law, e=None):
    e = e or me.echo(me.active)
    if law == "Precedent" and me.last_echo == e:
        return True
    if law == "Embargo" and e == "Mend" and me.hp[slot] < me.max_hp(slot):
        return True
    if law == "Redact" and e == "Spark" and not foe.guard:
        return True
    if law == "Latch" and e == "Shield" and me.card(slot)["a"] >= 2:
        return True
    return False


def _strike_value(me, foe, law):
    a = me.active
    if foe.guard:
        return 40
    atk = me.card(a)["a"]
    dmg = atk + (1 if me.pr(a) == "halftone" and not me.struck[a] else 0) + (1 if me.risen == a else 0)
    if me.pr(a) == "night":
        law = None
    if law == "Toll" and atk >= 3:
        dmg = 1
    t = foe.active
    if foe.rest == t:
        dmg = max(0, dmg - 1)
    dmg = max(0, dmg - (1 if foe.cid(t) == 0 else 0))
    if dmg > 0 and foe.pr(t) == "static" and not foe.interfered[t]:
        dmg -= 1
    if dmg >= foe.hp[t]:
        return 320 + (0 if foe.reserve else 400)
    return 100 * dmg


def _rescue(me, foe, slot):
    a = me.active
    fa = foe.card(foe.active)["a"]
    return 120 if me.hp[a] <= fa < me.hp[slot] else 0     # get out of the way


def _swap_value(me, foe, slot, law, e):
    if _would_cancel(me, foe, slot, law, e):
        return 0
    t = foe.active
    v = 0
    if e == "Spark":
        v = 300 if foe.hp[t] <= 1 and not foe.guard else 110
    elif e == "Shield":
        v = 70 + 25 * foe.card(t)["a"]
    elif e == "Mend":
        v = 70 * min(2, me.max_hp(slot) - me.hp[slot])
    elif e == "Recall":
        v = 170 if me.fallen else 0
    elif e == "Peek":
        v = 20 if me.appeal else 80
    return v + _rescue(me, foe, slot)


def value(me, foe, action):
    """How good `action` looks to a rival, before the noise."""
    law = foe.law()
    k = action["kind"]
    ap = bool(action.get("appeal"))
    if k == "strike":
        return _strike_value(me, foe, None if ap else law) - (30 if ap else 0)
    if k == "swap":
        slot, ab = action["slot"], action.get("ability")
        if ab == "tacet":
            v = 40 + _rescue(me, foe, slot)
        else:
            e = declared(me, slot, ab, bool(action.get("stamp")))
            v = _swap_value(me, foe, slot, None if ap else law, e) - (30 if ap else 0)
        if ab in ("checkout", "crosspatch"):
            v -= 25                                       # a use spent
        elif ab == "claim":
            c = action["claim"]
            v += 40 if me.hp[c] > me.hp[slot] else -10
        elif ab == "callout":
            v += 30
        elif ab == "impress":
            v += 20
        if me.wanted[slot]:
            v -= 40
        return v
    if k == "surface":
        a = me.active
        fa = foe.card(foe.active)["a"]
        return 45 + (100 if me.hp[a] <= fa < me.hp[a] + 1 else 0)
    if k == "proof":
        return 20 if foe.guard else 70
    if k == "wake":
        return 30 if me.max_hp(action["target"]) > me.max_hp(me.fallen[-1]) else 5
    if k == "passage":
        return 15 + _rescue(me, foe, me.reserve[0])
    v = 170 if foe.ink[foe.active] == 1 else 60          # contest
    if foe.card(foe.active)["a"] >= me.hp[me.active]:
        v -= 80
    return v


def choose(me, foe, rng):
    """The rivals' choice: score every action, add a little noise, take the best."""
    best, pick = -1 << 30, {"kind": "strike", "appeal": False}
    for action in legal(me, foe):
        v = value(me, foe, action) + rng.randrange(61)
        if v > best:
            best, pick = v, action
    return pick


def choose_classic(me, foe, rng):
    """How June, Kit and Wren have always played: one time in four, swap in the next card."""
    if me.reserve and rng.randrange(4) == 0:
        return {"kind": "swap", "slot": me.reserve[0], "appeal": False}
    return {"kind": "strike", "appeal": False}


# -- The Sixth Light: rivals with one habit each ----------------------------------------------------------
# Each campaign duel names a tactic. A rival plays it when the card or effect it
# needs is on the table, and otherwise announces a plain Strike. (Offline only:
# the club's server never plays these, so the JS port doesn't carry them.)
def _swap_to(slot):
    return {"kind": "swap", "slot": slot, "appeal": False}


def _healthiest(side, slots):
    best = slots[0]
    for s in slots:
        if side.hp[s] > side.hp[best]:
            best = s
    return best


def tactic_lesson(me, foe, rng):
    """The Fare Gull: Strike, then once, when hurt, swap so the outgoing Echo shows."""
    a = me.active
    if me.reserve and me.last_echo is None and me.hp[a] < me.max_hp(a):
        return _swap_to(me.reserve[0])
    return {"kind": "strike", "appeal": False}


def tactic_recall(me, foe, rng):
    """If an ally has fallen, swap the Recall card out. Otherwise Strike."""
    if me.reserve and me.fallen and me.echo(me.active) == "Recall":
        return _swap_to(_healthiest(me, me.reserve))
    return {"kind": "strike", "appeal": False}


def tactic_shield(me, foe, rng):
    """Spend a guarded turn attacking; swap a fragile hitter in behind Shield."""
    if not me.guard and me.echo(me.active) == "Shield":
        frail = [s for s in me.reserve if me.card(s)["a"] >= 3 or (me.card(s)["a"] >= 2 and me.hp[s] <= 2)]
        if frail:
            return _swap_to(max(frail, key=lambda s: (me.card(s)["a"], -s)))
    return {"kind": "strike", "appeal": False}


def tactic_spark(me, foe, rng):
    """Swap a Spark card out when the target is down to 1 HP."""
    if me.reserve and me.echo(me.active) == "Spark" and foe.hp[foe.active] <= 1 and not foe.guard:
        return _swap_to(_healthiest(me, me.reserve))
    return {"kind": "strike", "appeal": False}


def tactic_mend(me, foe, rng):
    """Swap a Mend card out when a reserve ally would gain the full 2 HP."""
    if me.echo(me.active) == "Mend":
        hurt = [s for s in me.reserve if me.max_hp(s) - me.hp[s] >= 2]
        if hurt:
            return _swap_to(hurt[0])
    return {"kind": "strike", "appeal": False}


def tactic_peek(me, foe, rng):
    """Peek into a strong attacker; swap out of a knockout to someone who can take it."""
    if me.echo(me.active) == "Peek":
        strong = [s for s in me.reserve if me.card(s)["a"] >= 3]
        if strong:
            return _swap_to(strong[0])
    fa = foe.card(foe.active)["a"]
    if me.hp[me.active] <= fa:
        safe = [s for s in me.reserve if me.hp[s] > fa]
        if safe:
            return _swap_to(_healthiest(me, safe))
    return {"kind": "strike", "appeal": False}


POLICIES = {"smart": choose, "classic": choose_classic, "lesson": tactic_lesson, "announce": choose_classic,
            "recall": tactic_recall, "shield": tactic_shield, "spark": tactic_spark, "mend": tactic_mend,
            "peek": tactic_peek}

KIND_NAMES = {"swap": "Swap", "contest": "Contest", "surface": "Surface", "proof": "Proof", "wake": "Wake-up Call",
              "passage": "Dawn Passage"}
ABILITY_NAMES = {"checkout": "Check Out", "crosspatch": "Crosspatch", "claim": "Claim Tag", "tacet": "Tacet",
                 "callout": "Callout", "impress": "Impress"}


def describe(action):
    """A move in a few words, for the rival's announced intent."""
    s = KIND_NAMES.get(action["kind"], "Strike")
    if action.get("ability"):
        s += " + " + ABILITY_NAMES[action["ability"]]
    if action.get("stamp"):
        s += " + Impression"
    return s + (" on Appeal" if action.get("appeal") else "")


# -- a duel against a rival who says what they'll do ------------------------------------------------------
class RivalDuel:
    """You (side 0) against a rival (side 1). The rival's next action is chosen
    and shown before you move, and stays put while you look around. After your
    action, the rival does it, unless the card that announced it has fallen;
    an announced action that's no longer allowed becomes a plain Strike."""

    def __init__(self, player_deck, rival_deck, table, seed=1, policy="smart", state=None, rng=None, bonus=0):
        self.T = table
        self.events = []                    # what the last action did, as data
        self.mine = []                      # ...the part your own action did
        if state:
            self.player = Side(state["player"]["deck"], table, state["player"])
            self.enemy = Side(state["enemy"]["deck"], table, state["enemy"])
            self.rng = Rng(0)
            self.rng.state = state["rng"]
            for k in ("policy", "intent", "acting", "turn", "result", "forfeited", "last", "streak"):
                setattr(self, k, state[k])
            return
        self.player = Side(player_deck, table)
        self.enemy = Side(rival_deck, table, bonus=bonus)
        self.rng = rng or Rng(seed)
        self.policy = policy
        self.turn = 0
        self.result = None                  # None playing, True you won, False you lost
        self.forfeited = False
        self.last = "Ghostie takes 1 less damage per hit." if self.player.cid(0) == 0 else "The broadcast begins."
        self.streak = 0                     # Precedent-proof swaps in a row (an objective)
        self._telegraph()

    def state(self):
        return {"player": self.player.state(), "enemy": self.enemy.state(), "rng": getattr(self.rng, "state", 0),
                "policy": self.policy, "intent": self.intent, "acting": self.acting, "turn": self.turn,
                "result": self.result, "forfeited": self.forfeited, "last": self.last, "streak": self.streak}

    def _telegraph(self):
        self.intent = POLICIES[self.policy](self.enemy, self.player, self.rng)
        self.acting = self.enemy.active
        p = auto_prefer(self.enemy)
        if p is not None:
            self.enemy.prefer = p

    @property
    def over(self):
        return self.result is not None

    def intent_text(self):
        return describe(self.intent)

    def act(self, action):
        if self.over:
            raise Illegal("The duel is over.")
        if "prefer" in action:
            self.player.set_prefer(action["prefer"])
        ev = []
        text = act(self.player, self.enemy, action, ev)
        self.mine = list(ev)
        self._count_streak(action, ev)
        self.turn += 1
        if self.enemy.active is not None and self.player.active is not None and self.enemy.active == self.acting:
            move = self.intent
            if not any(same_action(move, x) for x in legal(self.enemy, self.player)):
                move = {"kind": "strike"}
            text += " Rival: " + act(self.enemy, self.player, move, ev)
        self.events = ev
        self.last = text
        self._settle()
        return text

    def _count_streak(self, action, ev):
        echo = [e for e in ev if e["k"] == "echo"]
        if (action["kind"] == "swap" and not action.get("appeal") and echo and echo[0]["resolved"]
                and echo[0]["live"] == "Precedent"):
            self.streak += 1
        else:
            self.streak = 0

    def _settle(self):
        if self.player.active is None or self.enemy.active is None:
            self.result = self.enemy.active is None
        else:
            self._telegraph()

    def forfeit(self):
        self.forfeited = True
        self.result = False


# -- a duel between two people, taking turns ---------------------------------------------------------------
class Match:
    """Two decks, alternating actions, side `first` (0 or 1) moving first."""

    def __init__(self, deck_a, deck_b, table, first=0, state=None):
        self.T = table
        if state:
            self.sides = [Side(s["deck"], table, s) for s in state["sides"]]
            for k in ("turn", "to_move", "result", "last", "moves"):
                setattr(self, k, state[k])
            return
        self.sides = [Side(deck_a, table), Side(deck_b, table)]
        self.turn = 0
        self.to_move = first
        self.result = None                  # None, or the winning side
        self.last = "The broadcast begins."
        self.moves = []

    def state(self):
        return {"sides": [s.state() for s in self.sides], "turn": self.turn, "to_move": self.to_move,
                "result": self.result, "last": self.last, "moves": self.moves}

    def act(self, side, action):
        if self.result is not None:
            raise Illegal("The duel is over.")
        if side != self.to_move:
            raise Illegal("Not your turn.")
        me, foe = self.sides[side], self.sides[1 - side]
        if "prefer" in action:
            me.set_prefer(action["prefer"])
        text = act(me, foe, action, [])
        self.moves.append([side, action])
        self.turn += 1
        self.last = text
        if foe.active is None:
            self.result = side
        elif me.active is None:
            self.result = 1 - side
        elif self.turn >= MAX_MOVES:
            hp = [sum(s.hp[i] for i in [s.active] + s.reserve) for s in self.sides]
            self.result = 0 if hp[0] > hp[1] else 1 if hp[1] > hp[0] else 1 - self.moves[0][0]
            self.last = text + f" The broadcast runs out after {MAX_MOVES} moves: more HP standing wins."
        else:
            self.to_move = 1 - side
        return text

    def forfeit(self, side):
        if self.result is None:
            self.result = 1 - side
            self.last = "Forfeit."
