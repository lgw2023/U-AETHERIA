#!/bin/zsh
set -eu
cd "${0:A:h}"
umask 077
cp ../QIGUANG-H10-READ-R09/review/reading.mp4 review/fixed.mp4
cmp ../QIGUANG-H10-READ-R09/review/reading.mp4 review/fixed.mp4
cp ../QIGUANG-H10-READ-R09/logs/reading-decode.json logs/fixed-decode.json
ffmpeg -v error -y -i review/fixed.mp4 -i review/reading.mp4 -filter_complex '[0:v][1:v]hstack=inputs=2[out]' -map '[out]' -an -c:v libx264 -threads 2 -preset veryfast -crf 14 -pix_fmt yuv420p -movflags +faststart review/pair.mp4
ffprobe -v error -count_frames -show_entries stream=nb_read_frames,avg_frame_rate,width,height,duration -of json review/pair.mp4 >logs/pair-decode.json
ffmpeg -v error -y -i review/pair.mp4 -ss 7.5333 -frames:v 1 -q:v 1 -vf scale=1200:-2 review/pair.jpg
ffmpeg -v error -y -i review/reading.mp4 -vf 'select=eq(n\,85)+eq(n\,192)+eq(n\,321)+eq(n\,355)+eq(n\,402)+eq(n\,460)+eq(n\,516)+eq(n\,607)+eq(n\,820)+eq(n\,982)+eq(n\,1089)+eq(n\,1330),scale=312:-2,tile=4x3' -frames:v 1 -q:v 2 review/reading.jpg
./run compare.py
