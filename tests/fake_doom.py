#!/usr/bin/env python3
"""A pretend Doom engine, for the shell's side of the pipe.

Says what vendor/doom/ghost.c would, without a compiler or any levels. Keys the
real game doesn't use make things happen: z hurts you (from the left), x kills
you, c finishes the level, v ends the game, b wakes something up behind you,
g finds a shotgun, n falls over with a complaint, q goes quiet for good.
"""

import json
import os
import struct
import sys
import time

HEAD = struct.Struct("<4s8B2hB2h4hBh5BH6hhB")
keep = dict(state=3, skill=0, episode=0, map=0, dead=0, automap=0, weapon=1, health=100, armor=0, ammo=50, weapons=3, kills=0, tics=0, x=0)
s = dict(keep)
once = dict(damage=0, hit=0, noise=0, where=0)
held, aim, view, message = set(), 3, 11, ""
wire_in, wire_out = sys.stdin.buffer, sys.stdout.buffer
heard = open("heard.txt", "a")


def get(n):
    data = wire_in.read(n)
    if len(data) < n:
        sys.exit(0)
    return data


def answer():
    global message
    head = HEAD.pack(b"INK1", s["state"], 3, s["skill"], s["episode"], s["map"], s["dead"], s["automap"], s["weapon"], s["health"],
                     s["armor"], 0, s["ammo"], 200, s["ammo"], 0, 0, 0, 0, s["weapons"], 0, once["damage"], once["hit"], once["noise"],
                     once["where"], 1 << once["noise"] if once["noise"] else 0, s["kills"], 5, 1, 4, 0, 1, s["tics"] // 35, 0xA3 in held)
    page = bytearray()
    for y in range(200):                                          # a post that walks across as you do, on white
        row = bytearray(b"\xff" * 40)
        row[s["x"] % 40] = 0
        if s["automap"] and y % 20 == 0:
            row = bytearray(40)
        page += row if s["state"] == 0 else b"\xff" * 40
    wire_out.write(head.ljust(96, b"\0") + message.encode().ljust(64, b"\0")[:64] + page)
    wire_out.flush()
    once.update(damage=0, hit=0, noise=0, where=0)
    message = ""


def press(k):
    global message
    c = chr(k) if k < 128 else ""
    if c == "z":
        s["health"] -= 15
        once.update(damage=15, hit=3)
    elif c == "x":
        s.update(health=-5, dead=1)
        once["damage"] = 100
    elif c == "c":
        s["state"], s["kills"] = 1, 4
    elif c == "v":
        s["state"] = 2
    elif c == "b":
        once.update(noise=10, where=2)
    elif c == "g":
        s["weapons"] |= 4
        message = "You got the shotgun!"
    elif c == "n":
        print("R_Something: the wheels came off", file=sys.stderr, flush=True)
        sys.exit(255)
    elif c == "q":
        time.sleep(60)
    elif k == 9:
        s["automap"] ^= 1
    elif k == 0xA2 and s["state"] == 1:
        s.update(state=0, map=s["map"] + 1, kills=0, tics=0)


answer()
while True:
    c = get(1)
    if c == b"T":
        n, count = get(2)
        for _ in range(count):
            down, k = get(2)
            print("down" if down else "up", k, n, file=heard, flush=True)
            if down:
                held.add(k)
                press(k)
            else:
                held.discard(k)
        if s["state"] == 0 and not s["dead"]:
            s["tics"] += n
            s["x"] += (0xAD in held) - (0xAF in held)
            if 0xA3 in held and s["ammo"]:
                s["ammo"] -= 1
    elif c == b"N":
        skill, episode, number = get(3)
        s.update(keep, state=0, skill=skill, episode=episode, map=number)
    elif c == b"S":
        slot = get(1)[0]
        if s["state"] == 0 and not s["dead"]:
            with open(f"saves/doomsav{slot}.dsg", "w") as fh:
                json.dump(s, fh)
            message = "game saved."
    elif c == b"L":
        with open(f"saves/doomsav{get(1)[0]}.dsg") as fh:
            s.update(json.load(fh))
    elif c == b"A":
        aim = get(1)[0]
        print("aim", aim, file=heard, flush=True)
    elif c == b"D":
        print("lines", get(1)[0], file=heard, flush=True)
    elif c == b"V":
        view = get(1)[0]
        print("view", view, file=heard, flush=True)
    elif c == b"Q":
        sys.exit(0)
    else:
        sys.exit(2)
    if os.path.exists("slow"):
        time.sleep(0.02)
    answer()
