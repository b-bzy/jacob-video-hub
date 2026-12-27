#!/bin/bash
# usage: bash scripts/audit_silence.sh <media> [min_dur=0.3] [noise_db=-30] [audio_index=0]
set -euo pipefail
F="${1:-}"; D="${2:-0.3}"; N="${3:--30}"; A="${4:-0}"
[[ -f "$F" && "$A" =~ ^[0-9]+$ ]] || { echo "请给出有效文件与从 0 开始的音轨编号" >&2; exit 2; }
printf '扫描 %s（音轨 %s，阈值 %ss / %sdB）\n' "$F" "$A" "$D" "$N"
if ! log=$(ffmpeg -nostdin -nostats -hide_banner -xerror -i "$F" -map "0:a:$A" \
    -af "silencedetect=noise=${N}dB:d=${D}" -abort_on empty_output -f null - 2>&1); then
    printf '%s\n扫描失败，无法判定停顿\n' "$log" >&2
    exit 2
fi
printf '%s\n' "$log" | awk '
    /silence_(start|end):/ {print}
    /silence_end:/ {count++}
    END {printf "近静默候选 %d 处，逐处复听人声并核对操作画面。\n", count+0}'
