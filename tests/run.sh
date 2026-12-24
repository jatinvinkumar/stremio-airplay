#!/bin/bash
# Runs every test, in about a minute.
# It uses its own ports, folders and clips, so it doesn't touch your library or a movie that is playing.
set -uo pipefail
cd "$(dirname "$0")"
PY=/usr/bin/python3
export PYTHONDONTWRITEBYTECODE=1
rm -rf out && mkdir -p out
pids=()
trap 'kill "${pids[@]}" 2>/dev/null' EXIT

swiftc -swift-version 5 page_test.swift -o out/page_test & a=$!
./make_clips.sh || exit 1
wait $a || exit 1
$PY serve_clips.py & pids+=($!)
sleep 1
$PY engine_test.py > out/engine.txt 2>&1 & a=$!
$PY captions_test.py > out/captions.txt 2>&1 & b=$!
wait $a $b

for part in page:8810 captions:8820; do
  port=${part#*:} name=${part%:*}
  SA_PORT=$port SA_HOME="$PWD/out/$name-home" SA_CACHE="$PWD/out/$name-cache" $PY ../app/server.py 2> "out/$name-log.txt" & pids+=($!)
done
sleep 2
mkdir -p out/pictures
out/page_test page http://127.0.0.1:8810/ out/pictures > out/page.txt 2>&1 & a=$!
out/page_test captions http://127.0.0.1:8820/ out/pictures > out/page-captions.txt 2>&1 & b=$!
wait $a $b

bad=0
for f in engine captions page page-captions; do
  printf '\n### %s\n' "$f"; cat "out/$f.txt"
  grep -q '^ok ' "out/$f.txt" || { echo "FAIL $f printed no results"; bad=1; }
done
if grep -qE '^FAIL|Traceback' out/engine.txt out/captions.txt out/page.txt out/page-captions.txt; then bad=1; fi
[ $bad = 0 ] && printf '\nAll tests passed.\n' || printf '\nSomething failed: look for FAIL above.\n'
exit $bad
