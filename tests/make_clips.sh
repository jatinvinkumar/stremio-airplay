#!/bin/bash
# Makes eight one-minute test clips in tests/clips, one per kind of file the app has to handle.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p clips
[ ! -e clips/done ] || exit 0
F="ffmpeg -nostdin -y -v error -threads 3"
V="testsrc2=s=1280x720:r=24000/1001:d=60"
A6="aevalsrc=0.2*sin(440*2*PI*t)|0.2*sin(550*2*PI*t)|0.2*sin(660*2*PI*t)|0.1*sin(60*2*PI*t)|0.2*sin(770*2*PI*t)|0.2*sin(880*2*PI*t):c=5.1:s=48000:d=60"
C=captions
pids=()

# H.264 with uneven keyframes, a dubbed track first and the original second
$F -f lavfi -i "$V" -f lavfi -i "$A6" -f lavfi -i "sine=300:d=60" -map 0 -map 1 -map 2 -c:v libx264 -pix_fmt yuv420p -bf 3 -g 113 -sc_threshold 0 \
  -force_key_frames 3.1,5.7,11.3,12.0,19.9,31.4,33.3 -c:a:0 ac3 -c:a:1 aac -metadata:s:a:0 language=rus -metadata:s:a:0 title="Дубляж" -metadata:s:a:1 language=eng \
  clips/Test.Irregular.2020.720p.x264.mkv & pids+=($!)
# 10-bit HDR with DTS sound
$F -f lavfi -i "$V" -f lavfi -i "$A6" -c:v libx265 -preset ultrafast -x265-params log-level=error:keyint=90:bframes=4:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc \
  -pix_fmt yuv420p10le -color_primaries bt2020 -color_trc smpte2084 -colorspace bt2020nc -c:a dca -strict -2 -b:a 1509k clips/Test.HDR.DTS.2021.1080p.x265.mkv & pids+=($!)
$F -f lavfi -i "$V" -f lavfi -i "sine=500:d=60" -c:v libx264 -pix_fmt yuv420p -bf 2 -g 97 -c:a aac clips/Test.Mp4.2019.mp4 & pids+=($!)
# two kinds Apple can't play, so the app converts them
$F -f lavfi -i "$V" -f lavfi -i "$A6" -c:v libvpx-vp9 -deadline realtime -cpu-used 8 -b:v 2M -c:a libopus -b:a 256k -af aformat=channel_layouts=5.1 clips/Test.Vp9.Opus.2022.webm & pids+=($!)
$F -f lavfi -i "$V" -f lavfi -i "sine=700:d=60" -c:v mpeg4 -q:v 4 -c:a libmp3lame clips/Test.Old.1999.avi & pids+=($!)
for p in "${pids[@]}"; do wait "$p"; done

# the same pictures again with captions: three SRT tracks, ASS, and MP4 text
$F -i clips/Test.Irregular.2020.720p.x264.mkv -i $C/rus.srt -i $C/eng.srt -i $C/sdh.srt -map 0 -map 1 -map 2 -map 3 -c copy \
  -metadata:s:s:0 language=rus -metadata:s:s:0 title=Full -metadata:s:s:1 language=eng -metadata:s:s:1 title=Full \
  -metadata:s:s:2 language=eng -metadata:s:s:2 title=SDH -disposition:s:0 0 -disposition:s:2 hearing_impaired clips/Test.Captions.2023.mkv
$F -i clips/Test.HDR.DTS.2021.1080p.x265.mkv -i $C/eng.srt -map 0 -map 1 -c copy -c:s ass -metadata:s:s:0 language=eng -disposition:s:0 0 clips/Test.HDR.Ass.2024.mkv
$F -i clips/Test.Mp4.2019.mp4 -i $C/eng.srt -i $C/rus.srt -map 0 -map 1 -map 2 -c copy -c:s mov_text -metadata:s:s:0 language=eng -metadata:s:s:1 language=rus clips/Test.Tx3g.2025.mp4
touch clips/done
