#!/usr/bin/env python3
"""Tiny OpenAI-compatible mock server for checking the harness end to end
without a real model.

  python3 harness/mock_server.py --solution reference/ledgerline.py [--broken some_buggy.py]

The first turn of each conversation answers with --broken (if given), any later
turn (a repair request) answers with --solution. Responses are streamed as SSE
with a short fake reasoning section and a usage chunk.
"""
import argparse
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def make_handler(args):
    good = Path(args.solution).read_text(encoding="utf-8")
    bad = Path(args.broken).read_text(encoding="utf-8") if args.broken else good

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            if not self.path.rstrip("/").endswith("/chat/completions"):
                self.send_error(404)
                return
            if args.api_key and self.headers.get("Authorization") != f"Bearer {args.api_key}":
                self.send_error(401)
                return
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            turns = sum(1 for m in body.get("messages", []) if m.get("role") == "user")
            code = bad if turns <= 1 else good
            text = f"Here is the implementation.\n\n```python\n{code}```\n"
            reasoning = "Let me plan the tokenizer, parser, evaluator and dependency graph first."
            prompt_tokens = sum(len(m.get("content", "")) for m in body["messages"]) // 4
            pieces = [text[i:i + 16] for i in range(0, len(text), 16)]
            if not body.get("stream"):
                payload = {"choices": [{"index": 0, "finish_reason": "stop",
                                        "message": {"role": "assistant", "content": text,
                                                    "reasoning_content": reasoning}}],
                           "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": len(pieces)}}
                data = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()

            def send(obj):
                self.wfile.write(b"data: " + json.dumps(obj).encode() + b"\n\n")
                self.wfile.flush()

            time.sleep(args.prefill_delay)
            for word in reasoning.split(" "):
                send({"choices": [{"index": 0, "delta": {"reasoning_content": word + " "}}]})
            for p in pieces:
                send({"choices": [{"index": 0, "delta": {"content": p}}]})
                if args.tps:
                    time.sleep(1.0 / args.tps)
            send({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
            if (body.get("stream_options") or {}).get("include_usage"):
                send({"choices": [], "usage": {"prompt_tokens": prompt_tokens,
                                               "completion_tokens": len(pieces) + len(reasoning.split(" "))}})
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

    return Handler


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--solution", required=True)
    p.add_argument("--broken", default="")
    p.add_argument("--port", type=int, default=8099)
    p.add_argument("--api-key", default="")
    p.add_argument("--tps", type=float, default=0, help="simulated decode tokens/s (0 = as fast as possible)")
    p.add_argument("--prefill-delay", type=float, default=0.2)
    args = p.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(args))
    print(f"mock server on http://127.0.0.1:{args.port}/v1")
    server.serve_forever()


if __name__ == "__main__":
    main()
