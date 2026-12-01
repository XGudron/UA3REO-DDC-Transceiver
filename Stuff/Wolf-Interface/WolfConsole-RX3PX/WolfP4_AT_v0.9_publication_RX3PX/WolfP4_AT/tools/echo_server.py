#!/usr/bin/env python3
import socketserver
class Echo(socketserver.BaseRequestHandler):
    def handle(self):
        while True:
            data=self.request.recv(4096)
            if not data:return
            self.request.sendall(data)
with socketserver.ThreadingTCPServer(('0.0.0.0',8080),Echo) as server:
    print('Local TCP test server port 8080');server.serve_forever()
