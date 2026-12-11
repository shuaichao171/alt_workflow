#!/bin/sh
# 混音：旁白在上，配乐在旁白出现时自动压低（侧链），整体响度归一到 -16 LUFS
ffmpeg -v error -y -i audio/voice.wav -i audio/music.wav -filter_complex \
 "[0]aformat=channel_layouts=stereo,asplit=2[v][sc];[1]volume=0.35[m];[m][sc]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=450[md];[v][md]amix=inputs=2:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11[a]" \
 -map "[a]" -ar 48000 audio/mix.wav
