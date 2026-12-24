"""Stremio AirPlay: paste a stream link, send the original video to an Apple TV.
The page and its controls answer only to this Mac. The TV can fetch only the open movie, by an unguessable address."""
import http.server, json, os, re, secrets, shutil, socketserver, subprocess, sys, threading, time, traceback, urllib.parse
import media

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get('SA_PORT', 8788))
HOME = os.environ.get('SA_HOME') or os.path.expanduser('~/Library/Application Support/Stremio AirPlay')
CACHE = os.environ.get('SA_CACHE') or os.path.expanduser('~/Library/Caches/Stremio AirPlay')
TRACE = bool(os.environ.get('SA_TRACE'))
os.umask(0o077)
os.makedirs(os.path.join(HOME, 'stills'), exist_ok=True)
shutil.rmtree(CACHE, ignore_errors=True)
os.makedirs(CACHE, exist_ok=True)


def log(x):
    sys.stderr.write(time.strftime('%m-%d %H:%M:%S ') + media.scrub(str(x)) + '\n')
    sys.stderr.flush()


def lan_ip():
    try:
        r = subprocess.run(['/sbin/route', '-n', 'get', 'default'], capture_output=True, text=True, timeout=3).stdout
        m = re.search(r'interface: (en\d+)', r)
        for i in ([m[1]] if m else []) + ['en%d' % k for k in range(10)]:
            a = subprocess.run(['/usr/sbin/ipconfig', 'getifaddr', i], capture_output=True, text=True, timeout=3).stdout.strip()
            if a:
                return a
    except Exception:
        pass
    return '127.0.0.1'


class Library:
    """What was watched and where it was left. Kept private to this user (the links can hold account keys)."""

    def __init__(self):
        self.path, self.lock = os.path.join(HOME, 'library.json'), threading.RLock()
        try:
            self.d = json.load(open(self.path))
        except Exception:
            self.d = {'movies': [], 'languages': ['eng'], 'captions': 'eng'}

    def save(self):
        with self.lock:
            t = self.path + '.new'
            with open(t, 'w') as f:
                json.dump(self.d, f, indent=1)
            os.replace(t, self.path)

    def get(self, key):
        return next((m for m in self.d['movies'] if m['key'] == key), None)

    def add(self, link, info):
        with self.lock:
            m = next((m for m in self.d['movies'] if m['link'] == link), None) or \
                next((m for m in self.d['movies'] if m['title'] == info['title'] and abs(m['duration'] - info['duration']) < 90), None)
            if not m:
                m = {'key': secrets.token_hex(6), 't': 0}
            m.update(link=link, title=info['title'], duration=info['duration'], seen=time.time())
            for k in ('track', 'sound'):
                if k in m and k == 'track' and not 0 <= m[k] < max(1, len(info['audio'])):
                    del m[k]
            m.setdefault('track', self.best_track(info['audio']))
            m.setdefault('sound', 'original')
            if not any(c['ready'] and c['n'] == m.get('caption') for c in info['captions']) and m.get('caption') != -1:
                m['caption'] = self.best_caption(info['captions'])
            self.d['movies'] = [m] + [x for x in self.d['movies'] if x['key'] != m['key']][:11]
            self.save()
            return m

    def best_track(self, audio):
        def score(a):
            words = (a['title'] + ' ' + a['lang']).lower()
            dub = bool(re.search(r'dub|дубл|многогол|одногол|\bmvo\b|\bavo\b|\bdvo\b', words))
            return (0 if re.search('comment|descri', words) else 1, not dub, a['lang'] in self.d['languages'], a['channels'], a['default'], -a['n'])
        return max(audio, key=score)['n'] if audio else 0

    def best_caption(self, caps):
        want = self.d.get('captions', 'eng')
        good = [c for c in caps if c['ready'] and c['lang'] == want] or [c for c in caps if c['ready'] and want and len(caps) == 1 and c['lang'] in ('', 'und')]
        return min(good, key=lambda c: (c['forced'], c['sdh'], c['n']))['n'] if good else -1

    def forget(self, key):
        with self.lock:
            self.d['movies'] = [m for m in self.d['movies'] if m['key'] != key]
            self.save()
        try:
            os.remove(os.path.join(HOME, 'stills', key + '.jpg'))
        except OSError:
            pass


class App:
    def __init__(self):
        self.lib, self.lock = Library(), threading.RLock()
        self.movie = self.entry = None
        self.step, self.error, self.turn = '', '', 0
        self.page_seen = self.media_seen = time.time()
        self.tv_seen, self.playing, self.awake, self.still_at = 0, 0, None, 0
        self.tv_asked = self.tv_took = 0
        self.no_captions = set()
        self.waiting = self.tv_captions = False
        self.ip = lan_ip()
        threading.Thread(target=self.minder, daemon=True).start()

    # ---- opening a movie
    def open(self, link):
        with self.lock:
            self.turn += 1
            self.step, self.error = 'Opening the link', ''
            threading.Thread(target=self._open, args=(link, self.turn), daemon=True).start()

    def _open(self, link, turn):
        new, began = None, time.time()
        self.waiting = False
        try:
            while True:  # a storage server that turns us away usually lets us back in after a while
                try:
                    media.Remote(link).resolve()
                    break
                except media.Busy as e:
                    if turn != self.turn or time.time() - began > 5400:
                        raise
                    self.step = 'Waiting for the storage server'
                    self.waiting = True
                    self.page_seen = time.time()
                    for _ in range(45):
                        if turn != self.turn:
                            return
                        time.sleep(1)
            self.waiting = False
            new = media.Movie(link, CACHE, secrets.token_hex(8), log, lambda s: turn == self.turn and setattr(self, 'step', s))
            with self.lock:
                if turn != self.turn:
                    return new.close()
                old, self.movie = self.movie, new
                self.entry = self.lib.add(link, new.info)
                self.ip = lan_ip()
            if old:
                old.close()
            self.step = 'Getting the picture ready'
            t = self.entry['t']
            n = new.segment_at(t) if t else 0
            v = new.variant(self.entry['sound'], self.entry['track'])
            v.last = n
            v.get(n, 90)
            log('opened: %s %s copy=%s segments=%d' % (new.info['res'], new.info['codec'], new.info['copy'], len(new.cuts)))
        except media.MovieError as e:
            self.fail(turn, str(e))
        except TimeoutError:
            self.fail(turn, (new and new.error) or 'This stream is too slow to start right now. Try again, or pick another one in Stremio.')
        except Exception as e:
            log(traceback.format_exc())
            self.fail(turn, "Something went wrong opening this video. Try copying the link again.")
        finally:
            if turn == self.turn:
                self.step = ''

    def fail(self, turn, text):
        with self.lock:
            if turn == self.turn:
                self.error = text
                if self.movie:
                    self.movie.close()
                self.movie = self.entry = None

    def leave(self):
        with self.lock:
            self.turn += 1
            self.step = self.error = ''
            m, self.movie, self.entry = self.movie, None, None
        if m:
            m.close()

    def state(self):
        with self.lock:
            m, e = self.movie, self.entry
            out = {'step': self.step, 'waiting': bool(self.step) and self.waiting, 'error': self.error, 'movie': None,
                   'library': [dict({k: x.get(k) for k in ('key', 'title', 'duration', 't')}, still=self.still_time(x['key'])) for x in self.lib.d['movies']]}
            if m and e and not self.step:
                i = m.info
                out['movie'] = {'key': e['key'], 'title': i['title'], 'duration': i['duration'], 't': e['t'], 'track': e['track'], 'sound': e['sound'],
                                'res': i['res'], 'range': i['range'], 'copy': i['copy'], 'vname': i['vname'], 'audio': i['audio'], 'trouble': m.error,
                                'captions': [{k: c[k] for k in ('n', 'label', 'ready')} for c in i['captions']], 'caption': e['caption'],
                                'way': self.way(e['key'], i), 'refused': self.way(e['key'], i) == 'master' and 0 < self.tv_took < self.tv_asked < time.time() - 14,
                                'base': 'http://%s:%d/%s/' % (self.ip, PORT + 1, m.id), 'tv': time.time() - self.tv_seen < 60}
            return out

    def way(self, key, info):
        """With captions, unless the TV turned them down for this movie just now."""
        return 'master' if any(c['ready'] for c in info['captions']) and key not in self.no_captions else 'plain'

    def refuse(self):
        if self.entry:
            self.no_captions.add(self.entry['key'])
            log('TV turned down captions for this movie')

    def caption(self, key, n):
        e, m = self.lib.get(key), self.movie
        cap = next((c for c in m.info['captions'] if c['n'] == n and c['ready']), None) if m else None
        if e and m and (n == -1 or cap):
            e['caption'] = n
            if n != -1:
                self.no_captions.discard(key)
                self.tv_asked = 0
            self.lib.d['captions'] = '' if n == -1 else cap['lang']
            self.lib.save()

    def still_time(self, key):
        try:
            return int(os.path.getmtime(os.path.join(HOME, 'stills', key + '.jpg')))
        except OSError:
            return 0

    # ---- while watching
    def progress(self, key, t, playing):
        e = self.lib.get(key)
        if not e or not isinstance(t, (int, float)) or not 0 <= t <= e['duration'] + 60:
            return
        if playing:
            self.playing = time.time()
        e['t'] = 0 if t > e['duration'] - min(60, e['duration'] * 0.03) else round(float(t), 1)
        e['seen'] = time.time()
        self.lib.save()
        if playing and t > 30 and (time.time() - self.still_at > 240 or not self.still_time(key)):
            self.still_at = time.time()
            threading.Thread(target=self.still, args=(self.movie, key, t), daemon=True).start()

    def still(self, m, key, t):
        """A small picture of where you are, taken from what is already downloaded."""
        try:
            n = m.segment_at(t)
            v = next(v for v in m.variants.values() if v.init and os.path.exists(v.path(n)))
            src, dst = os.path.join(m.dir, 'still.mp4'), os.path.join(HOME, 'stills', key)
            with open(src, 'wb') as f:
                f.write(v.init + open(v.path(n), 'rb').read())
            hdr = m.info['range'] != ''
            vf = ('scale_vt=w=720:h=-2:color_matrix=bt709:color_primaries=bt709:color_transfer=bt709,hwdownload,format=p010le,format=yuv420p' if hdr else 'scale=720:-2,format=yuvj420p')
            cmd = [media.FFMPEG, '-nostdin', '-v', 'error', '-y'] + (['-hwaccel', 'videotoolbox', '-hwaccel_output_format', 'videotoolbox_vld'] if hdr else [])
            r = subprocess.run(cmd + ['-i', src, '-an', '-frames:v', '1', '-vf', vf, '-q:v', '4', dst + '.new.jpg'], capture_output=True, timeout=30)
            os.remove(src)
            if r.returncode == 0:
                os.replace(dst + '.new.jpg', dst + '.jpg')
            else:
                log('still: ' + r.stderr.decode()[-200:])
        except Exception as e:
            log('still ' + type(e).__name__)

    def choose(self, key, track, sound):
        e, m = self.lib.get(key), self.movie
        if e and m and sound in ('original', 'surround', 'stereo') and isinstance(track, int) and 0 <= track < max(1, len(m.info['audio'])):
            if m.info['audio'] and track != e['track']:
                lang = m.info['audio'][track]['lang']
                if lang and lang not in self.lib.d['languages']:
                    self.lib.d['languages'].append(lang)
            e['track'], e['sound'] = track, sound
            self.lib.save()

    def minder(self):
        """Keeps the Mac awake while something plays; closes the app after an hour of nothing."""
        while True:
            time.sleep(10)
            now = time.time()
            busy = now - max(self.media_seen, self.playing) < 600 and self.movie is not None
            if busy and (self.awake is None or self.awake.poll() is not None):
                self.awake = subprocess.Popen(['/usr/bin/caffeinate', '-i', '-w', str(os.getpid())])
            elif not busy and self.awake and self.awake.poll() is None:
                self.awake.kill()
                self.awake.wait()
            if now - max(self.page_seen, self.media_seen) > 3600:
                self.quit()

    def quit(self):
        log('closing')
        self.leave()
        if self.awake and self.awake.poll() is None:
            self.awake.kill()
        shutil.rmtree(CACHE, ignore_errors=True)
        os._exit(0)


class Base(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version, sys_version = 'StremioAirPlay', ''

    def log_message(self, *a):
        pass

    def out(self, b, ct='application/json', code=200, extra=None):
        if not isinstance(b, bytes):
            b = json.dumps(b).encode()
        n, x = len(b), dict(extra or {})
        m = re.fullmatch(r'bytes=(\d+)-(\d*)', self.headers.get('Range') or '')
        if m and code == 200 and int(m[1]) < n:
            a, z = int(m[1]), min(int(m[2]) if m[2] else n - 1, n - 1)
            b, code = b[a:z + 1], 206
            x['Content-Range'] = 'bytes %d-%d/%d' % (a, z, n)
        self.send_response(code)
        for k, v in {'Content-Type': ct, 'Content-Length': str(len(b)), 'Accept-Ranges': 'bytes', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff', **x}.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(b)


class Page(Base):
    """The page and its controls. Bound to this Mac only."""

    def mine(self):
        return (self.headers.get('Host') or '') in ('localhost:%d' % PORT, '127.0.0.1:%d' % PORT)

    def do_GET(self):
        if not self.mine():
            return self.out({}, code=403)
        app.page_seen = time.time()
        p = self.path.split('?')[0]
        if p == '/':
            csp = "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; media-src http: blob:; frame-ancestors 'none'"
            return self.out(open(os.path.join(HERE, 'index.html'), 'rb').read(), 'text/html; charset=utf-8', extra={'Content-Security-Policy': csp})
        if p == '/api/state':
            return self.out(app.state())
        m = re.fullmatch(r'/still/([0-9a-f]{12})\.jpg', p)
        if m and os.path.exists(os.path.join(HOME, 'stills', m[1] + '.jpg')):
            return self.out(open(os.path.join(HOME, 'stills', m[1] + '.jpg'), 'rb').read(), 'image/jpeg')
        self.out({}, code=404)

    def do_POST(self):
        # The custom header can't be sent by another website, so other pages can't drive this app.
        if not self.mine() or self.headers.get('X-Stremio-AirPlay') != '1':
            return self.out({}, code=403)
        app.page_seen = time.time()
        try:
            n = int(self.headers.get('Content-Length') or 0)
            d = json.loads(self.rfile.read(n) or b'{}') if n < 20000 else {}
            p = self.path
            if p == '/api/open':
                e = app.lib.get(d.get('key', '')) if d.get('key') else None
                link = e['link'] if e else str(d.get('link', '')).strip().strip('<>"\'')
                if link.startswith('magnet:') or link.startswith('stremio:'):
                    return self.out({'error': "That's not the stream link. In Stremio, start the movie, open the ⋯ menu in the player and choose Copy stream link."})
                if not re.fullmatch(r'https?://[^\s]+', link):
                    return self.out({'error': "That doesn't look like a link. It should start with http."})
                app.open(link)
            elif p == '/api/progress':
                app.progress(d.get('key'), d.get('t'), bool(d.get('playing')))
            elif p == '/api/choose':
                app.choose(d.get('key'), d.get('track'), d.get('sound'))
            elif p == '/api/caption':
                app.caption(d.get('key'), d.get('caption'))
            elif p == '/api/refused':
                app.refuse()
            elif p == '/api/forget':
                app.lib.forget(str(d.get('key')))
            elif p == '/api/leave':
                app.leave()
            elif p == '/api/note':
                log('page: ' + str(d.get('text'))[:300])
            elif p == '/api/quit':
                self.out({'ok': True})
                app.quit()
            else:
                return self.out({}, code=404)
            self.out({'ok': True})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            log(traceback.format_exc())
            self.out({'error': 'Something went wrong. Try again.'}, code=500)


class Stream(Base):
    """What the Apple TV reads: only the open movie, only by its random address."""

    def out(self, b, ct='application/json', code=200, extra=None):
        # The page may read captions; nothing else on the web may.
        o = self.headers.get('Origin') or ''
        cors = {'Access-Control-Allow-Origin': o, 'Vary': 'Origin'} if o in ('http://localhost:%d' % PORT, 'http://127.0.0.1:%d' % PORT) else {}
        Base.out(self, b, ct, code, dict(extra or {}, **cors))

    def do_GET(self):
        m = re.fullmatch(r'/([0-9a-f]{16})/(?:(original|surround|stereo)-(\d{1,2})/(index\.m3u8|master-(-?\d{1,3})\.m3u8|init\.mp4|(\d{1,6})\.m4s)|captions-(\d{1,3})/(index\.m3u8|(\d{1,6})\.vtt))', self.path.split('?')[0])
        mv = app.movie
        if not m or not mv or m[1] != mv.id:
            return self.out(b'', 'text/plain', 404)
        now = app.media_seen = time.time()
        tv = self.client_address[0] not in (app.ip, '127.0.0.1')
        if tv:
            if now - app.tv_seen > 60:
                log('TV connected')
            app.tv_seen = now
        try:
            if m[7]:
                n, w = int(m[7]), m[8]
                if not any(c['n'] == n and c['ready'] for c in mv.info['captions']) or m[9] and int(m[9]) >= len(mv.cuts):
                    return self.out(b'', 'text/plain', 404)
                if w == 'index.m3u8':
                    return self.out(mv.playlist('vtt').encode(), 'application/vnd.apple.mpegurl')
                if tv and not app.tv_captions:
                    log('TV is loading captions')
                app.tv_captions |= tv
                if TRACE:
                    log('captions %s asked' % m[9])
                return self.out(mv.caption(n, int(m[9])), 'text/vtt; charset=utf-8')
            v = mv.variant(m[2], int(m[3]))
            if m[5]:
                if tv:
                    app.tv_asked = now
                    app.tv_took = app.tv_took or 1
                return self.out(mv.master(v, int(m[5])), 'application/vnd.apple.mpegurl')
            if m[4] == 'index.m3u8':
                return self.out(mv.playlist().encode(), 'application/vnd.apple.mpegurl')
            if m[4] == 'init.mp4':
                return self.out(v.get_init(), 'video/mp4')
            if int(m[6]) >= len(mv.cuts):
                return self.out(b'', 'text/plain', 404)
            b = v.get(int(m[6]))
            if TRACE:
                log('video %s' % m[6])
            if tv:
                app.tv_took = time.time()
            self.out(b, 'video/mp4')
        except (BrokenPipeError, ConnectionResetError):
            pass
        except KeyError:
            self.out(b'', 'text/plain', 404)
        except Exception as e:
            log('stream %s %s' % (m[4] or m[8], type(e).__name__))
            self.out(b'', 'text/plain', 503)

    do_HEAD = do_GET


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads, allow_reuse_address = True, True

    def handle_error(self, *a):
        pass


if __name__ == '__main__':
    if not media.FFMPEG or not media.FFPROBE:
        log('ffmpeg is missing')
    page, stream = Server(('127.0.0.1', PORT), Page), Server(('0.0.0.0', PORT + 1), Stream)
    app = App()
    log('ready')
    threading.Thread(target=stream.serve_forever, daemon=True).start()
    try:
        page.serve_forever()
    except KeyboardInterrupt:
        app.quit()
