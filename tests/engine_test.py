"""For every kind of file: copied pictures are identical frame by frame, every segment starts on a keyframe,
jumping into the middle gives the same result as playing through, and bad links are explained."""
import os, shutil, subprocess, sys, tempfile, threading, time, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'app'))
import media

WEB, TMP, results = 'http://127.0.0.1:8795/', tempfile.mkdtemp(), {}
CLIPS = {'Test.Irregular.2020.720p.x264.mkv': True, 'Test.HDR.DTS.2021.1080p.x265.mkv': True, 'Test.Mp4.2019.mp4': True,
         'Test.Vp9.Opus.2022.webm': False, 'Test.Old.1999.avi': False}  # True: the picture must be copied, not converted


def frames(path, stream):
    """One fingerprint per frame, as stored in the file."""
    r = subprocess.run([media.FFMPEG, '-v', 'error', '-i', path, '-map', stream, '-c', 'copy', '-copyts', '-f', 'framemd5', '-'], capture_output=True, text=True)
    return [x.split(',')[-1].strip() for x in r.stdout.splitlines() if x[0] != '#']


def first_packet(path):
    r = subprocess.run([media.FFPROBE, '-v', 'error', '-select_streams', 'v', '-show_entries', 'packet=pts_time,flags', '-of', 'csv=p=0', '-read_intervals', '%+#1', path],
                       capture_output=True, text=True)
    t, flags = r.stdout.strip().split('\n')[0].split(',')[:2]
    return float(t), flags.startswith('K')


def write(m, name, *parts):
    path = os.path.join(m.dir, name)
    with open(path, 'wb') as f:
        f.write(b''.join(parts))
    return path


def check(name, copied):
    out = results[name] = []
    ok = lambda good, text: out.append(('ok   ' if good else 'FAIL ') + text)
    try:
        m = media.Movie(WEB + 'go/' + name, TMP, '%016x' % abs(hash(name)), lambda x: out.append('note ' + x))
        v, src = m.variant('original', 0), os.path.join(HERE, 'clips', name)
        segs = [v.get(n) for n in range(len(m.cuts))]
        got, want = frames(write(m, 'full.mp4', v.get_init(), *segs), '0:v'), frames(src, '0:v:0')
        ok(m.info['copy'] == copied, 'picture is ' + ('copied' if m.info['copy'] else 'converted'))
        if copied:
            ok(want and got == want, '%d of %d frames identical and in order' % (sum(a == b for a, b in zip(got, want)), len(want)))
        else:
            ok(abs(len(got) - len(want)) <= 2, '%d frames, source has %d' % (len(got), len(want)))

        starts = [first_packet(write(m, 's%d.mp4' % n, v.get_init(), s)) for n, s in enumerate(segs)]
        worst = max(abs(t - c) for (t, _), c in zip(starts, m.cuts))
        ok(worst < 0.06 and all(k for _, k in starts), '%d segments start on a keyframe, worst offset %.3f s' % (len(segs), worst))

        for n in (len(segs) // 2, len(segs) - 1):
            w = media.Variant(m, v.sound, v.track)
            w.dir, w.last = os.path.join(m.dir, 'cold%d' % n), n
            os.makedirs(w.dir, exist_ok=True)
            cold = frames(write(m, 'cold.mp4', w.get(n) and w.get_init(), w.get(n)), '0:v')
            warm = frames(write(m, 'warm.mp4', v.get_init(), segs[n]), '0:v')
            ok(len(cold) == len(warm) and (cold == warm or not copied) and w.get_init() == v.get_init(), 'jump to segment %d: %d of %d frames' % (n, len(cold), len(warm)))
            w.close()
        m.close()
    except Exception:
        ok(False, media.scrub(traceback.format_exc())[-500:])


threads = [threading.Thread(target=check, args=x, daemon=True) for x in CLIPS.items()]
end = time.time() + 120
for t in threads:
    t.start()
for t in threads:
    t.join(max(0, end - time.time()))
for name, t in zip(CLIPS, threads):
    print('== ' + name)
    print('\n'.join(results.get(name, []) + (['FAIL timed out'] if t.is_alive() else [])))

print('== Bad links')
for link, word in ((WEB + 'f/none.mkv', 'expired'), (WEB + 'page.html', 'web page'), ('http://127.0.0.1:1/x.mkv', 'Stremio')):
    try:
        media.Movie(link, TMP, 'x')
        print('FAIL no message for ' + link)
    except media.MovieError as e:
        print(('ok   ' if word in str(e) else 'FAIL ') + str(e))
shutil.rmtree(TMP, ignore_errors=True)
