import json
import os
import sys
import tempfile
import time
import unittest
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fake_servers  # noqa: E402

SRV, BASE = fake_servers.start()
os.environ["TAS_IVR_BASE"] = BASE
os.environ["TAS_HELIX_BASE"] = BASE + "/helix"
os.environ["TAS_AUTH_BASE"] = BASE + "/oauth2"

from tas import chatsearch, chatstore, clipstore  # noqa: E402
from tas.config import Config, normalize_channel  # noqa: E402
from tas.jobs import JobManager  # noqa: E402
from tas.server import App, serve  # noqa: E402
from tas.twitch import Helix  # noqa: E402


def wait(job, timeout=60):
    t = time.time()
    while job.active and time.time() - t < timeout:
        time.sleep(0.05)
    return job


class SearchBufferTests(unittest.TestCase):
    buf = fake_servers.day_text(date(2021, 8, 20))

    def s(self, text="", user="", regex=False, whole=False):
        return chatsearch._search_buffer(self.buf, text, regex, whole, user.encode(), 10000, b"forsen")

    def test_text_case_insensitive(self):
        hits = self.s("library OF ruina")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0][0], 123)
        self.assertNotIn(b"\r", hits[0][1])

    def test_channel_name_not_matched_in_line_prefix(self):
        hits = self.s("forsen")
        msgs = [chatsearch.parse_line(h[1])["message"] for h in hits]
        self.assertEqual(sorted(msgs), sorted(["check this out Library of Ruina https://youtu.be/abc forsenE", "forsen is here"]))

    def test_whole_word(self):
        hits = self.s("forsen", whole=True)
        self.assertEqual([chatsearch.parse_line(h[1])["message"] for h in hits], ["forsen is here"])

    def test_username_not_matched_as_text(self):
        # "bob" is a username on many lines but never in a message
        self.assertEqual(self.s("bob"), [])

    def test_user_only(self):
        hits = self.s(user="ALICE")
        self.assertEqual(len(hits), 75)
        self.assertTrue(all(chatsearch.parse_line(h[1])["user"] == "alice" for h in hits))

    def test_user_and_text(self):
        hits = self.s("message 4 ", user="alice")
        self.assertEqual([h[0] for h in hits], [4])

    def test_regex(self):
        hits = self.s(r"message 1\d\d on", regex=True)
        self.assertEqual(len(hits), 99)  # 100-199 minus line 123

    def test_non_ascii(self):
        buf = "[2021-01-01 00:00:00] #forsen bob: Ünïcode TEST\n".encode()
        self.assertEqual(len(chatsearch._search_buffer(buf, "ünïcode", False, False, b"", 10, b"forsen")), 1)

    def test_line_numbers(self):
        for n, line in self.s("message 2"):
            self.assertEqual(self.buf.split(b"\n")[n].rstrip(b"\r"), line)


class FtsQueryTests(unittest.TestCase):
    def test_words_and_phrase(self):
        self.assertEqual(clipstore.fts_query('library "of ruina" x-y'), '"library"* "of ruina" "x"* "y"*')

    def test_hostile(self):
        self.assertEqual(clipstore.fts_query('"'), '""')
        self.assertIn("NEAR", clipstore.fts_query("NEAR(a b)"))  # quoted, so harmless


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Config(Path(self.tmp.name))
        self.jobs = JobManager()

    def tearDown(self):
        self.tmp.cleanup()

    def test_chat_sync_resume_and_search(self):
        cdir = self.cfg.channel_dir("forsen")
        job = wait(self.jobs.start("chat-sync", "forsen", lambda j: chatstore.sync(j, "forsen", cdir, "", 2)))
        self.assertEqual(job.state, "done", job.message)
        self.assertEqual(len(chatstore.stored_days(cdir)), 5)
        self.assertEqual(chatstore.read_day(cdir, date(2021, 8, 22)), fake_servers.day_text(date(2021, 8, 22)))
        # Second run: nothing left to do
        job = wait(self.jobs.start("chat-sync", "forsen", lambda j: chatstore.sync(j, "forsen", cdir, "", 2)))
        self.assertIn("already", job.message)
        # Start date setting
        chatstore.day_path(cdir, date(2021, 8, 20)).unlink()
        job = wait(self.jobs.start("chat-sync", "forsen", lambda j: chatstore.sync(j, "forsen", cdir, "2021-08-21", 2)))
        self.assertFalse(chatstore.day_path(cdir, date(2021, 8, 20)).exists())

        q = chatsearch.Query(text="ruina", date_from="2021-08-21", date_to="2021-08-23")
        job = wait(self.jobs.start("chat-search", "forsen", lambda j: chatsearch.run(j, cdir, q)))
        self.assertEqual(job.state, "done", job.message)
        hits = job.result["hits"]
        self.assertEqual([h["day"] for h in hits], ["2021-08-23", "2021-08-22", "2021-08-21"])
        ctx = chatsearch.context(cdir, date(2021, 8, 22), hits[1]["line"], 2, 2)
        self.assertEqual(len(ctx), 5)
        self.assertTrue(ctx[2]["match"])
        self.assertIn("Ruina", ctx[2]["message"])

    def test_unknown_channel_is_friendly(self):
        cdir = self.cfg.channel_dir("nobody")
        job = wait(self.jobs.start("chat-sync", "nobody", lambda j: chatstore.sync(j, "nobody", cdir)))
        self.assertEqual(job.state, "failed")
        self.assertIn("doesn't keep chat logs", job.message)

    def test_pause_resume_stop(self):
        cdir = self.cfg.channel_dir("forsen")
        job = self.jobs.start("chat-sync", "forsen", lambda j: chatstore.sync(j, "forsen", cdir, "", 1))
        job.pause()
        time.sleep(0.5)
        self.assertEqual(job.state, "paused")
        job.resume()
        wait(job)
        self.assertEqual(job.state, "done")
        job = self.jobs.start("chat-sync", "forsen", lambda j: (j.stop(), j.checkpoint()))
        wait(job)
        self.assertEqual(job.state, "stopped")

    def test_clip_sync_splits_busy_windows(self):
        store = clipstore.ClipStore(self.cfg.channel_dir("forsen"))
        helix = Helix("id", "secret")
        job = wait(self.jobs.start("clip-sync", "forsen", lambda j: clipstore.sync(j, store, helix, "forsen")), 120)
        self.assertEqual(job.state, "done", job.message)
        self.assertEqual(store.count(), len(fake_servers.CLIPS))
        r = store.search("ruina")
        self.assertEqual(r["total"], 1)
        self.assertEqual(r["clips"][0]["game"], "Just Chatting")
        self.assertEqual(store.search("busy clip", date_from="2021-09-01", date_to="2021-09-01")["total"], 2500)
        vod = store.vod_at(datetime(2021, 8, 21, 1, 2, 3, tzinfo=timezone.utc))
        self.assertEqual(vod["url"], "https://www.twitch.tv/videos/999?t=1h2m3s")
        self.assertIsNone(store.vod_at(datetime(2021, 8, 22, 1, tzinfo=timezone.utc)))
        # Second run only rechecks recent weeks and adds nothing
        job = wait(self.jobs.start("clip-sync", "forsen", lambda j: clipstore.sync(j, store, helix, "forsen")), 120)
        self.assertIn("(0 new)", job.message)

    def test_bad_keys_are_friendly(self):
        store = clipstore.ClipStore(self.cfg.channel_dir("forsen"))
        job = wait(self.jobs.start("clip-sync", "forsen",
                                   lambda j: clipstore.sync(j, store, Helix("id", "bad"), "forsen")))
        self.assertEqual(job.state, "failed")
        self.assertIn("didn't accept your Client ID", job.message)


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = App(Config(Path(cls.tmp.name)))
        cls.httpd = serve(cls.app, 0)
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.tmp.cleanup()

    def call(self, path, body=None, headers=None):
        h = {"Content-Type": "application/json"}
        if body is not None:
            h["X-TAS"] = "1"
        h.update(headers or {})
        req = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(),
                                     headers=h, method="GET" if body is None else "POST")
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())

    def test_page_and_state(self):
        with urllib.request.urlopen(self.base + "/", timeout=10) as r:
            self.assertIn(b"Twitch Archive Search", r.read())
        st = self.call("/api/state")
        self.assertTrue(st["ok"])
        self.assertEqual(st["data"]["settings"]["channels"], ["forsen"])

    def test_post_needs_header(self):
        req = urllib.request.Request(self.base + "/api/quit", data=b"{}", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(e.exception.code, 403)
        self.assertFalse(self.app.quit_event.is_set())

    def test_settings_and_clip_keys(self):
        self.call("/api/settings", {"channels": ["forsen"], "twitch_client_id": "", "clear_secret": True})
        r = self.call("/api/clips/sync", {"channel": "forsen"})
        self.assertFalse(r["ok"])
        self.assertIn("Twitch app keys", r["error"])
        r = self.call("/api/settings", {"channels": ["forsen", "https://www.twitch.tv/XQC", "bad name!"]})
        self.assertFalse(r["ok"])
        r = self.call("/api/settings", {"channels": ["forsen", "https://www.twitch.tv/XQC"],
                                        "twitch_client_id": "id", "twitch_client_secret": "secret"})
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["data"]["settings"]["channels"], ["forsen", "xqc"])
        self.assertTrue(r["data"]["settings"]["has_secret"])
        self.assertNotIn("secret", json.dumps(r["data"]["settings"]).replace("has_secret", ""))
        # Empty secret keeps the saved one
        r = self.call("/api/settings", {"channels": ["forsen"], "twitch_client_secret": ""})
        self.assertTrue(r["data"]["settings"]["has_secret"])

    def test_full_flow(self):
        self.call("/api/settings", {"channels": ["forsen"], "twitch_client_id": "id", "twitch_client_secret": "secret"})
        self.assertTrue(self.call("/api/chat/sync", {"channel": "forsen"})["ok"])
        self.assertTrue(self.call("/api/clips/sync", {"channel": "forsen"})["ok"])
        for _ in range(600):
            st = self.call("/api/state")["data"]["channels"][0]["jobs"]
            if all(j and j["state"] not in ("running", "paused") for j in st.values()):
                break
            time.sleep(0.1)
        self.assertEqual(st["chat-sync"]["state"], "done")
        self.assertEqual(st["clip-sync"]["state"], "done")
        r = self.call("/api/chat/search", {"channel": "forsen", "text": "ruina", "order": "oldest"})
        self.assertTrue(r["ok"], r)
        for _ in range(100):
            s = self.call("/api/chat/search?channel=forsen")["data"]
            if s["state"] == "done":
                break
            time.sleep(0.1)
        self.assertEqual(s["total_hits"], 5)
        self.assertEqual(s["hits"][0]["day"], "2021-08-20")
        self.assertEqual(s["hits"][1]["vod"]["id"], "999")  # 2021-08-21 02:03 is inside the fake VOD
        ctx = self.call(f"/api/chat/context?channel=forsen&day=2021-08-20&line={s['hits'][0]['line']}")
        self.assertTrue(ctx["ok"])
        r = self.call("/api/clips/search?channel=forsen&text=ruina")
        self.assertEqual(r["data"]["total"], 1)
        r = self.call("/api/chat/usersearch?channel=forsen&user=supibot&text=ruina")
        self.assertEqual(r["data"]["total_hits"], 5)
        r = self.call("/api/chat/usersearch?channel=forsen&user=alice&text=zzzz")
        self.assertEqual(r["data"]["total_hits"], 0)
        r = self.call("/api/chat/search", {"channel": "forsen", "text": "", "user": ""})
        self.assertFalse(r["ok"])
        r = self.call("/api/chat/search", {"channel": "forsen", "text": "(", "regex": True})
        self.assertIn("mistake", r["error"])


class ConfigTests(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(normalize_channel(" https://www.twitch.tv/Forsen/videos "), "forsen")
        self.assertEqual(normalize_channel("#Forsen"), "forsen")


if __name__ == "__main__":
    unittest.main()
