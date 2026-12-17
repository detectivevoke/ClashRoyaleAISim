"""tools/live_viewer.py --public-port: what somebody with, and without, the link can do."""

import json
import os
import socket
import sys
import threading
import time
import unittest
from http.client import HTTPConnection, HTTPException
from urllib.parse import quote, urlencode

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..")
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "tools")]

import live_viewer as V  # noqa: E402

KEY = "test-key-for-the-public-page"
GAME = {"ai": "noop", "mine": "Log Bait", "theirs": "Hog 2.8 Cycle", "seed": 3, "speed": 1}


class PublicPlayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        V.PublicHandler.key = KEY
        cls.srv = V.PublicServer(("127.0.0.1", 0))
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        self._clear()
        self.addCleanup(self._clear)

    def _clear(self):
        saved = os.path.join(V.ROOT, "recordings")
        for j in V.JOBS.values():
            j.stop = True
        for j in V.JOBS.values():
            until = time.time() + 20
            while j.frames and not j.done and time.time() < until:
                time.sleep(0.02)
            if getattr(j, "saved", None):                  # a test leaves no game behind
                os.remove(os.path.join(saved, j.saved))
        V.JOBS.clear()
        V.PublicHandler.playing = [None, None, 0.0]

    def get(self, path, cookie="", **q):
        c = HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=20)
        c.request("GET", path + ("?" + urlencode(q) if q else ""), headers={"Cookie": cookie} if cookie else {})
        r = c.getresponse()
        body = r.read().decode("utf8")
        c.close()
        return r, body

    def enter(self):
        r, _ = self.get("/", key=KEY)
        self.assertEqual((r.status, r.getheader("Location")), (303, "/"))
        return "; ".join(v.partition(";")[0] for k, v in r.getheaders() if k == "Set-Cookie")

    def test_nothing_opens_without_the_key(self):
        for path in ("/", "/play", "/watch", "/api/options", "/api/recordings", "/api/play/start", "/api/frames"):
            for cookie in ("", "key=", "key=wrong", "key=" + KEY[:-1]):
                self.assertEqual(self.get(path, cookie)[0].status, 403, path)
        self.assertEqual(self.get("/", key="wrong")[0].status, 403)
        self.assertEqual(self.get("/", key="\u00e9")[0].status, 403)

    def test_only_listed_players_and_decks(self):
        me = self.enter()
        self.assertIn("Play against", self.get("/", me)[1])
        for change in ({"ai": "mcts:C:/secret.pt@1"}, {"ai": "decision:http:source=broad"}, {"ai": ""},
                       {"mine": "Knight,Knight,Knight,Knight,Knight,Knight,Knight,Knight"}, {"speed": "1000"},
                       {"speed": "nan"}):
            self.assertIn("error", json.loads(self.get("/api/play/start", me, **{**GAME, **change})[1]), change)
        for path in ("/watch", "/api/start", "/api/nothing"):
            self.assertIn("error", json.loads(self.get(path, me)[1]), path)
        self.assertFalse(V.JOBS)

    def test_errors_tell_nothing_about_this_machine(self):
        me = self.enter()
        self.assertEqual(self.get("/api/recordings", me)[1], "[]")
        for name in ("../../tools/live_viewer.py", "20261216-104626_you_vs_hard_bait.json"):
            body = self.get("/api/recording?name=" + quote(name), me)[1]
            self.assertEqual(list(json.loads(body)), ["error"])
        r, body = self.get("/api/play/start", me, **{**GAME, "seed": "x"})
        self.assertNotIn("Traceback", body)

    def test_one_game_at_a_time_and_only_its_player_touches_it(self):
        me, other = self.enter(), self.enter()
        self.assertNotEqual(me, other)
        job = json.loads(self.get("/api/play/start", me, **GAME)[1])["job"]
        self.assertIn("frames", json.loads(self.get("/api/frames", me, job=job, wait=2)[1]))
        self.assertIn("Somebody", json.loads(self.get("/api/play/start", other, **GAME)[1])["error"])
        for path in ("/api/frames", "/api/play/where", "/api/play/act", "/api/play/cancel"):
            self.assertIn("error", json.loads(self.get(path, other, job=job, slot=0, x=9000, y=9000)[1]), path)
        again = json.loads(self.get("/api/play/start", me, **GAME)[1])         # a rematch is fine
        self.assertNotEqual(again["job"], job)
        self.assertTrue(V.JOBS[again["job"]].meta["public"])

    def test_a_flood_of_connections_is_cut_off(self):
        held = [socket.create_connection(self.srv.server_address) for _ in range(self.srv.ROOM + 10)]
        try:
            time.sleep(0.5)
            with self.assertRaises((ConnectionError, HTTPException, TimeoutError)):
                self.get("/")
        finally:
            for s in held:
                s.close()
        time.sleep(0.5)
        self.assertEqual(self.get("/")[0].status, 403)         # and there is room again

    def test_the_owners_game_is_not_interrupted(self):
        mine = V.PlayJob("noop", "Log Bait", "Hog 2.8 Cycle", 3, False, 1)
        mine.asked = time.time()
        V.JOBS["7"] = mine
        self.assertIn("Somebody", json.loads(self.get("/api/play/start", self.enter(), **GAME)[1])["error"])
        self.assertFalse(mine.stop)


if __name__ == "__main__":
    unittest.main()
