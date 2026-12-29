import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from gpx2rally import download

BODY = bytes(range(100))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        first, last = 0, len(BODY) - 1
        wanted = self.headers.get("Range")
        if wanted and "norange" not in self.path:
            first, last = map(int, wanted.removeprefix("bytes=").split("-"))
            self.send_response(206)
        else:
            self.send_response(503 if "broken" in self.path else 200)
        self.reply(BODY[first : last + 1])

    def do_POST(self):
        self.send_response(200)
        self.reply(self.rfile.read(int(self.headers["Content-Length"])))

    def reply(self, body):
        self.server.seen.append((self.path, self.headers["User-Agent"]))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


class Tests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.seen = []
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}/"

    def test_fetch(self):
        self.assertEqual(download.fetch(self.url + "?", 5, {"a": "é", "b": 2}), BODY)
        self.assertEqual(self.server.seen, [("/?a=%C3%A9&b=2", download.AGENT)])
        self.assertEqual(download.fetch(self.url, 5, form={"data": "x y"}), b"data=x+y")
        self.assertEqual(download.fetch(self.url, 5, limit=7), BODY[:7])

    def test_byte_range(self):
        self.assertEqual(download.fetch(self.url, 5, byte_range=(10, 20)), BODY[10:20])
        with self.assertRaises(ValueError):  # the whole file (200 MB) would come instead
            download.fetch(self.url + "norange", 5, byte_range=(10, 20))

    def test_retry(self):
        calls = []

        def request(attempt, timeout):
            calls.append((attempt, timeout))
            if attempt < 2:
                raise ValueError("bad answer")
            return "ok"

        with mock.patch.object(download.time, "sleep") as sleep:
            self.assertEqual(download.retry(request, (5, 6, 7, 8)), "ok")
        self.assertEqual(calls, [(0, 5), (1, 6), (2, 7)])
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [1, 2])

    def test_failure(self):
        with mock.patch.object(download.time, "sleep"), self.assertRaisesRegex(
            ConnectionError, r"^en panne \(.*503.*\)$"
        ):
            download.retry(lambda _, t: download.fetch(self.url + "broken", t), (5, 5), "en panne ({})")
        self.assertEqual(len(self.server.seen), 2)


if __name__ == "__main__":
    unittest.main()
