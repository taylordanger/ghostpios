#!/usr/bin/env python3
"""All the tests, or some of them.

  python3 tests/run.py                  everything, one after another
  python3 tests/run.py shell tough      tests/test_shell.py and tests/test_tough.py
  python3 tests/run.py --quick          the ones that don't build a game's engine first
  python3 tests/run.py --share 2/4      the second of four shares (GitHub does all four at once)

Every file is a program of its own and can be run by itself. A few of them time
things, which a busy machine can't always keep up with, so one that fails gets a
second go before it counts. It says so when that's what happened.
"""

import argparse
import glob
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
# About how many seconds they take, for sharing them out. Anything else is quick.
SECONDS = {"turbo": 290, "super": 90, "glide": 60, "after_hours": 55, "tough": 55, "doom": 50, "boo": 50, "field_kit": 35, "bluetooth": 30, "web": 30, "dual_screen": 30,
           "shell_mouse": 27, "club_online": 21, "shell": 20, "club_engine": 17, "more_apps": 17, "updates": 12, "inbox": 10, "wizard": 8, "input_bridge": 7}
ENGINES = {"turbo", "super", "doom", "boo"}
LONGEST_S = 900
CI = os.environ.get("GITHUB_ACTIONS") == "true"


def share(names, which, of):
    """The files for one share: the longest ones first, each to whoever has least to do."""
    piles = [[0, []] for _ in range(of)]
    for n in sorted(names, key=lambda n: (-SECONDS.get(n, 3), n)):
        pile = min(piles, key=lambda p: p[0])
        pile[0] += SECONDS.get(n, 3)
        pile[1].append(n)
    return piles[which - 1][1]


def run(name):
    """(did it pass, seconds, what it said)"""
    t0 = time.monotonic()
    try:
        r = subprocess.run([sys.executable, os.path.join(HERE, f"test_{name}.py")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           stdin=subprocess.DEVNULL, timeout=LONGEST_S, cwd=os.path.dirname(HERE))
        code, said = r.returncode, r.stdout
    except subprocess.TimeoutExpired as exc:
        code, said = "it never finished", exc.stdout or b""
    return code == 0, time.monotonic() - t0, said.decode("utf-8", "replace") + (f"\n[{code}]" if code else "")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("names", nargs="*")
    p.add_argument("--share", default="1/1")
    p.add_argument("--quick", action="store_true")
    p.add_argument("--list", action="store_true", help="only say which ones it'd be")
    args = p.parse_args()
    every = sorted(os.path.basename(f)[5:-3] for f in glob.glob(os.path.join(HERE, "test_*.py")))
    names = [n.removeprefix("test_").removesuffix(".py") for n in map(os.path.basename, args.names)] or every
    unknown = [n for n in names if n not in every]
    if unknown:
        p.error(f"there's no {', '.join(unknown)}. There's {', '.join(every)}")
    if args.quick:
        names = [n for n in names if n not in ENGINES]
    which, of = map(int, args.share.split("/"))
    names = share(names, which, of)
    if args.list:
        print(" ".join(names))
        return 0
    table, bad = [], 0
    for n in names:
        ok, took, said = run(n)
        left = [ln[4:].lstrip(": ") for ln in said.splitlines() if ln.startswith("skip")]
        how = "passed" if not left else ("skipped" if said.strip().startswith("skip") else "passed, but for") + ": " + "; ".join(left)
        if not ok:
            first = [ln for ln in said.splitlines() if ln.startswith("FAIL")] or said.splitlines()[-3:]
            again, more, said2 = run(n)
            took += more
            how = "passed the second time (" + "; ".join(first)[:200] + ")" if again else "FAILED"
            ok, said = again, said if again else said2
        bad += not ok
        table.append((n, how, took))
        print(f"{'ok  ' if ok else 'FAIL'} {n:14} {took:5.0f}s  {how}", flush=True)
        if not ok or how.startswith("passed the"):
            if CI:
                print(f"::group::what {n} said")
            print(said if CI else "\n".join(ln for ln in said.splitlines() if not ln.startswith("ok"))[-6000:], flush=True)
            if CI:
                print("::endgroup::")
                print(f"::{'warning' if ok else 'error'} file=tests/test_{n}.py::{n}: {how if ok else '; '.join([ln for ln in said.splitlines() if ln.startswith('FAIL')][:5]) or 'it fell over'}", flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write("| test | | seconds |\n|---|---|---|\n" + "".join(f"| {n} | {how.replace('|', '/')} | {took:.0f} |\n" for n, how, took in table) + "\n")
    print(f"\n{len(names) - bad} of {len(names)} passed" + (f", {bad} FAILED" if bad else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
