"""Reading a movie: what is in it, where its keyframes are, and cutting it into
HLS segments for the Apple TV. Picture is copied untouched whenever Apple can play it."""
import captions
import bisect, json, os, re, shutil, struct, subprocess, threading, time, urllib.error, urllib.request

UA = 'Mozilla/5.0 (Macintosh) StremioAirPlay/1.0'
SEG_MIN = 6.0          # shortest segment, seconds
AHEAD, BEHIND = 14, 25 # segments kept ready ahead / kept behind the viewer


def tool(name):
    for p in ('/opt/homebrew/bin/', '/usr/local/bin/', '/Applications/Stremio.app/Contents/MacOS/'):
        if os.access(p + name, os.X_OK):
            return p + name
    return shutil.which(name)


FFMPEG, FFPROBE = tool('ffmpeg'), tool('ffprobe')
# Only web protocols: a pasted link can never make ffmpeg open a file on this Mac.
NET = ['-protocol_whitelist', 'http,https,tcp,tls,crypto,httpproxy', '-user_agent', UA]


class MovieError(Exception):
    """A problem worded for the person watching."""


class Busy(MovieError):
    pass


def scrub(text):
    return re.sub(r'https?://\S+', '<link>', text or '')


# ---------------------------------------------------------------- web access
class Remote:
    """Random access to the file behind a link."""

    def __init__(self, link):
        self.link, self.url, self.size, self.name, self.agent = link, link, 0, '', UA

    def resolve(self, again=2):
        req = urllib.request.Request(self.link, headers={'User-Agent': UA, 'Range': 'bytes=0-1'})
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                self.url = r.geturl()
                m = re.search(r'/(\d+)\s*$', r.headers.get('Content-Range') or '')
                self.size = int(m[1]) if m else 0
                self.ranges = r.status == 206
                d = r.headers.get('Content-Disposition') or ''
                m = re.search(r"filename\*=UTF-8''([^;]+)", d) or re.search(r'filename="?([^";]+)', d)
                self.name = urllib.request.unquote(m[1]) if m else ''
                kind = (r.headers.get('Content-Type') or '').lower()
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404, 410):
                raise MovieError('This link has expired or was refused. Copy a fresh one from Stremio and paste it again.')
            raise MovieError('The server behind this link answered with error %d. Try again, or pick another stream in Stremio.' % e.code)
        except Exception as e:
            if again:
                time.sleep(1.5)
                return self.resolve(again - 1)
            if re.match(r'https?://(127\.0\.0\.1|localhost)[:/]', self.link):
                raise MovieError("Couldn't reach Stremio. This kind of link only works while the Stremio app is open.")
            if 'refused' in str(e):
                raise Busy('The server that stores this movie is turning away connections. Try again in a few minutes, or pick another stream in Stremio.')
            raise MovieError("Couldn't reach this link. Check your internet connection, or copy the link again.")
        if kind.startswith('text/html'):
            raise MovieError("That's a web page, not a video. In Stremio, use the player's ⋯ menu and choose Copy stream link.")
        return self

    def read(self, start, length):
        req = urllib.request.Request(self.url, headers={'User-Agent': UA, 'Range': 'bytes=%d-%d' % (start, start + length - 1)})
        with urllib.request.urlopen(req, timeout=40) as r:
            if r.status != 206 and start:
                raise ValueError('no ranges')
            return r.read(length)


# ---------------------------------------------------------------- keyframe index
def _vint(b, o, keep=False):
    f = b[o]
    n = 1
    while n <= 8 and not f & (0x80 >> (n - 1)):
        n += 1
    if n > 8 or o + n > len(b):
        raise IndexError
    v = f if keep else f & (0xFF >> n)
    for x in b[o + 1:o + n]:
        v = v << 8 | x
    if not keep and v == (1 << 7 * n) - 1:
        v = -1  # unknown size
    return v, o + n


def _ebml(b, o, end):
    while o < end:
        try:
            i, p = _vint(b, o, True)
            n, p = _vint(b, p)
        except IndexError:
            return
        if n < 0:
            n = end - p
        yield i, p, n
        o = p + n


_int = lambda b: int.from_bytes(b, 'big')


def mkv_keyframes(rem):
    head = rem.read(0, 1 << 20)
    seg = next(((p, n) for i, p, n in _ebml(head, 0, len(head)) if i == 0x18538067), None)
    if not seg:
        return []
    base, scale, video, cues = seg[0], 1000000, None, None
    seeks = []

    def seekhead(b, p, n):
        for i, q, m in _ebml(b, p, p + n):
            if i == 0x4DBB:
                d = {j: _int(b[r:r + k]) for j, r, k in _ebml(b, q, q + m)}
                seeks.append((d.get(0x53AB), base + d.get(0x53AC, 0)))

    for i, p, n in _ebml(head, base, len(head)):
        if i == 0x114D9B74:
            seekhead(head, p, n)
        elif i == 0x1549A966:
            for j, q, m in _ebml(head, p, p + n):
                if j == 0x2AD7B1:
                    scale = _int(head[q:q + m])
        elif i == 0x1654AE6B:
            for j, q, m in _ebml(head, p, p + n):
                if j == 0xAE:
                    t = {k: _int(head[r:r + l]) for k, r, l in _ebml(head, q, q + m) if k in (0xD7, 0x83)}
                    if t.get(0x83) == 1 and video is None:
                        video = t.get(0xD7)
        elif i == 0x1F43B675:
            break
    for i, at in list(seeks):
        if i == 0x114D9B74 and at > len(head):
            b = rem.read(at, 1 << 16)
            j, p, n = next(_ebml(b, 0, len(b)))
            seekhead(b, p, min(n, len(b) - p))
    cues = next((at for i, at in seeks if i == 0x1C53BB6B), None)
    if cues is None:
        return []
    b = rem.read(cues, 1 << 18)
    i, p = _vint(b, 0, True)
    n, p = _vint(b, p)
    if i != 0x1C53BB6B or n < 0 or n > 64 << 20:
        return []
    if p + n > len(b):
        b += rem.read(cues + len(b), p + n - len(b))
    out = set()
    for i, q, m in _ebml(b, p, p + n):
        if i != 0xBB:
            continue
        t, ours = None, False
        for j, r, k in _ebml(b, q, q + m):
            if j == 0xB3:
                t = _int(b[r:r + k])
            elif j == 0xB7:
                ours |= any(x == 0xF7 and (video is None or _int(b[y:y + z]) == video) for x, y, z in _ebml(b, r, r + k))
        if t is not None and ours:
            out.add(t * scale / 1e9)
    return sorted(out)


def boxes(b, o=0, end=None):
    end = len(b) if end is None else end
    while o + 8 <= end:
        n, t = struct.unpack_from('>I4s', b, o)
        h = 8
        if n == 1:
            n, h = struct.unpack_from('>Q', b, o + 8)[0], 16
        elif n == 0:
            n = end - o
        if n < h:
            return
        yield t, o + h, o + n
        o += n


def find(b, path, o=0, end=None):
    for t, p, e in boxes(b, o, end):
        if t == path[0]:
            if len(path) == 1:
                return p, e
            r = find(b, path[1:], p, e)
            if r:
                return r


def edit_offset(b, p, e):
    """Media time where the picture really starts (first non-empty edit)."""
    r = find(b, [b'edts', b'elst'], p, e)
    if r:
        v, n = b[r[0]], struct.unpack_from('>I', b, r[0] + 4)[0]
        for k in range(n):
            mt = struct.unpack_from('>q', b, r[0] + 16 + 20 * k)[0] if v else struct.unpack_from('>i', b, r[0] + 12 + 12 * k)[0]
            if mt >= 0:
                return mt
    return 0


def mp4_keyframes(rem):
    at = 0
    moov = None
    while at < rem.size or not rem.size:
        h = rem.read(at, 16)
        if len(h) < 8:
            break
        n, t = struct.unpack_from('>I4s', h)
        if n == 1:
            n = struct.unpack_from('>Q', h, 8)[0]
        if t == b'moov':
            moov = rem.read(at, n)
            break
        if n < 8:
            break
        at += n
    if not moov or find(moov, [b'moov', b'mvex']):
        return []
    p, e = find(moov, [b'moov'])
    for t, q, z in boxes(moov, p, e):
        if t != b'trak':
            continue
        h = find(moov, [b'mdia', b'hdlr'], q, z)
        if moov[h[0] + 8:h[0] + 12] != b'vide':
            continue
        m = find(moov, [b'mdia', b'mdhd'], q, z)[0]
        ts = struct.unpack_from('>I', moov, m + (20 if moov[m] else 12))[0]
        s = find(moov, [b'mdia', b'minf', b'stbl'], q, z)
        g = lambda k: find(moov, [k], *s)
        off = edit_offset(moov, q, z)
        key = g(b'stss')
        if not key:
            return []
        n = struct.unpack_from('>I', moov, key[0] + 4)[0]
        keys = set(struct.unpack_from('>%dI' % n, moov, key[0] + 8))
        o = g(b'stts')[0]
        dts, sample, want = 0, 1, {}
        for k in range(struct.unpack_from('>I', moov, o + 4)[0]):
            c, d = struct.unpack_from('>II', moov, o + 8 + 8 * k)
            for i in range(sample, sample + c):
                if i in keys:
                    want[i] = dts + (i - sample) * d
            dts += c * d
            sample += c
        c = g(b'ctts')
        if c:
            sample = 1
            for k in range(struct.unpack_from('>I', moov, c[0] + 4)[0]):
                n, d = struct.unpack_from('>Ii', moov, c[0] + 8 + 8 * k)
                for i in range(sample, sample + n) if n < 64 else [i for i in keys if sample <= i < sample + n]:
                    if i in want:
                        want[i] += d
                sample += n
        return sorted((v - off) / ts for v in want.values())
    return []


# ---------------------------------------------------------------- what is in the file
RES = ((3000, '4K'), (1900, '1080p'), (1200, '720p'), (0, 'SD'))
CODEC = {'hevc': 'HEVC', 'h264': 'H.264', 'av1': 'AV1', 'vp9': 'VP9', 'mpeg4': 'MPEG-4', 'mpeg2video': 'MPEG-2', 'vc1': 'VC-1',
         'eac3': 'Dolby Digital Plus', 'ac3': 'Dolby Digital', 'dts': 'DTS', 'truehd': 'Dolby TrueHD', 'aac': 'AAC',
         'opus': 'Opus', 'flac': 'FLAC', 'mp3': 'MP3', 'alac': 'ALAC', 'vorbis': 'Vorbis'}
CHAN = {1: 'mono', 2: 'stereo', 6: '5.1', 7: '6.1', 8: '7.1'}
AUDIO_OK = {'aac', 'ac3', 'eac3', 'alac', 'flac'}


def title_of(name):
    """'Dune.Part.One.2021.2160p.x265.mkv' -> 'Dune Part One (2021)'"""
    s = re.sub(r'\.(mkv|mp4|m4v|avi|ts|m2ts|webm|mov)$', '', urllib.request.unquote(name or ''), flags=re.I)
    s = re.sub(r'^\s*(\[[^\]]*\]|www\.\S+\s*-)\s*', '', s)
    s = re.sub(r'[._]+', ' ', s)
    ep = re.search(r'\bS(\d{1,2}) ?E(\d{1,3})\b', s, re.I)
    if ep:
        return '%s S%d E%d' % (s[:ep.start()].strip(' -('), int(ep[1]), int(ep[2]))
    y = [m for m in re.finditer(r'[\s(\[](19\d\d|20\d\d)(?=[\s)\]]|$)', s) if m.start() > 0]
    q = re.search(r'\b(2160p|1080p|720p|480p|4k|uhd|bluray|blu-ray|web-?dl|webrip|hdtv|remux|x26[45]|hevc)\b', s, re.I)
    if y and (not q or y[-1].start() < q.start() or y[0].start() < q.start()):
        m = [m for m in y if not q or m.start() < q.start()][-1]
        return '%s (%s)' % (s[:m.start()].strip(' -(['), m[1])
    if q and q.start() > 1:
        s = s[:q.start()]
    return s.strip(' -([') or 'Untitled video'


def probe(url):
    cmd = [FFPROBE, '-v', 'error', '-rw_timeout', '40000000', '-analyzeduration', '15M', '-probesize', '40M'] + NET + [
        '-show_format', '-show_streams', '-of', 'json', url]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        d = json.loads(p.stdout or '{}')
    except subprocess.TimeoutExpired:
        raise MovieError('This stream is too slow to start right now. Try again, or pick another one in Stremio.')
    if not d.get('streams'):
        raise MovieError("This doesn't look like a video I can read. Try copying the link again, or pick another stream in Stremio.")
    return d


def describe(d, names, url=None):
    f = d['format']
    vs = [s for s in d['streams'] if s['codec_type'] == 'video' and not s.get('disposition', {}).get('attached_pic')]
    if not vs:
        raise MovieError('There is no picture in this file, only sound.')
    v = vs[0]
    dv = next((x for x in v.get('side_data_list', []) if 'dv_profile' in x), None)
    pix, codec, trc = v.get('pix_fmt', ''), v['codec_name'], v.get('color_transfer')
    if '10' in pix and trc in (None, 'unknown') and url:
        p = subprocess.run([FFPROBE, '-v', 'error', '-rw_timeout', '30000000'] + NET + ['-select_streams', 'v:0', '-read_intervals', '%+#1', '-show_entries', 'frame=color_transfer', '-of', 'csv=p=0', url],
                           capture_output=True, text=True, timeout=60).stdout
        trc = next((x for x in ('smpte2084', 'arib-std-b67') if x in p), trc)
    copy = (codec == 'hevc' and pix in ('yuv420p', 'yuv420p10le', 'yuvj420p')) or (codec == 'h264' and pix in ('yuv420p', 'yuvj420p'))
    w = v.get('width', 0)
    rng = 'Dolby Vision' if dv and dv['dv_profile'] == 5 else 'HDR10' if trc == 'smpte2084' else 'HLG' if trc == 'arib-std-b67' else ''
    audio = []
    for n, s in enumerate(x for x in d['streams'] if x['codec_type'] == 'audio'):
        c, tags = s['codec_name'], s.get('tags', {})
        atmos = 'Atmos' in (s.get('profile') or '')
        audio.append({'n': n, 'codec': c, 'channels': s.get('channels', 2), 'lang': tags.get('language', ''),
                      'title': tags.get('title', ''), 'original': c in AUDIO_OK, 'default': bool(s.get('disposition', {}).get('default')),
                      'name': (CODEC.get(c, c.upper()) + (' Atmos' if atmos else '') + ' ' + CHAN.get(s.get('channels'), '')).strip()})
    dur = float(f.get('duration') or v.get('duration') or 0)
    if dur < 1:
        raise MovieError("This stream doesn't say how long it is, so it can't be sent to the TV. Pick another one in Stremio.")
    tag = (f.get('tags') or {}).get('title', '')
    title = next((t for t in (title_of(n) for n in names if n) if t != 'Untitled video' and re.search('[a-zA-Z]{2}', t)), tag or 'Untitled video')
    try:
        a, b = v.get('avg_frame_rate', '24/1').split('/')
        fps = int(a) / int(b)
    except (ValueError, ZeroDivisionError):
        fps = 24.0
    return {'captions': captions.describe(d['streams']), 'fps': fps if 5 <= fps <= 121 else 24.0, 'title': title, 'duration': dur, 'start': max(0.0, float(f.get('start_time') or 0)), 'codec': codec, 'copy': copy,
            'container': f.get('format_name', ''), 'width': w, 'height': v.get('height', 0), 'res': next(n for k, n in RES if w >= k),
            'range': rng, 'dv5': bool(dv and dv['dv_profile'] == 5), 'ten': '10' in pix or '12' in pix,
            'bitrate': int(v.get('bit_rate') or f.get('bit_rate') or 0), 'vname': CODEC.get(codec, codec.upper()), 'audio': audio}


def plan(info, rem):
    """Segment boundaries. Copying needs real keyframes; converting can cut anywhere."""
    keys = []
    if info['copy'] and getattr(rem, 'ranges', False):
        try:
            keys = (mkv_keyframes if 'matroska' in info['container'] else mp4_keyframes if 'mp4' in info['container'] else lambda r: [])(rem)
        except Exception as e:
            print('index:', type(e).__name__)
    end = info['start'] + info['duration']
    keys = [k for k in keys if k < end - 0.2]
    if keys and keys[0] < info['start'] + 2 and len(keys) > info['duration'] / 40:
        cuts = [keys[0]]
        for k in keys[1:]:
            if k - cuts[-1] >= SEG_MIN:
                cuts.append(k)
    else:
        info['copy'] = False
        n, f = int(info['duration'] // SEG_MIN) or 1, info['fps']
        # just before a frame, so every way of reaching a cut picks the same first frame
        cuts = [info['start']] + [info['start'] + (round(i * SEG_MIN * f) - 0.25) / f for i in range(1, n)]
    return cuts, end


# ---------------------------------------------------------------- cutting
STYP = struct.pack('>I4s4sI4s4s', 24, b'styp', b'msdh', 0, b'msdh', b'msix')


class Worker:
    """One ffmpeg reading from segment n onwards. It stalls by itself when far enough ahead."""

    def __init__(self, var, n):
        self.var, self.first, self.pos, self.want, self.used, self.error, self.dead = var, n, n, n, time.time(), '', False
        self.tries = 0
        self.p = None
        self.t = threading.Thread(target=self.run, daemon=True)
        self.t.start()

    def command(self, back):
        v, m = self.var, self.var.movie
        at = m.cuts[self.first]
        seek = ['-seek_timestamp', '1', '-noaccurate_seek' if m.info['copy'] else '-accurate_seek', '-ss', '%.4f' % max(0, at + 0.02 - back if m.info['copy'] else at)] if self.first else []
        cmd = [FFMPEG, '-nostdin', '-v', 'error', '-rw_timeout', '40000000', '-reconnect', '1', '-reconnect_streamed', '1',
               '-reconnect_on_network_error', '1', '-reconnect_delay_max', '8'] + NET
        if not m.info['copy']:
            cmd += ['-hwaccel', 'videotoolbox']
        cmd += seek + ['-i', m.rem.url, '-map', '0:V:0']
        if m.info['audio']:
            cmd += ['-map', '0:a:%d' % v.track]
        if m.info['copy']:
            cmd += ['-c:v', 'copy', '-tag:v', 'avc1' if m.info['codec'] == 'h264' else 'dvh1' if m.info['dv5'] else 'hvc1']
            if m.info['dv5']:
                cmd += ['-strict', 'unofficial']
        else:
            rate = min(60e6, max(m.info['bitrate'] * 1.6, {'4K': 30e6, '1080p': 14e6, '720p': 8e6}.get(m.info['res'], 5e6)))
            cmd += ['-c:v', 'hevc_videotoolbox', '-b:v', str(int(rate)), '-tag:v', 'hvc1', '-g', '100000',
                    '-pix_fmt', 'p010le' if m.info['ten'] else 'nv12', '-profile:v', 'main10' if m.info['ten'] else 'main',
                    '-force_key_frames', ','.join('%.4f' % c for c in m.cuts[self.first:self.first + 3000])]
        cmd += {'original': ['-c:a', 'copy'], 'surround': ['-c:a', 'aac', '-af', 'aformat=channel_layouts=5.1', '-b:a', '640k'],
                'stereo': ['-c:a', 'aac', '-ac', '2', '-b:a', '320k']}[v.sound] if m.info['audio'] else []
        self.serial = '%d-%d' % (self.first, int(time.time() * 1000))
        caps = []
        for c in m.info['captions']:
            if c['ready']:
                caps += ['-map', '0:s:%d' % c['n'], '-c:s', 'copy' if c['codec'] in ('subrip', 'srt') else 'srt', '-flush_packets', '1', '-f', 'srt',
                         '-y', os.path.join(v.dir, 'cap%d-%s.srt' % (c['n'], self.serial))]
        return cmd + ['-sn', '-dn', '-map_metadata', '-1', '-map_chapters', '-1', '-copyts', '-avoid_negative_ts', 'disabled', '-max_muxing_queue_size', '4096',
                      '-f', 'mp4', '-movflags', '+frag_keyframe+delay_moov+default_base_moof+frag_discont', 'pipe:1'] + caps

    def run(self):
        back = 0.0
        for attempt in range(4):
            r = self.once(back)
            if r != 'late':
                break
            back = (back or 2) * 3  # landed past our cut: start reading a little earlier
        self.dead = True

    def once(self, back):
        m, v = self.var.movie, self.var
        err = open(os.path.join(v.dir, 'err%d.txt' % self.first), 'w+')
        self.p = subprocess.Popen(self.command(back), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err, bufsize=1 << 20)
        f, init, buf, vid, ts, off, moof = self.p.stdout, b'', [], 1, 1, 0, None
        cur, started = self.first, False
        try:
            while True:
                h = f.read(8)
                if len(h) < 8:
                    break
                n, t = struct.unpack('>I4s', h)
                if n == 1:
                    h += f.read(8)
                    n = struct.unpack('>Q', h[8:])[0]
                b = h + f.read(n - len(h))
                if len(b) < n:
                    break
                if t in (b'ftyp', b'moov'):
                    init += b
                    if t == b'moov':
                        p, e = find(b, [b'moov', b'trak'])
                        ts = struct.unpack_from('>I', b, find(b, [b'mdia', b'mdhd'], p, e)[0] + (20 if b[find(b, [b'mdia', b'mdhd'], p, e)[0]] else 12))[0]
                        off = edit_offset(b, p, e)
                        v.set_init(init)
                    continue
                if t == b'moof':
                    moof = b
                    at = fragment_time(b, ts, off)
                    if at is not None:
                        i = m.segment_at(at)
                        if not started:
                            if i < self.first:
                                moof = None  # before our cut
                                continue
                            if at > m.cuts[self.first] + 0.25 and not m.ends(self.first) and self.first and back < 60 and m.info['copy']:
                                return 'late'
                            started = True
                        if i > cur:
                            for k in range(cur, i):
                                v.save(k, buf if k == cur else [])
                            buf, cur = [], i
                            self.pos = cur
                            if not self.hold(cur):
                                return 'stopped'
                    continue
                if t == b'mdat' and moof is not None and started:
                    buf += [moof, b]
            if started and self.p.wait(timeout=10) == 0:
                for k in range(cur, len(m.cuts)):
                    v.save(k, buf if k == cur else [])
                self.pos = len(m.cuts)
                return 'done'
        except Exception as e:
            print('worker', type(e).__name__)
        finally:
            self.stop()
            err.seek(0)
            self.error = scrub(err.read())[-400:]
            err.close()
        return 'failed'

    def hold(self, n):
        while n > self.want + AHEAD:
            if self.dead or time.time() - self.used > 1800:
                return False
            time.sleep(0.2)
        return not self.dead

    def stop(self):
        if self.p and self.p.poll() is None:
            self.p.kill()
        if self.p:
            self.p.stdout.close()
            self.p.wait()

    def kill(self):
        self.dead = True
        if self.p and self.p.poll() is None:
            self.p.kill()


def fragment_time(moof, ts, off):
    for t, p, e in boxes(moof, 8):
        if t != b'traf':
            continue
        h = find(moof, [b'tfhd'], p, e)[0]
        if struct.unpack_from('>I', moof, h + 4)[0] != 1:
            continue
        d = find(moof, [b'tfdt'], p, e)[0]
        base = struct.unpack_from('>Q' if moof[d] else '>I', moof, d + 4)[0]
        r = find(moof, [b'trun'], p, e)[0]
        fl = struct.unpack_from('>I', moof, r)[0] & 0xFFFFFF
        o = r + 8 + (4 if fl & 1 else 0) + (4 if fl & 4 else 0) + sum(4 for x in (0x100, 0x200, 0x400) if fl & x)
        cts = struct.unpack_from('>i', moof, o)[0] if fl & 0x800 else 0
        return (base + cts - off) / ts


class Variant:
    """One movie with one sound choice."""

    def __init__(self, movie, sound, track):
        self.movie, self.sound, self.track = movie, sound, track
        self.dir = os.path.join(movie.dir, '%s-%d' % (sound, track))
        os.makedirs(self.dir, exist_ok=True)
        self.init, self.workers, self.lock, self.last, self.fails = None, [], threading.RLock(), 0, 0

    def path(self, n):
        return os.path.join(self.dir, '%d.m4s' % n)

    def set_init(self, b):
        if self.init is None:
            self.init = b

    def save(self, n, parts):
        t = self.path(n) + '.part%d' % threading.get_ident()
        with open(t, 'wb') as f:
            f.write(STYP)
            for p in parts:
                f.write(p)
        os.replace(t, self.path(n))
        with self.movie.cond:
            self.movie.covered.setdefault(n, time.time())
            self.movie.cond.notify_all()

    def ensure(self, n):
        """Make sure segment n exists or is on its way."""
        with self.lock:
            if os.path.exists(self.path(n)):
                return
            for w in list(self.workers):
                if w.dead:
                    self.workers.remove(w)
                    if w.pos == w.first and w.error is not None and w.p and w.p.returncode not in (0, -9):
                        self.fails += 1
                        self.movie.log('stream problem: ' + (w.error or 'none')[-160:])
            if self.fails >= 4:
                return
            for w in self.workers:
                if w.pos <= n <= w.pos + 4:
                    w.want, w.used = max(w.want, n), time.time()
                    return
            if self.fails:
                try:
                    self.movie.rem.resolve()  # links behind Stremio add-ons can change
                except MovieError as e:
                    self.movie.error = str(e)
                    self.fails = 9
                    return
            while len(self.workers) >= 2:
                w = min(self.workers, key=lambda w: w.used)
                w.kill()
                self.workers.remove(w)
            self.workers.append(Worker(self, n))

    def get(self, n, wait=55):
        self.last = n
        end = time.time() + wait
        for w in self.workers:
            if w.first <= n <= w.pos + 4:
                w.want, w.used = n, time.time()
        while True:
            try:
                with open(self.path(n), 'rb') as f:
                    b = f.read()
                break
            except FileNotFoundError:
                pass
            self.ensure(n)
            if self.fails >= 4 or self.movie.closed:
                self.movie.error = self.movie.error or 'The stream stopped answering. Copy a fresh link from Stremio and paste it again.'
                raise TimeoutError
            if time.time() > end:
                raise TimeoutError
            time.sleep(0.08)
        self.fails = 0
        self.movie.error = ''
        nxt = next((k for k in range(n + 1, min(n + 5, len(self.movie.cuts))) if not os.path.exists(self.path(k))), None)
        if nxt is not None:
            self.ensure(nxt)
        self.tidy(n)
        return b

    def tidy(self, n):
        keep = [n] + [w.want for w in self.workers]
        for x in os.listdir(self.dir):
            m = re.fullmatch(r'(\d+)\.m4s', x)
            if m and int(m[1]) > 1 and all(not k - BEHIND <= int(m[1]) <= k + AHEAD + 8 for k in keep):
                try:
                    os.remove(os.path.join(self.dir, x))
                except OSError:
                    pass

    def get_init(self, wait=55):
        end = time.time() + wait
        while self.init is None:
            self.ensure(self.last)
            if time.time() > end or self.fails >= 4:
                raise TimeoutError
            time.sleep(0.08)
        return self.init

    def close(self):
        for w in self.workers:
            w.kill()


class Movie:
    def __init__(self, link, root, ident, log=print, step=lambda s: None):
        self.link, self.id, self.dir, self.log = link, ident, os.path.join(root, ident), log
        self.error, self.closed, self.variants, self.lock = '', False, {}, threading.Lock()
        os.makedirs(self.dir, exist_ok=True)
        self.rem = Remote(link).resolve()
        step('Reading the movie')
        d = probe(self.rem.url)
        last = lambda u: urllib.request.unquote(u.split('?')[0].rstrip('/').rsplit('/', 1)[-1])
        self.info = describe(d, [self.rem.name, last(link), last(self.rem.url)], self.rem.url)
        step('Finding the scenes')
        self.cuts, self.end = plan(self.info, self.rem)
        self.covered, self.cond = {}, threading.Condition()
        if self.info['dv5']:  # this kind of picture can only be sent on its own
            for c in self.info['captions']:
                c['ready'] = False

    def segment_at(self, t):
        return max(0, bisect.bisect_right(self.cuts, t + 0.1) - 1)

    def ends(self, n):
        return n >= len(self.cuts) - 1

    def variant(self, sound, track):
        if sound not in ('original', 'surround', 'stereo') or not 0 <= track < max(1, len(self.info['audio'])):
            raise KeyError
        if sound == 'original' and self.info['audio'] and not self.info['audio'][track]['original']:
            sound = 'surround' if self.info['audio'][track]['channels'] > 2 else 'stereo'
        with self.lock:
            k = (sound, track)
            if k not in self.variants:
                self.variants[k] = Variant(self, sound, track)
            return self.variants[k]

    def master(self, v, chosen):
        return captions.master(self.info, v.get_init(), v.sound, v.track, chosen, find)

    def playlist(self, kind='m4s'):
        c = self.cuts + [self.end]
        d = [max(0.05, b - a) for a, b in zip(c, c[1:])]
        out = ['#EXTM3U', '#EXT-X-VERSION:7', '#EXT-X-TARGETDURATION:%d' % (int(max(d)) + 1), '#EXT-X-MEDIA-SEQUENCE:0',
               '#EXT-X-PLAYLIST-TYPE:VOD'] + (['#EXT-X-INDEPENDENT-SEGMENTS', '#EXT-X-MAP:URI="init.mp4"'] if kind == 'm4s' else [])
        for i, x in enumerate(d):
            out += ['#EXTINF:%.6f,' % x, '%d.%s' % (i, kind)]
        return '\n'.join(out + ['#EXT-X-ENDLIST', ''])

    def caption(self, n, k, wait=50):
        """Captions for segment k, once the movie download has passed it."""
        end = time.time() + wait
        with self.cond:
            while k not in self.covered:
                if self.closed or time.time() > end:
                    raise TimeoutError
                self.cond.wait(0.5)
        time.sleep(max(0, self.covered[k] + 0.3 - time.time()))
        lines = {}
        for v in list(self.variants.values()):
            for x in os.listdir(v.dir):
                if x.startswith('cap%d-' % n):
                    lines.update(captions.read_srt(os.path.join(v.dir, x)))
        c = self.cuts + [self.end]
        return captions.vtt(lines.values(), c[k], c[k + 1])

    def close(self):
        self.closed = True
        for v in list(self.variants.values()):
            v.close()
        time.sleep(0.1)
        shutil.rmtree(self.dir, ignore_errors=True)
