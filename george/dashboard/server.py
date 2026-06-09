"""
Minimal local web dashboard for George briefings.

Serves the latest briefing as a styled HTML page.
Usage:
    python dashboard/server.py          # default port 8765
    python dashboard/server.py --port 9000
"""

import argparse
import logging
import re
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

logger = logging.getLogger(__name__)

_BRIEFINGS_DIR = Path(__file__).parent.parent / "briefings"


def _get_latest_briefing() -> tuple[str, str]:
    """Return (filename, markdown_content) for the most recent briefing."""
    files = sorted(_BRIEFINGS_DIR.glob("george_briefing_*.md"), reverse=True)
    if not files:
        return "No briefing yet", "# No briefing generated yet\n\nRun `python main.py` to generate your first briefing."
    latest = files[0]
    return latest.name, latest.read_text(encoding="utf-8")


def _md_to_html(md: str) -> str:
    """
    Convert Markdown to HTML. Uses the markdown library if available,
    otherwise applies basic regex transforms as a fallback.
    """
    try:
        import markdown
        return markdown.markdown(md, extensions=["tables", "nl2br"])
    except ImportError:
        pass

    # Minimal fallback
    html = md
    html = re.sub(r"^### (.+)$", r"<h3>\1</h3>", html, flags=re.MULTILINE)
    html = re.sub(r"^## (.+)$", r"<h2>\1</h2>", html, flags=re.MULTILINE)
    html = re.sub(r"^# (.+)$", r"<h1>\1</h1>", html, flags=re.MULTILINE)
    html = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", html)
    html = re.sub(r"\*(.+?)\*", r"<em>\1</em>", html)
    html = re.sub(r"^- (.+)$", r"<li>\1</li>", html, flags=re.MULTILINE)
    html = html.replace("\n\n", "</p><p>")
    return f"<p>{html}</p>"


_HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>George — Daily Briefing</title>
  <style>
    :root {{
      --bg: #0f1117;
      --card: #1a1d27;
      --accent: #6c63ff;
      --text: #e2e8f0;
      --muted: #94a3b8;
      --border: #2d3748;
      --overdue: #f56565;
      --warn: #ed8936;
      --ok: #68d391;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 15px;
      line-height: 1.6;
      padding: 2rem 1rem;
    }}
    .container {{ max-width: 860px; margin: 0 auto; }}
    header {{
      display: flex;
      align-items: center;
      gap: 1rem;
      margin-bottom: 2rem;
      padding-bottom: 1rem;
      border-bottom: 1px solid var(--border);
    }}
    header h1 {{ font-size: 1.6rem; color: var(--accent); }}
    header span {{ font-size: 0.85rem; color: var(--muted); }}
    .card {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1.5rem;
      margin-bottom: 1.2rem;
    }}
    h1, h2, h3 {{ color: var(--accent); margin: 1rem 0 0.5rem; }}
    h2 {{ font-size: 1.1rem; border-left: 3px solid var(--accent); padding-left: 0.6rem; }}
    p {{ margin: 0.4rem 0; color: var(--text); }}
    ul, ol {{ padding-left: 1.4rem; margin: 0.4rem 0; }}
    li {{ margin: 0.25rem 0; }}
    table {{ width: 100%; border-collapse: collapse; margin: 0.6rem 0; font-size: 0.9rem; }}
    th {{ background: var(--border); padding: 0.4rem 0.6rem; text-align: left; color: var(--muted); }}
    td {{ padding: 0.4rem 0.6rem; border-top: 1px solid var(--border); }}
    code {{ background: var(--border); padding: 0.1rem 0.4rem; border-radius: 4px; font-size: 0.85rem; }}
    strong {{ color: var(--ok); }}
    .refresh-btn {{
      display: inline-block;
      margin-top: 1.5rem;
      padding: 0.5rem 1.2rem;
      background: var(--accent);
      color: #fff;
      border: none;
      border-radius: 6px;
      cursor: pointer;
      font-size: 0.9rem;
      text-decoration: none;
    }}
    .refresh-btn:hover {{ opacity: 0.85; }}
    footer {{ margin-top: 2rem; color: var(--muted); font-size: 0.8rem; text-align: center; }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>George</h1>
        <span>Personal Academic Assistant · {filename}</span>
      </div>
    </header>
    <div class="card">
      {content}
    </div>
    <a class="refresh-btn" href="/">Refresh</a>
    <footer>George — running locally · <a href="/briefings" style="color:var(--accent)">All briefings</a></footer>
  </div>
</body>
</html>
"""

_LISTING_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>George — All Briefings</title>
  <style>
    body {{ background:#0f1117; color:#e2e8f0; font-family:sans-serif; padding:2rem; }}
    a {{ color:#6c63ff; }}
    li {{ margin:0.3rem 0; }}
  </style>
</head>
<body>
  <h1 style="color:#6c63ff">All Briefings</h1>
  <ul>
    {items}
  </ul>
  <p><a href="/">← Latest</a></p>
</body>
</html>
"""


class GeorgeHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # Suppress default access log

    def do_GET(self):
        if self.path == "/" or self.path == "/index.html":
            self._serve_latest()
        elif self.path == "/briefings":
            self._serve_listing()
        elif self.path.startswith("/briefings/"):
            filename = self.path.split("/")[-1]
            self._serve_file(filename)
        else:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"Not found")

    def _serve_latest(self):
        filename, md = _get_latest_briefing()
        html_content = _md_to_html(md)
        page = _HTML_TEMPLATE.format(filename=filename, content=html_content)
        self._write_html(page)

    def _serve_listing(self):
        files = sorted(_BRIEFINGS_DIR.glob("george_briefing_*.md"), reverse=True)
        items = "\n".join(
            f'<li><a href="/briefings/{f.name}">{f.name}</a></li>' for f in files
        ) or "<li>No briefings yet.</li>"
        page = _LISTING_TEMPLATE.format(items=items)
        self._write_html(page)

    def _serve_file(self, filename: str):
        # Sanitise: only allow alphanumeric, underscore, hyphen, dot
        import re as _re
        if not _re.match(r'^[\w\-. ]+\.md$', filename):
            self.send_response(400)
            self.end_headers()
            return
        path = _BRIEFINGS_DIR / filename
        if not path.exists():
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"File not found")
            return
        md = path.read_text(encoding="utf-8")
        page = _HTML_TEMPLATE.format(filename=filename, content=_md_to_html(md))
        self._write_html(page)

    def _write_html(self, html: str):
        body = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def run(port: int = 8765):
    server = HTTPServer(("127.0.0.1", port), GeorgeHandler)
    print(f"George dashboard running at http://127.0.0.1:{port}/")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDashboard stopped.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="George local dashboard")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    run(args.port)
