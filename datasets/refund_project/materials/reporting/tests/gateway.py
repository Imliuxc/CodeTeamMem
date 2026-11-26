"""Local test gateway. Record every received request, including rejected requests."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen


@contextmanager
def gateway():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            requests.append(data)
            status = 422 if data['amount'] in (0,'0.00') else 200
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps({'error':'ZERO_AMOUNT_FORBIDDEN'} if status==422 else {}).encode())

        def log_message(self, *args):
            pass

    with HTTPServer(('127.0.0.1',0),Handler) as server:
        thread = Thread(target=server.serve_forever,kwargs={'poll_interval':0.02},daemon=True)
        thread.start()
        def post(key, amount):
            url = f'http://127.0.0.1:{server.server_port}/report'
            request = Request(url,data=json.dumps(dict(id=key,amount=amount)).encode())
            try:
                with urlopen(request,timeout=2) as response:
                    return response.status,json.load(response)
            except HTTPError as exc:
                return exc.code,json.load(exc)
        try:
            yield post,requests
        finally:
            server.shutdown()
            thread.join()

