"""Start the built app, check that it answers and can search, then quit it. Used by CI."""
import json
import subprocess
import sys
import tempfile
import time
import urllib.request

exe = sys.argv[1]
base = "http://127.0.0.1:48765"
with tempfile.TemporaryDirectory() as data:
    import os
    import zstandard
    day = os.path.join(data, "channels", "forsen", "chat", "2021")
    os.makedirs(day)
    with open(os.path.join(day, "2021-08-20.txt.zst"), "wb") as f:
        f.write(zstandard.ZstdCompressor().compress(b"[2021-08-20 10:00:00] #forsen bob: hello there\n"))
    env = {**__import__("os").environ, "TAS_DATA_DIR": data}
    proc = subprocess.Popen([exe, "--no-browser"], env=env)
    try:
        for _ in range(60):
            try:
                with urllib.request.urlopen(base + "/api/ping", timeout=2) as r:
                    assert json.loads(r.read())["app"] == "Twitch Archive Search"
                break
            except Exception:
                time.sleep(1)
        else:
            sys.exit("The app didn't start")
        with urllib.request.urlopen(base + "/", timeout=5) as r:
            assert b"Twitch Archive Search" in r.read(), "page missing"

        def post(path, body):
            req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                         headers={"X-TAS": "1", "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.loads(r.read())

        # A search runs in worker processes, which is what breaks most often in packaged apps
        assert post("/api/chat/search", {"channel": "forsen", "text": "hello"})["ok"]
        for _ in range(30):
            with urllib.request.urlopen(base + "/api/chat/search?channel=forsen", timeout=5) as r:
                st = json.loads(r.read())["data"]
            if st["state"] != "running":
                break
            time.sleep(0.5)
        assert st["state"] == "done", st
        assert st["total_hits"] == 1, st
        post("/api/quit", {})
        proc.wait(timeout=30)
        print("Smoke test passed")
    finally:
        if proc.poll() is None:
            proc.kill()
