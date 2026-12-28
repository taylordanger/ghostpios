"""Bluetooth: pair a keyboard, a mouse or a controller with nothing but a mouse.

That's the whole point of it, since what you're pairing is usually the keyboard. So
there's no typing anywhere: it's looking already when it opens, one click on a name pairs
it and connects it, and anything it has to ask you has a button for an answer. Whatever's
under the pointer lights up, because a pointer on e-paper is slow to follow.

  yours       connected ones open a card (disconnect, forget); the others get called back
  found       keyboards, mice and controllers first. One click pairs
  a number    type it on the keyboard, or say if it's the same, or click it in yourself

Keys work too, if you've got some: arrows, Enter, Esc, and r to look again.
"""

import getpass
import logging
import threading
import time

from PIL import Image

from .. import bluez
from . import deck, gfx
from .appbase import App
from .gfx import B, F12, F12B, F14, F14B, F16B, Wt

log = logging.getLogger("ghostink.bluetooth")

CALM_S = 0.7                                    # a new screen takes this long to show: clicks before then were for the old one
SHORT = {**bluez.WORDS, "sound": "audio", "input": "keys or mouse", "other": "mystery"}       # to go on a row


def off_in_config(paths=("/boot/firmware/config.txt", "/boot/config.txt")):
    """Is it config.txt that's switched Bluetooth off?"""
    for p in paths:
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                return any("disable-bt" in ln.split("#")[0] for ln in fh)
        except OSError:
            continue
    return False


class BluetoothApp(App):
    title = "bluetooth"
    kind = "bluetooth"
    dark = "native"
    host = "bluetooth"

    def __init__(self, shell, radio=None):
        super().__init__(shell)
        self.radio = radio or bluez.Radio().start()
        self.card = None                        # the device whose card's open
        self.sure = None                        # (title, words, what to do) before doing something you'd regret
        self.typed = ""                         # a number going in
        self.nameless = False                   # showing the ones that won't say what they are
        self.page = 0
        self.sel = None                         # the key of what's picked, for people with keys
        self._things = []                       # [(box, key, action)] as drawn
        self._was = []                          # and as they were, for a click aimed at the last picture
        self._screen = ""
        self._changed_at = 0.0
        self._seen = -1
        self._linked_at = 0.0
        self._fixing = ""

    def close(self):
        self.radio.close()
        self.shell.check_tooth()

    @property
    def keeps_awake(self):
        r = self.radio
        return bool(r.looking or r.job or r.ask)

    @property
    def esc_closes(self):
        r = self.radio
        return not (r.ask or r.job or r.outcome or self.card or self.sure)

    def hint(self):
        r = self.radio
        if r.ask or r.job:
            return "esc: stop"
        if r.outcome or self.card or self.sure:
            return "esc: back"
        return "click a name  r: look again"

    def tick(self, now):
        if self.radio.changed != self._seen:
            self._seen = self.radio.changed
            self.shell.check_tooth()
            return True
        if self.radio.outcome is not None and self.radio.outcome.ok:       # good news needn't be clicked away
            if not self._linked_at:
                self._linked_at = now
            elif now - self._linked_at > 12:
                self._done()
                return True
        else:
            self._linked_at = 0.0
        return False

    # -- doing things --------------------------------------------------------------------------------------------
    def _device(self, path):
        return next((d for part in self.radio.devices() for d in part if d.path == path), None)

    def _done(self):
        """Put the outcome away. If it went badly, the list's gone stale."""
        out, self.radio.outcome = self.radio.outcome, None
        self._linked_at = 0.0
        self.card = self.sel = None
        if out is not None and not out.ok:
            self.radio.look()

    def _again(self):
        path = self.radio.outcome.path
        self.radio.outcome = None
        if self._device(path) is None:
            self.radio.look()
        else:
            self.radio.link(path)

    def _losing(self, devices):
        """What you'd have none of if these went: 'mouse', 'keyboard', both or neither."""
        gone = {d.address.lower() for d in devices if d.connected}
        going, staying = set(), set()
        kb = self.shell.keyboard
        for path, (what, _) in list(kb.kinds.items()):
            at = (getattr(kb.devices.get(path), "uniq", "") or "").lower()
            (going if at in gone else staying).update(what.replace("touch", "mouse").split(" + "))
        return sorted((going - staying) & {"mouse", "keyboard"}, reverse=True)

    def _careful(self, devices, how):
        """Do it, unless it'd leave you with nothing to undo it with."""
        lost = self._losing(devices)
        if lost:
            word = " and ".join(lost)
            self.sure = (f"THAT'S YOUR ONLY {word.upper()}", f"Do this and you'll have no {word} until you plug another one in.", how)
        else:
            how()

    def _drop(self, path):
        d = self._device(path)
        if d is not None:
            self._careful([d], lambda: (self.radio.drop(path), setattr(self, "card", None)))

    def _forget(self, path):
        self.radio.outcome = None
        d = self._device(path)
        if d is not None:
            self._careful([d], lambda: (self.radio.forget(path), setattr(self, "card", None)))

    def _off(self):
        self._careful(self.radio.devices()[0], lambda: self.radio.power(False))

    def _yes(self):
        how, self.sure = self.sure[2], None
        how()

    def _say(self, value):
        self.typed = ""
        self.radio.answer(value)

    def _digit(self, c):
        ask = self.radio.ask
        if ask is None or ask.kind not in ("pin", "key"):
            return
        if c == "<":
            self.typed = self.typed[:-1]
        elif len(self.typed) < (6 if ask.kind == "key" else 16):
            self.typed += c

    def _get(self):
        """BlueZ isn't here at all. (It comes with Raspberry Pi OS, so somebody took it out.)"""
        from .apps import _pause, _sudo
        app = self.shell.open_command("get bluetooth", _pause(" ".join(_sudo(["apt-get", "install", "-y", "bluez"]))), "get-bluetooth")
        if app:
            app.on_finish = self.radio.wake

    def _let_in(self):
        """Put this user in Linux's bluetooth group. It takes a restart of the shell to count."""
        from .ui import RESTART_FLAG
        self._fixing = "One moment. The screen's about to restart."

        def fix():
            if bluez._root("usermod", "-aG", "bluetooth", getpass.getuser()):
                with open(RESTART_FLAG, "w"):
                    pass
            else:
                self._fixing = "That needs sudo, and sudo wants a password."
            self.shell.dirty()
        threading.Thread(target=fix, daemon=True).start()

    # -- keys and clicks -----------------------------------------------------------------------------------------
    def _back(self):
        r = self.radio
        if r.ask is not None and r.job is None:
            self._say(False)
        elif r.ask or r.job:
            r.stop_job()
        elif r.outcome is not None:
            self._done()
        elif self.sure:
            self.sure = None
        else:
            self.card = None

    def key(self, ev):
        if ev.name == "esc":
            self._back()
            return True
        r = self.radio
        if r.ask is not None and r.ask.kind in ("pin", "key"):
            if ev.char and (ev.char.isdigit() or (r.ask.kind == "pin" and ev.char.isalnum())) and ev.name not in ("enter", "tab"):
                self._digit(ev.char)
                return True
            if ev.name == "backspace":
                self._digit("<")
                return True
            if ev.name == "enter" and self.typed and self.sel is None:
                self._say(self.typed)
                return True
            if ev.name == "enter" and self.sel is None:
                return True
        if r.ask is not None and r.ask.kind == "show" and ev.name == "enter" and self.sel is None:
            return True                                               # typed on the wrong keyboard: that's no reason to stop
        if r.outcome is not None and r.outcome.ok and r.job is None and self.sel is None:
            self._done()                                              # "try a key": there, it works
            return True
        if ev.char == "r" and not (r.ask or r.job or r.outcome):
            r.look()
            return True
        names = [k for _, k, _ in self._things]
        if not names:
            return False
        at = names.index(self.sel) if self.sel in names else -1
        if ev.name in ("down", "right", "tab"):
            self.sel = names[(at + 1) % len(names)]
        elif ev.name in ("up", "left"):
            self.sel = names[(at - 1) % len(names)] if at >= 0 else names[-1]
        elif ev.name in ("pagedown", "pageup"):
            self.page += 1 if ev.name == "pagedown" else -1
        elif ev.name == "enter":
            i = max(0, at)
            self.sel = names[i]
            self._things[i][2]()
        else:
            return False
        return True

    def _on(self, x, y):
        """Everything at this spot that lights up."""
        return [key for (x0, y0, x1, y1), key, _ in self._things if x0 <= x <= x1 and y0 <= y <= y1]

    def mouse(self, kind, x, y, button=""):
        if kind == "move":                                            # is it something else that ought to be lit now?
            return not self.shell.menu and self._on(x, y) != self._was_on
        if kind != "down" or button != "left":
            return False
        things = self._things
        if time.monotonic() - self._changed_at < CALM_S:             # you can't have seen the new one yet
            if self._was is None:
                return False
            things = self._was
        for (x0, y0, x1, y1), key, action in things:
            if x0 <= x <= x1 and y0 <= y <= y1:
                self.sel = None
                action()
                return True
        return False

    def wheel(self, steps, x, y):
        self.page -= steps
        return True

    # -- drawing -------------------------------------------------------------------------------------------------
    def draw(self, img, d, box, focused):
        self._box, self._focused = box, focused
        old, self._things = self._things, []
        sh = self.shell
        here = 1 if sh.second and sh.s2_app is self else 0
        self._at = (sh.px - box[0], sh.py - box[1]) if sh.pointer_on and sh.pscreen == here and not sh.menu else None
        self.stage_box = None
        r = self.radio
        ask, job, out = r.ask, r.job, r.outcome                       # they can go while we're drawing
        small = box[3] - box[1] < 170 or box[2] - box[0] < 260
        if ask is not None:
            screen, fn = f"ask {ask.kind} {ask.path}", lambda: self._asking(img, d, box, ask, small)
        elif job is not None:
            screen, fn = f"job {job.what}", lambda: self._working(img, d, box, job, small)
        elif out is not None:
            screen, fn = f"out {out.title}", lambda: self._result(img, d, box, out, small)
        elif self.sure:
            title, words, _ = self.sure
            screen, fn = "sure", lambda: self._notice(img, d, box, title, words, [("DO IT ANYWAY", "do", self._yes),
                                                                                  ("NO, KEEP IT", "keep", self._back)], small)
        elif r.state != "ready":
            screen, fn = r.state, lambda: self._trouble(img, d, box, r.state, small)
        elif self.card and self._device(self.card):
            screen, fn = f"card {self.card}", lambda: self._card(img, d, box, self._device(self.card), small)
        else:
            self.card = None
            screen, fn = "list", lambda: self._list(img, d, box, small)
        fn()
        self._was_on = self._on(*self._at) if self._at else []
        if screen != self._screen:                                    # clicks for what was here before go nowhere
            self._screen, self._was, self._changed_at, self.sel = screen, None, time.monotonic(), None
            if not screen.startswith("ask"):
                self.typed = ""
        elif [t[:2] for t in old] != [t[:2] for t in self._things]:
            if time.monotonic() - self._changed_at >= CALM_S or self._was is not None:
                self._was, self._changed_at = old, time.monotonic()

    def _lit(self, box, key):
        """Is this what you're pointing at, or what you've picked with the arrows?"""
        x0, y0 = self._box[:2]
        b = (box[0] - x0, box[1] - y0, box[2] - x0, box[3] - y0)
        if self._at is not None:
            return b[0] <= self._at[0] <= b[2] and b[1] <= self._at[1] <= b[3]
        return self._focused and key == self.sel

    def _thing(self, box, key, action):
        x0, y0 = self._box[:2]
        self._things.append(((box[0] - x0, box[1] - y0, box[2] - x0, box[3] - y0), key, action))

    def _button(self, d, box, label, key, action, font=None):
        """A plate with two corners off. It fills in when you're on it."""
        x0, y0, x1, y1 = box
        lit = self._lit(box, key)
        c = 5
        d.polygon([(x0, y0), (x1 - c, y0), (x1, y0 + c), (x1, y1), (x0 + c, y1), (x0, y1 - c)], fill=Wt if lit else B, outline=Wt)
        d.line((x1 - c - 3, y0 + 2, x1 - 2, y0 + c + 3), fill=B if lit else Wt)
        font = font or F12B
        d.text(((x0 + x1) // 2, (y0 + y1) // 2 + 1), gfx.fit_text(d, label, font, x1 - x0 - 10), font=font, fill=B if lit else Wt, anchor="mm")
        self._thing(box, key, action)

    def _buttons(self, d, x0, x1, y, h, items, gap=6):
        """A row of them, sharing the width by how much each has to say."""
        says = [d.textlength(label, font=F12B) for label, _, _ in items]
        room = x1 - x0 - gap * (len(items) - 1) - sum(says)
        pad = max(6, min(82, room / max(1, len(items))))
        x = x0
        for (label, key, action), w in zip(items, says):
            self._button(d, (int(x), y, min(x1, int(x + w + pad) - 1), y + h), label, key, action)
            x += w + pad + gap

    # the pieces the bigger screens share
    def _scene(self, img, d, box):
        """She reaches for Ghostie, across the right of the screen. Returns where the words can go."""
        x0, y0, x1, y1 = box
        k = max(1, min((x1 - x0) // 380, (y1 - y0) // 250))
        art = deck.picture("first_contact")                           # its left-hand 150 are empty sky
        if x1 + 8 - 248 * k - x0 < 130:
            return box                                                # no room for both, and the words matter more
        w, h = min(art.width, (x1 + 8 - x0) // k), min(art.height - 6, (y1 - y0 + 8) // k)
        pic = art.crop((art.width - w, 6, art.width, 6 + h))
        if k > 1:
            pic = pic.resize((w * k, h * k), Image.NEAREST)
        left, top = x1 + 8 - w * k, y1 + 4 - h * k
        img.paste(pic, (left, top))
        deck.reticle(d, left + (212 - art.width + w) * k, top + 40 * k, 32 * k)
        return x0, y0, x1 + 8 - 248 * k, y1

    def _head(self, img, d, x, y, width, title, name, kind):
        """A tag, and the device's name as big as it'll go. Returns the next free line."""
        w = int(d.textlength(title, font=F12B))
        d.polygon([(x, y), (x + w + 14, y), (x + w + 7, y + 14), (x, y + 14)], fill=Wt)
        d.text((x + 5, y + 1), title, font=F12B, fill=B)
        y += 22
        if name:
            deck.chip(d, x, y, kind, Wt)
            lines = gfx.wrap(name, width - 26, F14B)[:2]
            ty = y + (2 if len(lines) == 1 else -4)
            for t in lines:
                d.text((x + 26, ty), gfx.fit_text(d, t, F14B, width - 26), font=F14B, fill=Wt)
                ty += 15
            y = max(y + 24, ty + 4)
        return y

    def _words(self, d, x, y, width, text, limit, font=None, pitch=14):
        """Words, as big as there's room for."""
        if font is None:
            font = F12
            if pitch == 14 and len(gfx.wrap(text, width, F14)) * 17 <= limit - y:
                font, pitch = F14, 17
        for t in gfx.wrap(text, width, font)[: max(1, (limit - y) // pitch)]:
            d.text((x, y), t, font=font, fill=Wt)
            y += pitch
        return y

    # -- the list
    def _list(self, img, d, box, small):
        r = self.radio
        mine, found = r.devices()
        known = [v for v in found if v.named]
        shy = len(found) - len(known)
        rows = []                                                      # (key, device or None, heading/first line, second line, action, side action)
        if mine:
            rows.append(("head", None, "YOURS", "", None, None))
        for v in mine:
            if v.connected:
                note = SHORT[v.kind] + ", connected" + (f", {v.battery}%" if v.battery is not None else "")
                rows.append((v.path, v, v.name, note, lambda p=v.path: setattr(self, "card", p), None))
            else:
                rows.append((v.path, v, v.name, "Not here. Click to call", lambda p=v.path: r.link(p),
                             lambda p=v.path: setattr(self, "card", p)))
        rows.append(("head2", None, "FOUND" if found else "LOOKING" if r.looking else "MORE?" if mine else "NOBODY ABOUT", "", None, None))
        for v in known + ([v for v in found if not v.named] if self.nameless else []):
            rows.append((v.path, v, v.name, SHORT[v.kind] + ". Click to pair", lambda p=v.path: r.link(p), None))
        if shy and not self.nameless:
            rows.append(("shy", None, f"+ {shy} that won't say what {'it is' if shy == 1 else 'they are'}", "", lambda: setattr(self, "nameless", True), None))
        if small:
            return self._short_list(img, d, box, rows)
        need = max((len(v[2]) * 7 + 60 for v in rows if v[1]), default=0)
        x0, y0, x1, y1 = deck.room(self, box, min(need, 210))
        foot = y1 - 26
        items = [("LOOK AGAIN", "look", r.look)] if not r.looking else []
        # as many rows as fit, a page at a time
        heights = [16 if v[1] is None else 32 for v in rows]
        pages, y = [[]], y0
        for i, h in enumerate(heights):
            if y + h > foot - 4 and pages[-1]:
                pages.append([])
                y = y0
            pages[-1].append(i)
            y += h
        self.page = max(0, min(self.page, len(pages) - 1))
        if len(pages) > 1:
            n = (self.page + 1) % len(pages)
            items.append((f"MORE {self.page + 1}/{len(pages)}", "more", lambda: setattr(self, "page", n)))
        items.append(("TURN OFF", "off", self._off))
        y = y0
        for i in pages[self.page]:
            key, v, first, second, action, side = rows[i]
            if key.startswith("head"):
                d.text((x0, y), first, font=F12B, fill=Wt)
                hx = x0 + int(d.textlength(first, font=F12B)) + 6
                gfx.slashes(d, hx, y + 3, 8, n=2, w=3, gap=2, ink=Wt)
                end = x1
                if key == "head2" and found and r.looking:
                    d.text((x1, y), "looking...", font=F12, fill=Wt, anchor="ra")
                    end -= 66
                d.line((hx + 16, y + 7, end, y + 7), fill=Wt)
            elif v is None:
                b = (x0, y - 1, x1, y + 14)
                lit = self._lit(b, key)
                if lit:
                    deck.bar(d, b, ink=Wt, paper=B)
                d.text((x0 + 6, y + 1), first, font=F12, fill=B if lit else Wt)
                self._thing(b, key, action)
            else:
                self._row(d, (x0, y, x1, y + 29), key, v, first, second, action, side)
            y += heights[i]
        if not found and y < foot - 60:
            text = ("Put it in pairing mode and it'll turn up here. On most keyboards that's holding the Bluetooth button until the light blinks."
                    if r.looking else "Got another one? Put it in pairing mode, then look again." if mine
                    else "Is it in pairing mode? Hold its Bluetooth button until the light blinks, then look again.")
            self._words(d, x0, y + 4, x1 - x0, text, foot - 6)
        self._buttons(d, x0, x1, foot, 22, items)

    def _row(self, d, b, key, v, first, second, action, side):
        x0, y0, x1, y1 = b
        if side:                                                      # a door on the end, to its card
            sb = (x1 - 25, y0, x1, y1)
            x1 -= 28
        lit = self._lit((x0, y0, x1, y1), key)
        c = 7
        d.polygon([(x0, y0), (x1, y0), (x1, y1 - c), (x1 - c, y1), (x0, y1)], fill=Wt if lit else B, outline=Wt)
        ink = B if lit else Wt
        if v.connected:                                               # it's live: a bar down its side
            d.rectangle((x0 + 2, y0 + 2, x0 + 4, y1 - 2), fill=ink)
        deck.chip(d, x0 + 8, y0 + 5, v.kind, ink)
        d.text((x0 + 33, y0 + 2), gfx.fit_text(d, first, F14B, x1 - x0 - 38), font=F14B, fill=ink)
        d.text((x0 + 33, y0 + 16), gfx.fit_text(d, second, F12, x1 - x0 - 42), font=F12, fill=ink)
        self._thing((x0, y0, x1, y1), key, action)
        if side:
            lit = self._lit(sb, key + "/card")
            d.rectangle(sb, fill=Wt if lit else B, outline=Wt)
            for i in range(3):
                cx, cy = (sb[0] + sb[2]) // 2, (y0 + y1) // 2 - 6 + i * 6
                d.rectangle((cx - 1, cy - 1, cx + 1, cy + 1), fill=B if lit else Wt)
            self._thing(sb, key + "/card", side)

    def _short_list(self, img, d, box, rows):
        """A small panel: a line each, and the buttons are lines as well."""
        x0, y0, x1, y1 = box
        r = self.radio
        rows = [v for v in rows if not v[0].startswith("head")]
        if not rows:
            rows = [("tip", None, "Is it in pairing mode?", "", lambda: None, None)]
        rows += [("look", None, "Look again" if not r.looking else "Looking...", "", r.look, None),
                 ("off", None, "Turn Bluetooth off", "", self._off, None)]
        n = max(1, (y1 - y0 - 1) // 17)
        pages = (len(rows) + n - 1) // n
        self.page = max(0, min(self.page, pages - 1))
        wide = x1 - (20 if pages > 1 else 0)
        for i, (key, v, first, _, action, side) in enumerate(rows[self.page * n:(self.page + 1) * n]):
            b = (x0, y0 + i * 17, wide, y0 + i * 17 + 15)
            lit = self._lit(b, key)
            if lit:
                deck.bar(d, b, ink=Wt, paper=B)
            ink = B if lit else Wt
            tx = x0 + 6
            if v:
                deck.glyph(d, x0 + 5, b[1] + 3, v.kind, ink)
                tx += 14
            tag = "" if v is None else "on" if v.connected else "call it" if v.mine else "pair"
            tw = int(d.textlength(tag, font=F12)) + 12 if tag else 6
            d.text((tx, b[1] + 1), gfx.fit_text(d, first, F12B, wide - tx - tw), font=F12B, fill=ink)
            if tag:
                d.text((wide - 10, b[1] + 1), tag, font=F12, fill=ink, anchor="ra")
            self._thing(b, key, action)
        if pages > 1:
            m = (self.page + 1) % pages
            self._button(d, (x1 - 16, y0, x1, y1 - 2), str(self.page + 1), "more", lambda: setattr(self, "page", m))

    # -- one device
    def _card(self, img, d, box, v, small):
        note = bluez.WORDS[v.kind].capitalize() + (". Connected" if v.connected else ". Not connected")
        if v.battery is not None and v.connected:
            note += f", battery {v.battery}%"
        items = [("DISCONNECT", "drop", lambda: self._drop(v.path)) if v.connected else ("CONNECT", "link", lambda: self.radio.link(v.path)),
                 ("FORGET IT", "forget", lambda: self._forget(v.path)), ("BACK", "back", self._back)]
        words = note + "." if small else note + ".\n\nDisconnect lets go until you call it back. Forget wipes it, so it has to be paired again."
        self._plate(img, d, box, "YOURS", v.name, v.kind, words, items, small)

    def _notice(self, img, d, box, title, words, items, small):
        self._plate(img, d, box, title, "", "", words, items, small)

    def _plate(self, img, d, box, title, name, kind, words, items, small):
        """Words on the left, her on the right, and what you can do about it underneath each other."""
        x0, y0, x1, y1 = box
        if small:
            y = y0
            d.text((x0, y), gfx.fit_text(d, title + (": " + name if name else ""), F12B, x1 - x0), font=F12B, fill=Wt)
            self._words(d, x0, y + 14, x1 - x0, words, y1 - 20, pitch=13)
            self._buttons(d, x0, x1, y1 - 18, 17, items, gap=4)
            return
        a, b, c, e = self._scene(img, d, box)
        width = c - a - 6
        y = self._head(img, d, a, b, width, title, name, kind)
        top = e - 30 * len(items) + 4
        self._words(d, a, y + 4, width, words, top - 4)
        for i, (label, key, action) in enumerate(items):
            self._button(d, (a, top + i * 30, a + min(width, 168), top + i * 30 + 25), label, key, action)

    # -- while it's happening
    def _working(self, img, d, box, job, small):
        doing = {"link": "Saying hello..." if job.step == "pairing" else "Connecting..." if job.step else "Finding it...",
                 "drop": "Letting go...", "forget": "Forgetting it...", "power": "Flipping the switch..."}[job.what]
        words = doing
        if job.what == "link" and job.step == "pairing" and not small:
            words += "\n\nIf it wants a number, that'll come up here."
        items = [("STOP", "stop", self.radio.stop_job)] if job.what == "link" else []
        self._plate(img, d, box, {"pairing": "PAIRING"}.get(job.step, "ONE MOMENT"), job.name, job.kind, words, items, small)

    def _result(self, img, d, box, out, small):
        if out.ok:
            items = [("GOOD", "done", self._done)]
        else:
            items = ([("TRY AGAIN", "again", self._again)] if out.again else []) + \
                ([("FORGET IT", "forget", lambda: self._forget(out.path))] if out.forget else []) + [("BACK", "back", self._done)]
        self._plate(img, d, box, out.title, out.name, out.kind, out.text, items, small)

    def _trouble(self, img, d, box, state, small):
        r = self.radio
        if state == "off":
            say = ("BLUETOOTH'S OFF", "Nothing can connect until it's on.", [("TURN IT ON", "on", lambda: r.power(True))])
        elif state == "waking":
            say = ("ONE MOMENT", "Waking the radio...", [])
        elif state == "none":
            say = ("NO RADIO", "config.txt switches it off. Take out the line that says disable-bt, and restart the Pi." if off_in_config()
                   else "Linux can't find a Bluetooth radio in this Pi. A USB one works too.", [("LOOK AGAIN", "look", r.wake)])
        elif state == "barred":
            say = ("NOT ALLOWED", self._fixing or "Linux won't let GhostPiOS near Bluetooth yet. One click sorts it out.",
                   [] if self._fixing else [("LET ME IN", "fix", self._let_in)])
        elif bluez.installed():
            say = ("NOBODY HOME", "The part of Linux that runs Bluetooth isn't running.", [("START IT", "start", r.wake)])
        else:
            say = ("NOT INSTALLED", "The part of Linux that runs Bluetooth isn't on this Pi. It's small, and one click fetches it.",
                   [("GET IT", "get", self._get)])
        self._notice(img, d, box, *say, small)

    # -- questions
    def _asking(self, img, d, box, ask, small):
        dev = self._device(ask.path)
        kind = dev.kind if dev else "other"
        fn = self._pad if ask.kind in ("pin", "key") else self._number
        fn(img, d, box, ask, kind, small)

    def _number(self, img, d, box, ask, kind, small):
        """A number to type on the thing itself, or to compare; or just may it come in."""
        x0, y0, x1, y1 = box
        if ask.kind == "show":
            title, words = "TYPE THIS ON IT", "Type it on the new keyboard, then press Enter on it."
            items = [("STOP", "stop", self._back)]
        elif ask.kind == "match":
            title, words = "SAME NUMBER?", "Is it showing the same number?"
            items = [("YES, THE SAME", "yes", lambda: self._say(True)), ("NO", "no", lambda: self._say(False))]
        else:
            title, words = "MAY IT COME IN?", "It's asking to connect to this Pi."
            items = [("LET IT IN", "yes", lambda: self._say(True)), ("NO", "no", lambda: self._say(False))]
        if small or ask.kind == "allow":
            self._plate(img, d, box, title, ask.name, kind, "" if small and ask.code else words, items, small)
            if small and ask.code:
                gfx.big_text(img, ((x0 + x1) // 2, (y0 + 14 + y1 - 18) // 2 - 14), ask.code, scale=2, invert=True)
            return
        self._head(img, d, x0, y0, x1 - x0, title, ask.name, kind)
        gfx.slashes(d, x1 - 40, y0 + 2, 10, n=4, gap=3, ink=Wt)
        # each digit's a key; the ones it says you've pressed go solid
        n = len(ask.code)
        enter = 58 if ask.kind == "show" else 0
        gap = 6
        w = min(48, (x1 - x0 - enter - gap * n) // max(1, n))
        h = w + 12
        left = x0 + (x1 - x0 - (w + gap) * n + gap - (enter + gap if enter else 0)) // 2
        top = y0 + 62
        scale = 3 if w >= 34 else 2
        for i, c in enumerate(ask.code):
            kx = left + i * (w + gap)
            self._keycap(img, d, (kx, top, kx + w, top + h), c, i < ask.typed, scale)
        if enter:
            kx = left + n * (w + gap)
            self._keycap(img, d, (kx, top, kx + enter, top + h), "ENTER", ask.typed > n, 0)
        self._words(d, x0, top + h + 16, x1 - x0, words, y1 - 30, font=F14B, pitch=17)
        self._buttons(d, x0, x1, y1 - 26, 24, items)

    @staticmethod
    def _keycap(img, d, b, text, down, scale):
        x0, y0, x1, y1 = b
        d.rounded_rectangle((x0, y0, x1, y1), 5, fill=B, outline=Wt)
        d.rounded_rectangle((x0 + 4, y0 + 2, x1 - 4, y1 - 9), 4, fill=Wt if not down else B, outline=Wt)
        for x in (x0 + 2, x1 - 2):
            d.line((x, y1 - 7, x + (2 if x == x0 + 2 else -2), y1 - 10), fill=Wt)
        cx, cy = (x0 + x1) // 2, (y0 + 2 + y1 - 9) // 2
        if scale:
            gfx.big_text(img, (cx + 1, cy - 8 * scale), text, scale=scale, invert=down)
        else:
            d.text((cx + 1, cy + 1), text, font=F12B, fill=Wt if down else B, anchor="mm")

    def _pad(self, img, d, box, ask, kind, small):
        """Numbers to click, for something that shows you its own."""
        x0, y0, x1, y1 = box
        most = 6 if ask.kind == "key" else 8
        shown = (self.typed or "").ljust(most, "_")[-max(most, len(self.typed)):]
        pad = list("1234567890") if small else list("123456789") + ["<", "0"]

        def ok():
            if self.typed:
                self._say(self.typed)
        if small:
            d.text((x0, y0), gfx.fit_text(d, "Its number? " + shown, F12B, x1 - x0), font=F12B, fill=Wt)
            w = (x1 - x0 + 4) // 5
            h = (y1 - y0 - 14 - 19) // 2
            for i, c in enumerate(pad):
                bx, by = x0 + (i % 5) * w, y0 + 14 + (i // 5) * h
                self._button(d, (bx, by, bx + w - 4, by + h - 3), c, "n" + c, lambda c=c: self._digit(c))
            self._buttons(d, x0, x1, y1 - 18, 17, [("OK", "ok", ok), ("<", "rub", lambda: self._digit("<")), ("STOP", "stop", self._back)], gap=4)
            return
        left = x0 + (x1 - x0) // 2 - 14
        width = left - x0 - 16
        y = self._head(img, d, x0, y0, width, "WHAT'S ITS NUMBER?", ask.name, kind)
        words = ("Click in the number it's showing, or that's printed on it." if ask.kind == "key"
                 else "Its PIN. It's in the leaflet; for old mice and headsets it's nearly always 0000.")
        y = self._words(d, x0, y + 2, width, words, y + 62)
        d.rectangle((x0, y + 6, x0 + width, y + 32), outline=Wt)
        d.text((x0 + width // 2, y + 20), " ".join(shown[-8:]), font=F16B, fill=Wt, anchor="mm")
        if ask.kind == "pin":
            self._buttons(d, x0, x0 + width, y + 40, 20, [("0000", "0000", lambda: self._say("0000")), ("1234", "1234", lambda: self._say("1234"))])
        self._button(d, (x0, y1 - 26, x0 + width, y1 - 2), "STOP", "stop", self._back)
        cols, gap = 3, 6
        w, h = (x1 - left - gap * (cols - 1)) // cols, (y1 - 2 - y0 - gap * 3) // 4
        for i, c in enumerate(pad + ["OK"]):
            bx, by = left + (i % cols) * (w + gap), y0 + (i // cols) * (h + gap)
            b = (bx, by, bx + w, by + h)
            if c == "OK":
                self._button(d, b, "OK", "ok", ok, font=F16B)
            else:
                self._button(d, b, c, "n" + c, lambda c=c: self._digit(c), font=F16B)
