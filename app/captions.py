"""Captions inside a movie, sent to the TV as a separate text track.
They are taken from the movie data as it downloads, so they cost no extra requests."""
import html, re, struct

LANG = {'eng': ('English', 'en'), 'hin': ('Hindi', 'hi'), 'rus': ('Russian', 'ru'), 'tam': ('Tamil', 'ta'), 'tel': ('Telugu', 'te'), 'spa': ('Spanish', 'es'),
        'fre': ('French', 'fr'), 'fra': ('French', 'fr'), 'ger': ('German', 'de'), 'deu': ('German', 'de'), 'ita': ('Italian', 'it'), 'jpn': ('Japanese', 'ja'),
        'kor': ('Korean', 'ko'), 'chi': ('Chinese', 'zh'), 'zho': ('Chinese', 'zh'), 'por': ('Portuguese', 'pt'), 'ukr': ('Ukrainian', 'uk'), 'pol': ('Polish', 'pl'),
        'mal': ('Malayalam', 'ml'), 'kan': ('Kannada', 'kn'), 'ben': ('Bengali', 'bn'), 'mar': ('Marathi', 'mr'), 'pan': ('Punjabi', 'pa'), 'ara': ('Arabic', 'ar'),
        'tur': ('Turkish', 'tr'), 'dut': ('Dutch', 'nl'), 'nld': ('Dutch', 'nl'), 'swe': ('Swedish', 'sv'), 'nor': ('Norwegian', 'no'), 'dan': ('Danish', 'da'),
        'fin': ('Finnish', 'fi'), 'gre': ('Greek', 'el'), 'ell': ('Greek', 'el'), 'heb': ('Hebrew', 'he'), 'tha': ('Thai', 'th'), 'vie': ('Vietnamese', 'vi'),
        'ind': ('Indonesian', 'id'), 'cze': ('Czech', 'cs'), 'ces': ('Czech', 'cs'), 'hun': ('Hungarian', 'hu'), 'rum': ('Romanian', 'ro'), 'ron': ('Romanian', 'ro')}
TEXT = {'subrip', 'srt', 'ass', 'ssa', 'webvtt', 'mov_text', 'text'}


def describe(streams):
    out, seen = [], {}
    for n, s in enumerate(x for x in streams if x['codec_type'] == 'subtitle'):
        tags, d = s.get('tags', {}), s.get('disposition', {})
        lang, title = tags.get('language', ''), tags.get('title', '')
        sdh = bool(d.get('hearing_impaired') or re.search(r'\bsdh\b|\bcc\b|hearing', title, re.I))
        forced = bool(d.get('forced') or re.search(r'forced|форс', title, re.I))
        label = LANG.get(lang, (lang if lang not in ('', 'und') else 'Track %d' % (n + 1),))[0]
        extra = re.sub(r'\s*[~|].*$', '', title)
        extra = re.sub(r'\b(%s|srt|ass|ssa|subrip|utf-?8|subtitles?|subs?|full)\b' % re.escape(label), '', extra, flags=re.I).strip(' -_()[]')
        extra = 'SDH' if sdh else 'forced' if forced else extra
        label = re.sub(r'["\r\n,]', ' ', (label + ' ' + extra).strip())[:60]
        seen[label] = seen.get(label, 0) + 1
        if seen[label] > 1:
            label += ' %d' % seen[label]
        out.append({'n': n, 'codec': s.get('codec_name', ''), 'lang': lang, 'label': label, 'sdh': sdh, 'forced': forced,
                    'ready': s.get('codec_name') in TEXT})
    return out


def tidy(s):
    """One caption as WebVTT text, plus whether it belongs at the top of the screen."""
    s = s.replace('\r', '').replace('\\N', '\n').replace('\\h', ' ').strip('\0\n ')
    if re.search(r'\\p[1-9]', s):
        return '', False
    top = bool(re.search(r'\{[^}]*\\an[789]', s))
    s = re.sub(r'\{\\[^}]*\}', '', s)
    s = re.sub(r'<(?!/?[ibu]>)[^<>]*>', '', s, flags=re.I)
    s = ''.join(x.lower() if re.fullmatch(r'</?[ibu]>', x, re.I) else html.escape(html.unescape(x), quote=False) for x in re.split(r'(</?[ibuIBU]>)', s))
    return re.sub(r'\n\s*\n+', '\n', s).strip(), top


def stamp(t):
    ms = max(0, round(t * 1000))
    return '%02d:%02d:%02d.%03d' % (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000)


def read_srt(path):
    """Lines from a caption file that may still be growing: {(start, text): (start, end, text, top)}"""
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            s = f.read()
    except OSError:
        return {}
    out, sec = {}, lambda m, i: int(m[i]) * 3600 + int(m[i + 1]) * 60 + int(m[i + 2]) + int(m[i + 3]) / 1000
    marks = list(re.finditer(r'^\d+\n(-?\d+):(\d\d):(\d\d),(\d{3}) --> (-?\d+):(\d\d):(\d\d),(\d{3})[^\n]*\n', s, re.M))
    for m, nxt in zip(marks, marks[1:] + [None]):
        text, top = tidy(s[m.end():nxt.start() if nxt else len(s)])
        if text:
            a, b = sec(m, 1), sec(m, 5)
            out[(round(a, 2), text)] = (a, b if b > a else a + 4, text, top)
    return out


def vtt(lines, a, b):
    out = ['WEBVTT', 'X-TIMESTAMP-MAP=LOCAL:00:00:00.000,MPEGTS:0', '']
    for s, e, text, top in sorted(lines):
        if s < b and e > a:
            out += ['%s --> %s%s' % (stamp(s), stamp(e), ' line:8%' if top else ''), text, '']
    return ('\n'.join(out) + '\n').encode()


# ---------------------------------------------------------------- the list of versions the TV chooses from
def codec_string(init, find):
    p, _ = find(init, [b'moov', b'trak', b'mdia', b'minf', b'stbl', b'stsd'])
    q = p + 8
    n, kind = struct.unpack_from('>I4s', init, q)
    r = find(init, [b'hvcC'], q + 86, q + n)
    if r:
        c = init[r[0]:]
        compat = int('{:032b}'.format(struct.unpack('>I', c[2:6])[0])[::-1], 2)
        tail = c[6:12].rstrip(b'\0')
        return '.'.join(['hvc1', ['', 'A', 'B', 'C'][c[1] >> 6] + str(c[1] & 31), '%X' % compat, ('H' if c[1] & 32 else 'L') + str(c[12])] + ['%X' % x for x in tail])
    r = find(init, [b'avcC'], q + 86, q + n)
    return 'avc1.%02X%02X%02X' % tuple(init[r[0] + 1:r[0] + 4])


def master(info, init, sound, track, chosen, find):
    a = info['audio'][track]['codec'] if info['audio'] else None
    if sound != 'original':
        a = 'aac'
    codecs = [codec_string(init, find)] + ([{'ac3': 'ac-3', 'eac3': 'ec-3', 'aac': 'mp4a.40.2', 'flac': 'fLaC', 'alac': 'alac'}[a]] if a else [])
    out = ['#EXTM3U', '#EXT-X-VERSION:7', '#EXT-X-INDEPENDENT-SEGMENTS']
    for c in info['captions']:
        if c['ready']:
            on = 'YES' if c['n'] == chosen else 'NO'
            lang = LANG.get(c['lang'], (0, c['lang'] or 'und'))[1]
            out.append('#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="cc",NAME="%s",LANGUAGE="%s",DEFAULT=%s,AUTOSELECT=%s,FORCED=NO%s,URI="../captions-%d/index.m3u8"' % (
                c['label'], re.sub('[^A-Za-z-]', '', lang) or 'und', on, on,
                ',CHARACTERISTICS="public.accessibility.transcribes-spoken-dialog,public.accessibility.describes-music-and-sound"' if c['sdh'] else '', c['n']))
    rate = max(info['bitrate'], 2000000)
    out += ['#EXT-X-STREAM-INF:BANDWIDTH=%d,AVERAGE-BANDWIDTH=%d,CODECS="%s",RESOLUTION=%dx%d,FRAME-RATE=%.3f,VIDEO-RANGE=%s,CLOSED-CAPTIONS=NONE,SUBTITLES="cc"' % (
        rate * 3, rate, ','.join(codecs), info['width'], info['height'], info['fps'], {'HDR10': 'PQ', 'HLG': 'HLG'}.get(info['range'], 'SDR')), 'index.m3u8', '']
    return '\n'.join(out).encode()
