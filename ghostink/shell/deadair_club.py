"""The Dead Air club, on the panel: join, the ladder, your ghost deck, ghost
duels, live duels (find someone, or challenge by name), and trades.

Every call to the club runs in the background (DeadAirApp.bg); the screen
says it's tuning in until the answer comes. Duels reuse the offline duel
screens through RemoteSession, which looks like an offline Session but asks
the club to decide each move.
"""

import time

from ..club import cards as C
from ..club import engine as E
from ..club import prints as P
from .deadair import LINE, CardScreen, DuelScreen, GroupsScreen, Screen, _wrap, card_art
from .gfx import B, CELL_W, F12, F12B, bold_text
from .widgets import LineInput

POLL_S = 5            # how often to ask for the other player's move
_UNSET = object()
CLUB_WIN_SIGNAL = 40


def _table():
    return E.table_from_registry(C.registry())


def _card_label(c):
    cid, pr = c
    reg = C.registry()
    name = reg[cid].name if cid in reg else f"card #{cid}"
    return name + ("" if pr == "clear" else f" ({P.NAME.get(pr, pr)})")


class RemoteSession:
    """A duel the club decides. Looks like deadair.Session to the duel screens."""

    online = True
    rival = None
    objective_done = False

    def __init__(self, app, view):
        self.app = app
        self.club = app.club()
        self.pending = False
        self._polled = 0.0
        self._paid = False
        self._prefer = _UNSET          # an Apogee choice to send with the next move
        self.apply(view)

    def apply(self, v):
        T = _table()
        self.v = v
        self._me = E.Side(v["me"]["deck"], T, v["me"])
        self._foe = E.Side(v["foe"]["deck"], T, v["foe"])

    me = property(lambda self: self._me)
    foe = property(lambda self: self._foe)
    last = property(lambda self: self.v.get("last", ""))
    over = property(lambda self: bool(self.v.get("over")))
    won = property(lambda self: bool(self.v.get("won")))
    busy = property(lambda self: self.pending)

    @property
    def my_turn(self):
        return bool(self.v.get("my_turn")) and not self.over

    @property
    def result_note(self):
        ch = self.v.get("change")
        return f"Rating {ch:+d}." if isinstance(ch, int) else ""

    def intent(self):
        return self.v.get("intent_text") or None

    @property
    def prefer(self):
        return self._me.prefer if self._prefer is _UNSET else self._prefer

    def set_prefer(self, p):
        if p is None or p in self._me.reserve:
            self._prefer = p

    def foe_name(self):
        return self.v.get("foe_name", "them")

    def _done(self, res, exc):
        self.pending = False
        if exc is not None:
            self.app.shell.say([str(exc)[:60]], 6)
        elif res:
            self.apply(res)

    def act(self, action):
        if self.pending:
            return
        self.pending = True
        if self._prefer is not _UNSET:
            p = self._prefer
            action = dict(action, prefer=p if p is None or p in self._me.reserve else None)
        mid, turn = self.v["id"], self.v["turn"]
        self.app.bg(self.club.act, self._done, mid, turn, action)

    def poll(self, now):
        if self.pending or self.over or self.my_turn:
            return False
        if now - self._polled >= POLL_S:
            self._polled = now
            self.pending = True
            self.app.bg(self.club.match, self._done, self.v["id"])
        return False

    def forfeit(self):
        self.pending = True
        self.app.bg(self.club.forfeit, self._done, self.v["id"])

    def save(self):
        pass

    def finish(self):
        if self.won and not self._paid:
            self._paid = True
            sig = self.app.col.earn("club", CLUB_WIN_SIGNAL)
            self.app.col.note(f"Beat {self.foe_name()} at the club." + (f" +{sig} Signal." if sig else ""))
            self.app.col.save()
            return sig, None, False
        return None


def open_duel(app, view):
    s = RemoteSession(app, view)
    app.push(DuelScreen(app, s))


# ============================================================================================================
class ClubScreen(Screen):
    title = "The Club"
    kind = "club"

    def __init__(self, app):
        super().__init__(app)
        self.info = None
        self.news = []
        self.error = ""
        self.loading = False
        self.refresh()

    def joined(self):
        club = self.app.club()
        return club is not None and bool(club.token)

    def refresh(self):
        club = self.app.club()
        if club is None or not club.token:
            return
        self.loading = True
        self.app.bg(club.me, self._got_me)

    def _got_me(self, res, exc):
        self.loading = False
        if exc is not None:
            self.error = str(exc)
            return
        self.error = ""
        self.info = res
        items = res.get("inbox") or []
        if items:
            self.app.bg(self.app.club().claim, self._claimed, [i["id"] for i in items])

    def _claimed(self, res, exc):
        if exc is not None:
            return
        col = self.app.col
        for item in res.get("claimed", []):
            if item.get("card"):
                cid, pr = item["card"]
                col.add(cid, pr, "the club", save=False)
            col.note(item["text"])
            self.news.insert(0, item["text"])
        col.save()
        if res.get("claimed"):
            self.app.shell.say(["The club had mail:", res["claimed"][0]["text"][:48]], 8)

    def options(self):
        club = self.app.club()
        if club is None:
            return ["back"]
        if not club.token:
            return ["join", "back"]
        opts = []
        info = self.info or {}
        for m in info.get("matches", []):
            opts.append(("resume", m["id"], m["kind"]))
        for inv in info.get("invites", []):
            opts.append(("accept", inv["id"], inv["from_name"]))
        opts += ["ghost", "live", "invite", "deck", "ladder", "trades", "refresh", "back"]
        return opts

    LABELS = {"join": "Join the club", "ghost": "Duel a ghost deck", "live": "Live duel: find someone",
              "invite": "Live duel: challenge by name", "deck": "Send my deck as my ghost", "ladder": "The ladder",
              "trades": "Trades", "refresh": "Check for news", "back": "Back"}

    def label(self, o):
        if isinstance(o, tuple):
            if o[0] == "resume":
                return f"Back to your {o[2]} duel"
            return f"Accept: {o[2]} wants a duel"
        return self.LABELS[o]

    def select(self, opt):
        a = self.app
        club = a.club()
        if opt == "back":
            return a.pop()
        if opt == "join":
            return a.push(JoinScreen(a, self))
        if self.loading or a.busy:
            return
        if isinstance(opt, tuple):
            kind, ident = opt[0], opt[1]
            self.loading = True
            if kind == "resume":
                a.bg(club.match, self._opened, ident)
            else:
                a.bg(club.accept, lambda r, e: self._opened(r and r.get("match"), e), ident)
            return
        if opt == "ghost":
            self.loading = True
            a.bg(club.ghost, self._opened)
        elif opt == "live":
            a.push(QueueScreen(a))
        elif opt == "invite":
            a.push(NameScreen(a, "CHALLENGE WHO?", self._challenge))
        elif opt == "deck":
            deck = a.col.deck()
            self.loading = True
            a.bg(club.send_deck, self._sent, deck)
        elif opt == "ladder":
            a.push(LadderScreen(a))
        elif opt == "trades":
            a.push(TradesScreen(a))
        elif opt == "refresh":
            self.refresh()

    def _opened(self, view, exc):
        self.loading = False
        if exc is not None:
            self.app.shell.say([str(exc)[:60]], 7)
            return
        if view:
            open_duel(self.app, view)

    def _sent(self, res, exc):
        self.loading = False
        if exc is not None:
            self.app.shell.say([str(exc)[:60]], 7)
        else:
            self.app.shell.say(["Your ghost deck", "is on the air."], 6)
            self.refresh()

    def _challenge(self, name):
        club = self.app.club()

        def done(res, exc):
            if exc is not None:
                self.app.shell.say([str(exc)[:60]], 7)
            else:
                self.app.push(QueueScreen(self.app, waiting_for=res.get("to", name)))
        self.app.bg(club.challenge, done, name)

    def tick(self, now):
        return False

    def lines(self):
        club = self.app.club()
        if club is None:
            return ["No club set.", "Add dead_air_club = https://... to ghostink.txt (see the README), then come "
                    "back."]
        if not club.token:
            return ["Join to get on the ladder, put your ghost deck on the air, duel people live, and trade.",
                    "Your name is all the club keeps about you."]
        if self.info is None:
            return [self.error or "Tuning in..."]
        i = self.info
        out = [f"{i['name']}: rating {i['rating']}, #{i['rank']} on the ladder.",
               f"Duels {i['wins']}-{i['losses']}. Your ghost: {i['ghost_wins']}-{i['ghost_losses']}"
               + ("" if i.get("deck") else " (not on the air)") + "."]
        if self.error:
            out.append(self.error)
        out += self.news[:3]
        return out

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), "THE CLUB")
        if self.loading or a.busy:
            d.text((x1, y0), "tuning in...", font=F12, fill=B, anchor="ra")
        cols = (x1 - x0) // CELL_W
        y = y0 + 16
        for ln in [w for t in self.lines() for w in _wrap(t, cols)][:5]:
            d.text((x0, y), ln, font=F12, fill=B)
            y += LINE
        opts = self.options()
        rows = max(1, (y1 - y - 4) // 16)
        start = max(0, min(self.sel, len(opts) - 1) - rows + 1)
        items = [(self.label(o), "", i) for i, o in enumerate(opts)][start:start + rows]
        a.menu(d, x0, y + 4, x0 + 250, items, focused, row=16)

    def compact(self):
        o = self.options()[self.sel]
        return None, [f"< {self.label(o)} >"] + self.lines()


class JoinScreen(Screen):
    title = "Join the club"
    kind = "join"

    def __init__(self, app, club_screen):
        super().__init__(app)
        self.club_screen = club_screen
        self.box = LineInput("YOUR CLUB NAME")
        self.error = ""
        self.working = False

    def options(self):
        return ["go"]

    def key(self, ev):
        if ev.name == "enter":
            self.select("go")
            return True
        if ev.name == "esc":
            return False
        return self.box.key(ev)

    def select(self, opt):
        name = self.box.text.strip()
        if not name or self.working:
            return
        from ..club import online
        url = online.club_url(getattr(self.app.shell, "cfg", None))
        club = online.Club(url)
        self.working = True

        def done(res, exc):
            self.working = False
            if exc is not None:
                self.error = str(exc)
                return
            self.app.col.data["club"] = {"url": url, "id": res["id"], "name": res["name"], "token": res["token"]}
            self.app.col.note(f"Joined the club as {res['name']}.")
            self.app.col.save()
            self.app.pop()
            self.club_screen.refresh()
        self.app.bg(club.join, done, name)

    def hint(self):
        return "type a name, enter  esc: back"

    def draw(self, img, d, box, focused, wide):
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), "JOIN THE CLUB")
        self.box.draw(d, (x0 + 4, y0 + 22, x1 - 4, 0), "3-16 characters")
        y = y0 + 64
        for ln in _wrap(self.error or ("Tuning in..." if self.working else
                                       "The name others see on the ladder. Letters, digits, spaces, dots, dashes."),
                        (x1 - x0) // CELL_W):
            d.text((x0, y), ln, font=F12, fill=B)
            y += LINE

    def compact(self):
        return None, ["Club name: " + self.box.text + "_", self.error or "Enter to join"]


class NameScreen(Screen):
    kind = "name"

    def __init__(self, app, label, done):
        super().__init__(app)
        self.title = label.title()
        self.box = LineInput(label)
        self.done = done

    def options(self):
        return ["go"]

    def key(self, ev):
        if ev.name == "enter":
            self.select("go")
            return True
        if ev.name == "esc":
            return False
        return self.box.key(ev)

    def select(self, opt):
        name = self.box.text.strip()
        if name:
            self.app.pop()
            self.done(name)

    def draw(self, img, d, box, focused, wide):
        x0, y0, x1, y1 = box
        self.box.draw(d, (x0 + 4, y0 + 8, x1 - 4, 0), "their club name")

    def compact(self):
        return None, [self.box.label + " " + self.box.text + "_"]


class QueueScreen(Screen):
    """Waiting for an opponent: someone from the live queue, or the one you challenged."""

    title = "Live duel"
    kind = "queue"

    def __init__(self, app, waiting_for=None):
        super().__init__(app)
        self.waiting_for = waiting_for
        self.started = time.monotonic()
        self.polled = 0.0
        self.status = "Tuning in..."
        self.pending = False
        club = app.club()
        if not waiting_for:
            self.pending = True
            app.bg(club.queue, self._got)

    def options(self):
        return ["cancel"]

    def select(self, opt):
        self.back()

    def back(self):
        club = self.app.club()
        if not self.waiting_for and club:
            self.app.bg(club.queue_leave, lambda r, e: None)
        self.app.pop()
        return True

    def _got(self, res, exc):
        self.pending = False
        if exc is not None:
            self.status = str(exc)
            return
        m = res.get("match")
        if m is None and res.get("matches"):                 # /me, after a challenge
            lives = [x for x in res["matches"] if x["kind"] == "live"]
            if lives:
                self.pending = True
                self.app.bg(self.app.club().match, self._opened, lives[0]["id"])
            return
        if m:
            self.app.pop()
            open_duel(self.app, m)
        else:
            self.status = ("Waiting for " + self.waiting_for) if self.waiting_for else "Waiting for someone..."

    def _opened(self, view, exc):
        self.pending = False
        if exc is None and view:
            self.app.pop()
            open_duel(self.app, view)

    def tick(self, now):
        if self.pending or now - self.polled < POLL_S:
            return False
        self.polled = now
        club = self.app.club()
        self.pending = True
        if self.waiting_for:
            self.status = f"Waiting for {self.waiting_for} to accept..."
            self.app.bg(club.me, self._got)
        else:
            self.app.bg(club.queue_poll if time.monotonic() - self.started < 600 else club.queue, self._got)
        return True

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), "LIVE DUEL")
        mins = int(time.monotonic() - self.started) // 60
        y = y0 + 20
        for ln in _wrap(self.status + (f" ({mins} min)" if mins else ""), (x1 - x0) // CELL_W):
            d.text((x0, y), ln, font=F12, fill=B)
            y += LINE
        for ln in _wrap("Players take turns; the club gives each move 3 minutes. Keep this screen open.",
                        (x1 - x0) // CELL_W):
            d.text((x0, y + 8), ln, font=F12, fill=B)
            y += LINE
        a.buttons(d, x0, y1 - 18, x1, [("Stop waiting", 0)], focused)

    def compact(self):
        return None, ["Live duel", self.status, "Enter: stop waiting"]


class LadderScreen(Screen):
    title = "The ladder"
    kind = "ladder"

    def __init__(self, app):
        super().__init__(app)
        self.rows = None
        self.error = ""
        app.bg(app.club().ladder, self._got)

    def _got(self, res, exc):
        if exc is not None:
            self.error = str(exc)
        else:
            self.rows = res.get("ladder", [])
            self.week = res.get("week", "")

    def options(self):
        return list(range(len(self.rows or []))) + ["back"]

    def select(self, opt):
        a = self.app
        if opt == "back":
            return a.pop()
        row = self.rows[opt]
        me = (a.col.data.get("club") or {}).get("id")
        if row["id"] == me or not row.get("has_deck"):
            return
        a.bg(a.club().ghost, self._opened, row["name"])

    def _opened(self, view, exc):
        if exc is not None:
            self.app.shell.say([str(exc)[:60]], 7)
        elif view:
            open_duel(self.app, view)

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), "THE LADDER")
        d.text((x1, y0), "top 10 win prizes each week", font=F12, fill=B, anchor="ra")
        if self.rows is None:
            d.text((x0, y0 + 20), self.error or "Tuning in...", font=F12, fill=B)
            return
        me = (a.col.data.get("club") or {}).get("id")
        n = len(self.rows)
        rows = max(1, (y1 - y0 - 40) // 15)
        start = max(0, min(self.sel, n - 1) - rows + 1) if n else 0
        items = []
        for i in range(start, min(n, start + rows)):
            r = self.rows[i]
            label = f"#{r['rank']:<3} {r['name']}" + ("  (you)" if r["id"] == me else "")
            items.append((label, f"{r['rating']}  {r['wins']}-{r['losses']}" + (" G" if r.get("has_deck") else ""), i))
        a.menu(d, x0, y0 + 18, x1, items, focused, row=15)
        d.text((x0, y1 - 13), "G: has a ghost deck. Enter: duel it."[: (x1 - x0) // CELL_W], font=F12, fill=B)

    def compact(self):
        if not self.rows:
            return None, ["The ladder", self.error or "Tuning in..."]
        o = self.options()[self.sel]
        if o == "back":
            return None, ["< Back >"]
        r = self.rows[o]
        return None, [f"< #{r['rank']} {r['name']} >", f"Rating {r['rating']}, {r['wins']}-{r['losses']}"]


# ============================================================================================================
class TradesScreen(Screen):
    title = "Trades"
    kind = "trades"

    def __init__(self, app):
        super().__init__(app)
        self.rows = None
        self.error = ""
        self.load()

    def load(self):
        self.app.bg(self.app.club().trades, self._got)

    def _got(self, res, exc):
        if exc is not None:
            self.error = str(exc)
        else:
            self.rows = res.get("trades", [])

    def options(self):
        return list(range(len(self.rows or []))) + ["offer", "back"]

    def select(self, opt):
        a = self.app
        if opt == "back":
            return a.pop()
        if opt == "offer":
            a.shell.say(["Pick a card in Your cards,", "then Offer in trade."], 7)
            return a.push(GroupsScreen(a))
        a.push(TradeScreen(a, self.rows[opt], self))

    @staticmethod
    def want_text(t):
        w = t.get("want")
        if not w:
            return "anything"
        reg = C.registry()
        name = reg[w["cid"]].name if w["cid"] in reg else f"#{w['cid']}"
        return name + (f" ({P.NAME.get(w['print'], w['print'])})" if w.get("print") else "")

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), "TRADES")
        d.text((x1, y0), "the club holds offered cards", font=F12, fill=B, anchor="ra")
        if self.rows is None:
            d.text((x0, y0 + 20), self.error or "Tuning in...", font=F12, fill=B)
            a.buttons(d, x0, y1 - 18, x1, [("Back", 1)], focused)
            return
        n = len(self.rows)
        rows = max(1, (y1 - y0 - 44) // 28)
        start = max(0, min(self.sel, max(0, n - 1)) - rows + 1) if n else 0
        y = y0 + 18
        for i in range(start, min(n, start + rows)):
            t = self.rows[i]
            cid, pr = t["give"]
            if cid in C.registry():
                a.pic(img, d, card_art(cid, 24, pr), x0 + 2, y + 1, ("cards", cid))
            sel = self.sel == i
            if sel:
                d.rectangle([x0, y, x1, y + 26], outline=B, width=2 if focused else 1)
            who = "You" if t["mine"] else t["owner"]
            d.text((x0 + 32, y + 1), f"{who}: {_card_label(t['give'])}"[: (x1 - x0 - 36) // CELL_W], font=F12B,
                   fill=B)
            d.text((x0 + 32, y + 13), f"for {self.want_text(t)}" + (f'  "{t["note"]}"' if t.get("note") else "")
                   [: 60], font=F12, fill=B)
            a.hit((x0, y, x1, y + 26), i)
            y += 28
        if not n:
            d.text((x0, y), "No offers on the air. Be the first: offer a card.", font=F12, fill=B)
        a.buttons(d, x0, y1 - 18, x1, [("Offer a card", n), ("Back", n + 1)], focused)

    def compact(self):
        o = self.options()[self.sel]
        if o in ("offer", "back"):
            return None, ["< Offer a card >" if o == "offer" else "< Back >"]
        t = self.rows[o]
        return ("cards", t["give"][0], t["give"][1]), [f"< {_card_label(t['give'])} >",
                                                       f"{t['owner']} wants {self.want_text(t)}"]


class TradeScreen(Screen):
    kind = "trade-offer"

    def __init__(self, app, trade, listing):
        super().__init__(app)
        self.t, self.listing = trade, listing
        self.title = "Trade"
        self.working = False

    def mine(self):
        """Your copies that would satisfy what they want."""
        w = self.t.get("want")
        out = []
        for c in self.app.col.cards:
            if c["uid"] in self.app.col.deck_uids():
                continue
            if w and (c["cid"] != w["cid"] or (w.get("print") and c["pr"] != w["print"])):
                continue
            out.append(c)
        return out

    def options(self):
        if self.t["mine"]:
            return ["withdraw", "back"]
        return [c["uid"] for c in self.mine()[:30]] + ["back"]

    def select(self, opt):
        a = self.app
        if opt == "back":
            return a.pop()
        if self.working:
            return
        club = a.club()
        self.working = True
        if opt == "withdraw":
            def done(res, exc):
                self.working = False
                if exc is not None:
                    a.shell.say([str(exc)[:60]], 7)
                    return
                a.shell.say(["Withdrawn. The card comes", "back through the club's mail."], 7)
                a.pop()
                self.listing.load()
            return a.bg(club.withdraw, done, self.t["id"])
        cp = a.col.get(opt)

        def took(res, exc):
            self.working = False
            if exc is not None:
                a.shell.say([str(exc)[:60]], 7)
                return
            a.col.remove(opt, save=False)
            cid, pr = res["got"]
            a.col.add(cid, pr, f"trade with {self.t['owner']}", save=False)
            a.col.note(f"Traded {_card_label([cp['cid'], cp['pr']])} for {_card_label(res['got'])}.")
            a.col.save()
            a.pop()
            a.push(CardScreen(a, cid))
            self.listing.load()
        a.bg(club.take, took, self.t["id"], [cp["cid"], cp["pr"]])

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        cid, pr = self.t["give"]
        if cid in C.registry():
            a.pic(img, d, card_art(cid, 96, pr), x0 + 1, y0 + 1, ("cards", cid))
        tx = x0 + 108
        cols = (x1 - tx) // CELL_W
        bold_text(d, (tx, y0), _card_label(self.t["give"])[:cols])
        y = y0 + 16
        for ln in _wrap(f"{'You' if self.t['mine'] else self.t['owner']} want{'' if self.t['mine'] else 's'} "
                        f"{TradesScreen.want_text(self.t)} for it." + (f' "{self.t["note"]}"' if self.t.get("note")
                                                                       else ""), cols):
            d.text((tx, y), ln, font=F12, fill=B)
            y += LINE
        if self.t["mine"]:
            a.buttons(d, x0, y1 - 18, x1, [("Withdraw", 0), ("Back", 1)], focused)
            return
        opts = self.options()
        if len(opts) == 1:
            d.text((x0, y0 + 108), "You have nothing they asked for (cards in your deck stay put).", font=F12,
                   fill=B)
        y = y0 + 104
        items = []
        for i, o in enumerate(opts):
            if o == "back":
                items.append(("Back", "", i))
            else:
                c = a.col.get(o)
                items.append((f"Give {_card_label([c['cid'], c['pr']])}", "", i))
        rows = max(1, (y1 - y) // 16)
        start = max(0, min(self.sel, len(items) - 1) - rows + 1)
        a.menu(d, x0, y, x1, items[start:start + rows], focused, row=16)

    def compact(self):
        o = self.options()[self.sel]
        if o in ("back", "withdraw"):
            return ("cards", *self.t["give"]), [f"< {o.title()} >", _card_label(self.t["give"])]
        c = self.app.col.get(o)
        return ("cards", *self.t["give"]), [f"< Give {_card_label([c['cid'], c['pr']])} >",
                                             f"for {_card_label(self.t['give'])}"]


class OfferScreen(Screen):
    """Put one of your cards up for trade at the club."""

    kind = "offer"

    def __init__(self, app, copy):
        super().__init__(app)
        self.copy = copy
        self.want = None
        self.title = "Offer in trade"
        self.working = False

    def options(self):
        return ["want"] + (["anything"] if self.want is not None else []) + ["post", "back"]

    def _opts(self):
        return self.options()

    def select(self, opt):
        a = self.app
        if opt == "back":
            return a.pop()
        if opt == "want":
            return a.push(GroupsScreen(a, pick=self._wanted))
        if opt == "anything":
            self.want = None
            return
        if self.working:
            return
        self.working = True
        give = [self.copy["cid"], self.copy["pr"]]

        def done(res, exc):
            self.working = False
            if exc is not None:
                a.shell.say([str(exc)[:60]], 7)
                return
            a.col.remove(self.copy["uid"], save=False)
            a.col.note(f"Offered {_card_label(give)} at the club.")
            a.col.save()
            a.shell.say(["On offer at the club.", "It comes back if you", "withdraw it."], 7)
            a.home()
        a.bg(a.club().offer, done, give, {"cid": self.want} if self.want is not None else None)

    def _wanted(self, cid):
        self.want = cid

    LABELS = {"want": "Ask for a particular card", "anything": "Ask for anything instead",
              "post": "Put it on offer", "back": "Back"}

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        cid, pr = self.copy["cid"], self.copy["pr"]
        a.pic(img, d, card_art(cid, 96, pr), x0 + 1, y0 + 1, ("cards", cid))
        tx = x0 + 108
        cols = (x1 - tx) // CELL_W
        bold_text(d, (tx, y0), _card_label([cid, pr])[:cols])
        want = C.registry()[self.want].name if self.want is not None else "anything"
        y = y0 + 16
        for ln in _wrap(f"In return: {want}. The club holds your card until someone takes it, or you withdraw it.",
                        cols):
            d.text((tx, y), ln, font=F12, fill=B)
            y += LINE
        if self.copy["uid"] in a.col.deck_uids():
            d.text((tx, y + 4), "(It's in your deck: it'll leave it.)"[:cols], font=F12, fill=B)
        items = [(self.LABELS[o], "", i) for i, o in enumerate(self._opts())]
        a.menu(d, x0, y0 + 108, x0 + 260, items, focused, row=16)

    def key(self, ev):
        return False

    def compact(self):
        o = self._opts()[min(self.sel, len(self._opts()) - 1)]
        return ("cards", self.copy["cid"], self.copy["pr"]), [f"< {self.LABELS[o]} >",
                                                              _card_label([self.copy["cid"], self.copy["pr"]])]

