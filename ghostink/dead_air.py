"""Dead Air Trading Club. Run directly with Python 3 in a terminal.

The classic game: June, Kit and Wren, the original twelve cards, played with
curses. The panel game (ghostink/shell/deadair.py) plays these same three with
ghostink/club/engine.py, which has every pack's rules; tests/test_club_engine.py
checks the two agree. June's trade is kept here (trade_path) for both."""
import curses
import random
import textwrap
from pathlib import Path
from typing import NamedTuple


class Card(NamedTuple):
    name: str
    attack: int
    health: int
    echo: str


CARDS = [
    Card("Ghostie Under Glass", 1, 4, "Shield"),
    Card("Low Tide", 1, 5, "Recall"),
    Card("Bell Buoy", 2, 3, "Mend"),
    Card("Fog Hound", 2, 2, "Spark"),
    Card("Marquee Moth", 3, 1, "Peek"),
    Card("Ticket Phantom", 2, 3, "Shield"),
    Card("Silver Screen", 1, 5, "Spark"),
    Card("Crab Pot King", 2, 4, "Mend"),
    Card("Brine Widow", 3, 2, "Recall"),
    Card("Cinder Gull", 2, 2, "Peek"),
    Card("Lighthouse Lens", 4, 5, "Shield"),
    Card("Last Broadcast", 2, 4, "Spark"),
]
ECHO = dict(Shield="Block the next hit.", Recall="Return the last fallen ally to reserve at full health.",
            Mend="Heal the incoming card by 2.", Spark="Deal 1 damage to the enemy.", Peek="Reveal the rival's next reserve.")
RIVALS = ["June, cinema usher", "Kit, bait shop owner", "Wren, radio operator"]


def trade_path():
    """June's saved trade: the file's being there means the swap stands."""
    return Path.home() / ".local/share/ghostink/dead-air-trade"


SAVE = trade_path()


def traded():
    return trade_path().exists()


def accept_trade():
    path = trade_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()


def trade_offered(rival, won, already_traded):
    """June offers her Marquee Moth for your Low Tide after you beat her, once."""
    return won and rival == 0 and not already_traded


def decks(rival, traded):
    return ([0, 4 if traded else 1, 2, 3],
            [[5, 1 if traded else 4, 6], [7, 8, 9], [10, 11, 6, 8]][rival])


class Side:
    def __init__(self, cards):
        self.active, *self.reserve = cards
        self.hp = {i: CARDS[i].health for i in cards}
        self.fallen = []
        self.shield = False

    def hit(self, damage):
        if self.shield:
            self.shield = False
            return "Blocked."
        i = self.active
        damage = max(0, damage - (i == 0))
        self.hp[i] -= damage
        if self.hp[i] > 0:
            return f"{damage} damage."
        self.fallen.append(i)
        self.active = self.reserve.pop(0) if self.reserve else None
        return CARDS[i].name + " falls."

    def swap(self, incoming, enemy):
        old = self.active
        self.reserve.remove(incoming)
        self.reserve.append(old)
        self.active = incoming
        self.shield = False
        echo = CARDS[old].echo
        if echo == "Spark":
            return "Spark! " + enemy.hit(1)
        if echo == "Shield":
            self.shield = True
        elif echo == "Mend":
            self.hp[incoming] = min(CARDS[incoming].health, self.hp[incoming] + 2)
        elif echo == "Recall" and self.fallen:
            card = self.fallen.pop()
            self.hp[card] = CARDS[card].health
            self.reserve.append(card)
        elif echo == "Peek":
            return "Next reserve: " + (CARDS[enemy.reserve[0]].name if enemy.reserve else "none")
        return CARDS[old].name + " echoes " + echo + "."


class Duel:
    """One duel, kept between turns so a screen can be drawn after every
    change. The rival's intent is rolled once per turn, before you choose, and
    stays put while you look at your reserve."""

    def __init__(self, rival, traded, rng=random):
        self.rival = rival
        self.player, self.enemy = map(Side, decks(rival, traded))
        self.rng = rng
        self.last = "Ghostie takes 1 less damage per hit."
        self.result = None              # None while playing; True won; False lost or forfeited
        self.forfeited = False
        self.turn = 0
        self._telegraph()

    def _telegraph(self):
        # Telegraph the rival action before the player commits.
        self.swapping = bool(self.enemy.reserve) and self.rng.randrange(4) == 0
        self.acting_enemy = self.enemy.active

    @property
    def intent(self):
        return "Swap" if self.swapping else "Strike"

    @property
    def over(self):
        return self.result is not None

    def strike(self):
        self.last = self.enemy.hit(CARDS[self.player.active].attack)
        self._rival_turn()

    def play(self, card):
        """Swap a reserve card in; the outgoing card's Echo goes off."""
        self.last = self.player.swap(card, self.enemy)
        self._rival_turn()

    def forfeit(self):
        self.forfeited = True
        self.result = False

    def _rival_turn(self):
        self.turn += 1
        # A fallen rival loses its announced move.
        if self.enemy.active is not None and self.enemy.active == self.acting_enemy:
            if self.swapping and self.enemy.reserve:
                self.last += " " + self.enemy.swap(self.enemy.reserve[0], self.player)
            else:
                self.last += " Rival hits: " + self.player.hit(CARDS[self.enemy.active].attack)
        if self.player.active is None or self.enemy.active is None:
            self.result = self.enemy.active is None
        else:
            self._telegraph()


def choose(win, title, info, options):
    index = 0
    while True:
        h, w = win.getmaxyx()
        width = max(1, w - 1)
        win.erase()
        def line(y, value, style=0):
            if 0 <= y < h:
                win.addnstr(y, 0, value, width, style)
        line(0, title, curses.A_REVERSE)
        lines = [part for s in info for part in textwrap.wrap(s, width)]
        # Long descriptions use the whole window; scrolling the selection
        # also scrolls preceding text off the top on pocket-sized panels.
        visible = max(1, h - 1)
        start = max(0, len(lines) + index - visible + 1)
        for n, s in enumerate(lines):
            line(1 + n - start if n >= start else -1, s)
        for n, s in enumerate(options):
            y = 1 + len(lines) + n - start
            if y >= 1:
                line(y, ("> " if n == index else "  ") + s,
                     curses.A_REVERSE if n == index else 0)
        win.refresh()
        key = win.getch()
        if key in (curses.KEY_UP, ord("k")):
            index = (index - 1) % len(options)
        elif key in (curses.KEY_DOWN, ord("j")):
            index = (index + 1) % len(options)
        elif key in (10, 13, curses.KEY_ENTER):
            return index
        elif key in (27, ord("q")):
            return None


def status(side):
    i = side.active
    return f"{CARDS[i].name}  {CARDS[i].attack} ATK  {side.hp[i]} HP" + (" [guard]" if side.shield else "")


def duel(win, rival, traded, rng=random):
    d = Duel(rival, traded, rng)
    while not d.over:
        player, enemy = d.player, d.enemy
        choice = choose(win, RIVALS[rival], [d.last, "Rival: " + status(enemy),
                        "Intent: " + d.intent, "You: " + status(player)],
                        ["Strike"] + ["Inspect " + CARDS[i].name for i in player.reserve])
        if choice is None:
            if choose(win, "Leave duel?", [], ["Keep playing", "Forfeit"]) == 1:
                return False
            continue
        if choice == 0:
            d.strike()
            continue
        i = player.reserve[choice - 1]
        card = CARDS[i]
        confirm = choose(win, card.name, [f"{card.attack} ATK  {player.hp[i]} HP",
            "On entry: " + ECHO[CARDS[player.active].echo],
            "On exit: " + ECHO[card.echo]], ["Play card", "Back"])
        if confirm == 0:
            d.play(i)
    won = d.result
    choose(win, "You won!" if won else "Rival wins", [d.last], ["Return to town"])
    return won


def main(win):
    try:
        curses.curs_set(0)
    except curses.error:
        pass  # xterm-mono has no cursor visibility capability.
    win.keypad(True)
    while True:
        swapped = traded()
        pick = choose(win, "DEAD AIR TRADING CLUB", ["Port Signal, after midnight."],
                      RIVALS + ["How to play", "Leave town"])
        if pick is None or pick == 4:
            return
        if pick == 3:
            choose(win, "Club rules", ["Up/down to browse. Enter to pick. Esc for back.",
                   "Strike or swap each turn. A swap triggers the outgoing card's Echo. Defeat the rival's whole deck."], ["Back"])
        elif trade_offered(pick, duel(win, pick, swapped), swapped):
            if choose(win, "June offers a trade", ["My Marquee Moth for your Low Tide?",
                      "We'll both keep the swap for future duels."], ["Accept", "Keep Low Tide"]) == 0:
                try:
                    accept_trade()
                except OSError as exc:
                    choose(win, "Trade could not be saved", [str(exc)], ["Back"])


if __name__ == "__main__":
    curses.wrapper(main)
