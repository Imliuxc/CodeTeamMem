"""Loopback-only GET server, intentionally no mutation handlers."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from .evidence import Store


def make_server(repo, port=8770):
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
                        value = {'jobs': [{k: v for k, v in row.items() if k not in ('tail', 'lines')} for row in store.jobs()['jobs']]}
                    elif url.path == '/api/job':
                        row = next((r for r in store.jobs()['jobs'] if r['job'] == args['job']), {})
                        value = {'text': store.job_text(args['job']), 'tail': row.get('tail'), 'commits': row.get('commits', [])}
                    elif url.path in ('/api/stage1', '/api/stage2', '/api/call', '/api/files', '/api/file'):
                        v = store.version(args['project'], args['version'])
                        if url.path == '/api/files':
                            value = store.files(v)
                        elif url.path == '/api/file':
                            value = store.file(v, args['name'])
                        else:
                            case = args['case']
                            value = (store.call(v, case, args['id'], source=args.get('source')) if url.path == '/api/call' else
                                     store.stage1(v, case) if url.path == '/api/stage1' else store.stage2(v, case))
                    elif url.path in ('/', '/index.html', '/records', '/records.html', '/review', '/review.html', '/jobs', '/stage1', '/stage2', '/app.js', '/records.js', '/review.js', '/style.css', '/review.css'):
                        filename = {'/': 'index.html', '/records': 'records.html', '/review': 'review.html', '/jobs': 'index.html', '/stage1': 'review.html', '/stage2': 'review.html'}.get(url.path, url.path.lstrip('/'))
                        mime = {'html': 'text/html', 'js': 'text/javascript', 'css': 'text/css'}[filename.rsplit('.', 1)[-1]]
                        return self.send_body(200, (static / filename).read_bytes(), mime)
                    else:
                        return self.send_body(404, '页面不存在'.encode(), 'text/plain')
                self.send_body(200, json.dumps(value, ensure_ascii=False).encode(), 'application/json')
            except (ValueError, KeyError):
                self.send_body(400, '请求参数无效或详情缺失'.encode(), 'text/plain')
            except OSError:
                self.send_body(404, '文件暂不可用'.encode(), 'text/plain')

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
    parser.add_argument('--host', choices=['127.0.0.1'], default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8770)
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    server = make_server(args.repo, args.port)
    print(f'只读状态观测台 http://127.0.0.1:{server.server_port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
