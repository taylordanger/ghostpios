"""GhostPiOS in Raspberry Pi Imager's list (image/imager-list.py): the file on the website,
and the one a release makes from its images."""

import hashlib
import json
import lzma
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "image", "imager-list.py")
# Every OS entry must have these, says Imager's schema (doc/json-schema/os-list-schema.json).
NEEDED = {"name", "description", "icon", "url", "extract_size", "extract_sha256", "image_download_size", "release_date", "devices"}


def run(*args, path=None):
    env = {k: v for k, v in os.environ.items() if k != "GITHUB_REPOSITORY"}
    if path is not None:
        env["PATH"] = path
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, env=env)


class ImagerList(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp(prefix="imager-")
        self.addCleanup(shutil.rmtree, self.out)
        self.cards = {}
        for name, card in [("ghostpios-2026-12-31-desktop.img.xz", b"desktop " * 50000),
                           ("ghostpios-2026-12-31-shell.img.xz", os.urandom(300000)),
                           ("ghostpios-2026-12-31-shell-waveshare-4in2-v2.img.xz", b"a test build, not for the list")]:
            packed = lzma.compress(card)
            with open(os.path.join(self.out, name), "wb") as fh:
                fh.write(packed)
            with open(os.path.join(self.out, name + ".sha256"), "w") as fh:
                fh.write(f"{hashlib.sha256(packed).hexdigest()}  {name}\n")
            self.cards[name] = (card, packed)
        with open(os.path.join(self.out, "ghostpios-1.2.3.tar.gz"), "wb") as fh:
            fh.write(b"the update")

    def made(self, path=None):
        r = run(self.out, "v1.2.3", path=path)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.out, "rpi-imager.json")) as fh:
            return json.load(fh)

    def test_the_website_file_is_what_the_script_says(self):
        r = run("--repository")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(ROOT, "docs", "rpi-imager.json")) as fh:
            self.assertEqual(fh.read(), r.stdout, "run: python3 image/imager-list.py --repository > docs/rpi-imager.json")
        data = json.loads(r.stdout)
        [entry] = data["os_list"]
        self.assertEqual(entry["subitems_url"], "https://github.com/taylordanger/ghostpios/releases/latest/download/rpi-imager.json")
        self.assertTrue(all({"name", "description", "tags"} <= set(d) for d in data["imager"]["devices"]))
        self.assertEqual([d["name"] for d in data["imager"]["devices"] if d.get("default")], ["Raspberry Pi 5"])

    def test_a_release_lists_its_two_images(self):
        data = self.made()
        self.assertEqual(set(data), {"os_list"})
        shell, desktop = data["os_list"]
        self.assertEqual((shell["name"], desktop["name"]), ("GhostPiOS", "GhostPiOS Desktop"))
        for entry, name in [(shell, "ghostpios-2026-12-31-shell.img.xz"), (desktop, "ghostpios-2026-12-31-desktop.img.xz")]:
            card, packed = self.cards[name]
            self.assertLessEqual(NEEDED, set(entry))
            self.assertEqual(entry["url"], f"https://github.com/taylordanger/ghostpios/releases/download/v1.2.3/{name}")
            self.assertEqual((entry["extract_size"], entry["extract_sha256"]), (len(card), hashlib.sha256(card).hexdigest()))
            self.assertEqual((entry["image_download_size"], entry["image_download_sha256"]), (len(packed), hashlib.sha256(packed).hexdigest()))
            self.assertEqual(entry["release_date"], "2026-12-31")
            self.assertEqual(entry["init_format"], "none")
            self.assertTrue(entry["icon"].startswith("https://") and entry["website"].startswith("https://"))
        offered = {t for d in json.loads(run("--repository").stdout)["imager"]["devices"] for t in d["tags"]}
        self.assertLessEqual(set(shell["devices"]), offered, "a Pi the website's list doesn't offer")

    def test_without_xz_it_comes_out_the_same(self):
        self.assertEqual(self.made(path=""), self.made())

    def test_an_image_that_isnt_what_its_checksum_says(self):
        with open(os.path.join(self.out, "ghostpios-2026-12-31-shell.img.xz"), "ab") as fh:
            fh.write(b"\0")
        r = run(self.out, "v1.2.3")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("isn't what", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.out, "rpi-imager.json")))

    def test_nothing_to_list(self):
        empty = tempfile.mkdtemp(prefix="imager-")
        self.addCleanup(shutil.rmtree, empty)
        self.assertNotEqual(run(empty, "v1.2.3").returncode, 0)
        self.assertNotEqual(run(self.out, "1.2.3").returncode, 0)

    def test_every_release_makes_one(self):
        with open(os.path.join(ROOT, ".github", "workflows", "ghostpios.yml")) as fh:
            flow = fh.read()
        release = flow[flow.index("\n  release:"):]
        made = release.index("python3 image/imager-list.py out")
        self.assertLess(release.index("sha256sum -c"), made)
        self.assertLess(made, release.index("softprops/action-gh-release"))


if __name__ == "__main__":
    unittest.main()
