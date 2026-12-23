"""The client must resend with the SAME Idempotency-Key. Uses a tiny local stub server, no database."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app import client


@pytest.fixture
def stub(monkeypatch):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        replies = []          # status codes to give, in order; 0 = drop the connection

        def do_POST(self):
            seen.append(self.headers.get("Idempotency-Key"))
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            code = self.replies.pop(0) if self.replies else 201
            if code == 0:
                self.connection.close()
                return
            self.send_response(code)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(client, "API", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(client.time, "sleep", lambda s: None)
    yield Handler, seen
    server.shutdown()


def test_resends_use_the_same_key(stub):
    handler, seen = stub
    handler.replies = [503, 0, 502]
    r, resends = client.send("POST", "/transfers", "key-1", json={})
    assert r.status_code == 201 and resends == 3
    assert seen == ["key-1"] * 4


def test_client_errors_are_not_resent(stub):
    handler, seen = stub
    handler.replies = [422]
    r, resends = client.send("POST", "/transfers", "key-2", json={})
    assert r.status_code == 422 and resends == 0 and len(seen) == 1


def test_gives_up_after_tries(stub):
    handler, seen = stub
    handler.replies = [503] * 10
    r, resends = client.send("POST", "/transfers", "key-3", tries=3, json={})
    assert r.status_code == 503 and resends == 2 and len(seen) == 3
