"""The local web page: python3 -m app.web, then open http://127.0.0.1:8000

It runs the same pipeline as the command line (live if a key is set in the environment or .env, otherwise offline) and shows the result
with app/page.py. It listens on this computer only and never shows the key. Opening / answers the default question; ?q= asks another.
"""
import argparse
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from app.cli import DEFAULT_QUESTION
from app.llm import Client, load_env_file
from app.page import banner, md_to_html, meta_pills, page, plant_rail, render_state, trust_rail
from app.pipeline import answer, document
from app.tools import Toolbox

ROOT = Path(__file__).resolve().parent.parent


def run_parts(question, offline=False, box=None):
    """Run the pipeline once: the result, and the cards followed by the collapsed full briefing and audit trail."""
    own = box is None
    box = box or Toolbox()
    try:
        client = None if offline else Client()
        result = answer(question, box, client)
    finally:
        if own:
            box.close()
    full = md_to_html(document(result))
    return result, render_state(result, offline) + '<details><summary>Full briefing and audit trail</summary><div class="md">%s</div></details>' % full


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        params = parse_qs(url.query, keep_blank_values=True)
        if url.path not in ("", "/"):                       # a favicon or any other path runs nothing
            self.send_response(404)
            self.end_headers()
            return
        question = params["q"][0].strip() if "q" in params else DEFAULT_QUESTION
        offline = params.get("offline", ["0"])[0] == "1"
        left = right = meta = body = ""
        try:
            if question:
                result, body = run_parts(question, offline)
                left, meta, right = plant_rail(result, offline), meta_pills(result), trust_rail(result)
        except Exception as exc:                            # a setup problem is shown on the page, not as a crash
            body = banner("Could not run the agent: %s" % exc, "red", "Error")
        data = page(question, offline, body, left, right, meta).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 -m app.web", description="Supplier delay risk agent: the web page")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    load_env_file(str(ROOT / ".env"))
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
        server.daemon_threads = True                         # a slow model run must not block another tab
    except OSError as error:
        print("Could not start on port %d (%s). Use --port to pick another." % (args.port, error.strerror or error), file=sys.stderr)
        return 1
    print("Open http://127.0.0.1:%d (Ctrl+C to stop)" % args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
