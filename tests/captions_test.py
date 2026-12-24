"""Every caption line in a movie reaches the TV's playlist at the right time, also after jumping into the middle."""
import os, re, shutil, sys, tempfile, threading, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'app'))
import media

TMP, TIMES = tempfile.mkdtemp(), re.compile(r'(\d\S+) --> (\d\S+)')
seconds = lambda s: sum(float(x) * k for x, k in zip(s.replace(',', '.').split(':'), (3600, 60, 1)))
times = lambda text: {(seconds(a), seconds(b)) for a, b in TIMES.findall(text)}


def check(name, k):
    out = ['== ' + name]
    ok = lambda good, text: out.append(('ok   ' if good else 'FAIL ') + text)
    try:
        link = 'http://127.0.0.1:8795/go/' + name
        m = media.Movie(link, TMP, '%016x' % k)
        v, n = m.variant('original', 0), len(m.cuts)
        for i in range(n):
            v.get(i)
        ok(m.info['captions'] and all(c['ready'] for c in m.info['captions']), 'tracks: ' + ', '.join(c['label'] for c in m.info['captions']))
        for c in m.info['captions']:
            with open(os.path.join(HERE, 'captions', ('sdh' if c['sdh'] else c['lang']) + '.srt'), encoding='utf-8') as f:
                want = sorted(times(f.read()))
            text = ''.join(m.caption(c['n'], i).decode() for i in range(n))
            got = sorted(times(text))
            ok(len(got) == len(want) and all(abs(a - x) < .012 and abs(b - y) < .012 for (a, b), (x, y) in zip(got, want)) and 'line 1</i>\nA &amp; B end' in text,
               '%s: %d of %d lines on time' % (c['label'], len(got), len(want)))
        w = media.Movie(link, TMP, '%016x' % (k + 100))
        j, last = w.variant('original', 0), w.info['captions'][-1]['n']
        j.last = n // 2
        j.get(n // 2)
        a, b = times(w.caption(last, n // 2).decode()), times(m.caption(last, n // 2).decode())
        ok(a and a <= b and len(b) - len(a) <= 1, 'after a jump: %d of %d lines' % (len(a), len(b)))
        m.close()
        w.close()
    except Exception:
        ok(False, media.scrub(traceback.format_exc())[-500:])
    print('\n'.join(out))


threads = [threading.Thread(target=check, args=(f, k)) for k, f in enumerate(('Test.Captions.2023.mkv', 'Test.HDR.Ass.2024.mkv', 'Test.Tx3g.2025.mp4'))]
for t in threads:
    t.start()
for t in threads:
    t.join()
shutil.rmtree(TMP, ignore_errors=True)
