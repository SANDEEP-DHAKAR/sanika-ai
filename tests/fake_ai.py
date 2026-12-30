"""A local server that speaks the OpenAI streaming format. No internet, no cost."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ERRORS = {
    "bad key": (401, "invalid_api_key"),
    "no credit": (429, "insufficient_quota"),
    "too long": (400, "context_length_exceeded"),
    "no model": (404, "model_not_found"),
    "broken": (500, None),
    "busy": (429, "rate_limit_exceeded"),
    "too big": (413, "rate_limit_exceeded"),
}


class FakeAI:
    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.keys: list[str | None] = []
        self.pieces = ["Namaste ", "Sandeep! ", "**कैसे** हैं?"]
        self.reject_thinking = False
        self.reject_tools = False
        self.full_models: set[str] = set()  # these answer that the free limit is used up
        # Prepared answers: text, a list of (tool, arguments), or "bad tool call"
        self.script: list[str | list[tuple[str, dict]]] = []
        self.uploads: list[bytes] = []
        self.languages = ["hindi"]  # what Whisper detects, one per request
        self.heard = "नमस्ते सानिका"  # what speech-to-text answers
        self.failures = 0  # answer this many requests with an error first
        self.hung_up = threading.Event()  # the app closed a slow reply
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def _json(self, status, body):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("retry-after-ms", "1")
                self.end_headers()
                self.wfile.write(data)

            def _error(self, status, code, message="secret server text"):
                self._json(status, {"error": {"message": message, "code": code, "type": "x"}})

            def _event(self, delta, finish=None):
                body = {"id": "1", "object": "chat.completion.chunk", "created": 1, "model": "m",
                        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
                self.wfile.write(f"data: {json.dumps(body)}\n\n".encode())
                self.wfile.flush()

            def _scripted(self, answer):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                if isinstance(answer, str):
                    self._event({"content": answer})
                    self._event({}, "stop")
                else:
                    for i, (name, arguments) in enumerate(answer):
                        text = json.dumps(arguments)
                        self._event({"tool_calls": [{"index": i, "id": f"call{i}", "type": "function",
                                                     "function": {"name": name, "arguments": text[:5]}}]})
                        self._event({"tool_calls": [{"index": i, "function": {"arguments": text[5:]}}]})
                    self._event({}, "tool_calls")
                self.wfile.write(b"data: [DONE]\n\n")

            def do_GET(self):
                fake.keys.append(self.headers.get("Authorization"))
                self._json(200, {"object": "list", "data": [
                    {"id": i, "object": "model", "created": 1, "owned_by": "x"} for i in ("m2", "m1")]})

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                if self.path.endswith("/audio/transcriptions"):
                    fake.uploads.append(raw)
                    fake.keys.append(self.headers.get("Authorization"))
                    if fake.heard in ERRORS:
                        return self._error(*ERRORS[fake.heard])
                    return self._json(200, {"text": fake.heard, "languages": [{"code": "hi"}], "duration": 1,
                                            "language": fake.languages[min(len(fake.uploads), len(fake.languages)) - 1]})
                body = json.loads(raw)
                fake.requests.append(body)
                fake.keys.append(self.headers.get("Authorization"))
                question = body["messages"][-1]["content"]
                if fake.failures:
                    fake.failures -= 1
                    return self._error(503, None)
                if fake.reject_thinking and "reasoning_effort" in body:
                    return self._error(400, "unsupported_parameter",
                                       "Unsupported parameter: 'reasoning_effort'")
                if fake.reject_tools and "tools" in body:
                    return self._error(400, None, "m1 does not support tools")
                if body["model"] in fake.full_models:
                    return self._error(429, "rate_limit_exceeded")
                if fake.script and fake.script[0] == "bad tool call":
                    fake.script.pop(0)
                    return self._error(400, "tool_use_failed", "Failed to call a function.")
                if fake.script:
                    return self._scripted(fake.script.pop(0))
                if question in ERRORS:
                    return self._error(*ERRORS[question])
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self._event({"role": "assistant", "content": ""})
                if question == "slow":
                    try:
                        for _ in range(300):
                            self._event({"content": "word "})
                            time.sleep(0.02)
                    except OSError:
                        fake.hung_up.set()
                    return None
                if question == "empty":
                    self._event({}, "stop")
                    return None
                for piece in fake.pieces:
                    self._event({"content": piece})
                if question != "cut":
                    self._event({}, "length" if question == "limit" else "stop")
                    self.wfile.write(b"data: [DONE]\n\n")
                return None

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_port}/v1"
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
