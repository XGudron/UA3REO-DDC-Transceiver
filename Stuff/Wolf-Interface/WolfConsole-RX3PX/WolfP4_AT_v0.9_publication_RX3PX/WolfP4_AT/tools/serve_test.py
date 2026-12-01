#!/usr/bin/env python3
"""Local deterministic HTTP data, no Internet/credentials/files exposed."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import argparse
SIZE=1024*1024
pattern=bytes(range(251))
body=(pattern*((SIZE+250)//251))[:SIZE]
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != '/pattern':
            self.send_error(404);return
        self.send_response(200)
        self.send_header('Content-Type','application/octet-stream')
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Connection','close')
        self.end_headers()
        try: self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError): pass
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--bind',default='0.0.0.0');p.add_argument('--port',type=int,default=8765);a=p.parse_args()
    print(f'Listening on {a.bind}:{a.port} /pattern (1 MiB)',flush=True)
    ThreadingHTTPServer((a.bind,a.port),Handler).serve_forever()
