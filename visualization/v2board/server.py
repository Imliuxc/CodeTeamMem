"""Loopback-only GET server, intentionally no mutation handlers."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from .store import Store


def make_server(repo, port=8765):
    store = Store(repo)
    static = Path(__file__).parent / 'static'

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            url = urlsplit(self.path)
            args = {k: v[0] for k, v in parse_qs(url.query).items()}
            try:
                with store.lock:
                    if url.path == '/api/overview':
                        value = store.overview()
                    elif url.path == '/api/jobs':
                        value = store.jobs()
                    elif url.path == '/api/job':
                        value = {'text': store.job_text(args['job'])}
                    elif url.path in ('/api/stage1', '/api/stage2', '/api/call', '/api/files', '/api/file'):
                        v = store.version(args['project'], args['version'])
                        if url.path == '/api/files':
                            value = store.files(v)
                        elif url.path == '/api/file':
                            value = store.file(v, args['name'])
                        else:
                            case = args['case']
                            value = (store.call(v, case, args['id']) if url.path == '/api/call' else
                                     store.stage1(v, case) if url.path == '/api/stage1' else store.stage2(v, case))
                    elif url.path in ('/', '/app.js', '/style.css'):
                        filename = {'/': 'index.html', '/app.js': 'app.js', '/style.css': 'style.css'}[url.path]
                        mime = {'/': 'text/html', '/app.js': 'text/javascript', '/style.css': 'text/css'}[url.path]
                        return self.send_body(200, (static / filename).read_bytes(), mime)
                    else:
                        return self.send_body(404, b'not found', 'text/plain')
                self.send_body(200, json.dumps(value, ensure_ascii=False).encode(), 'application/json')
            except (ValueError, KeyError):
                self.send_body(400, b'invalid request or missing detail', 'text/plain')
            except OSError:
                self.send_body(404, b'missing', 'text/plain')

        def send_body(self, code, body, mime):
            self.send_response(code)
            self.send_header('Content-Type', mime + '; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'self'; object-src 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.store = store
    return server


def main():
    parser = argparse.ArgumentParser(description='V2 只读进度看板')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    server = make_server(args.repo, args.port)
    print(f'v2board http://127.0.0.1:{server.server_port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
