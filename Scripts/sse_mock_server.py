#!/usr/bin/env python3
"""Локальный мок OpenAI-совместимого SSE endpoint для интеграционной проверки потока.

Запуск: python3 Scripts/sse_mock_server.py [port]
Эндпоинт: POST /v1/chat/completions  → text/event-stream (по частям, как настоящие провайдеры).
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8091

PIECES = ["Привет! ", "Я — ", "VISION ", "AI. ", "Готов ", "помогать."]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # тихий режим
        pass

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b'{"error":{"message":"not found"}}')
            return

        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        if body.get("model") != "test-model":
            self.send_response(400)
            self.end_headers()
            self.wfile.write(json.dumps(
                {"error": {"message": f"unknown model {body.get('model')}"}}).encode())
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        for piece in PIECES:
            chunk = {"choices": [{"delta": {"content": piece}}]}
            self.wfile.write(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode("utf-8"))
            self.wfile.flush()

        usage = {"choices": [],
                 "usage": {"prompt_tokens": 12, "completion_tokens": 42}}
        self.wfile.write(f"data: {json.dumps(usage)}\n\n".encode("utf-8"))
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"SSE mock on http://127.0.0.1:{PORT}/v1/chat/completions", flush=True)
    server.serve_forever()
