"""Plays the part of a storage server on 127.0.0.1:8795. /go/<clip> redirects first, the way Stremio add-on links do."""
import http.server, os, re, socketserver

CLIPS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'clips')


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *a):
        pass

    def reply(self, code, body=b'', **headers):
        self.send_response(code)
        for k, v in dict(headers, Content_Length=len(body)).items():
            self.send_header(k.replace('_', '-'), str(v))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def do_GET(self):
        name = os.path.basename(self.path)
        if name == 'page.html':
            return self.reply(200, b'<html>hi</html>', Content_Type='text/html')
        if self.path.startswith('/go/'):
            return self.reply(302, Location='/f/' + name)
        try:
            with open(os.path.join(CLIPS, name), 'rb') as f:
                b = f.read()
        except OSError:
            return self.reply(404)
        n, kind = len(b), {'Content_Type': 'application/octet-stream', 'Accept_Ranges': 'bytes'}
        m = re.match(r'bytes=(\d+)-(\d*)', self.headers.get('Range') or '')
        if not m:
            return self.reply(200, b, **kind)
        a, z = int(m[1]), min(int(m[2]) if m[2] else n - 1, n - 1)
        if a >= n:
            return self.reply(416)
        self.reply(206, b[a:z + 1], Content_Range='bytes %d-%d/%d' % (a, z, n), **kind)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = allow_reuse_address = True

    def handle_error(self, *a):
        pass


Server(('127.0.0.1', 8795), Handler).serve_forever()
