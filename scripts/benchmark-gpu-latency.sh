#!/usr/bin/env bash
# Collect comparable raw fence timings and an optional headless WSI A/B sweep.
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
mode=${1:-all}
case "$mode" in all|native|vtest|vm) ;; *) echo 'Usage: benchmark-gpu-latency.sh [all|native|vtest|vm]' >&2; exit 2;; esac
samples=${VEYKERN_SAMPLES:-100}
repeats=${VEYKERN_REPEATS:-1}
[[ $samples =~ ^[0-9]{1,5}$ && $repeats =~ ^[1-9]$ ]] || exit 2
(( 10#$samples >= 20 && 10#$samples <= 10000 )) || exit 2
samples=$((10#$samples))
image=${VEYKERN_BENCH_IMAGE:-localhost/veykern-vkmark:dev}
runtime=${VEYKERN_RUNTIME:-krun}
native_icd=${VEYKERN_NATIVE_ICD:-/usr/share/vulkan/icd.d/nvidia_icd.json}
venus_icd=${VEYKERN_VENUS_ICD:-/usr/share/vulkan/icd.d/virtio_icd.json}
guest_icd=${VEYKERN_GUEST_ICD:-/usr/share/vulkan/icd.d/virtio_icd.json}
out=${VEYKERN_REPORT_DIR:-"$root/reports/gpu-latency-$(date -u +%Y%m%dT%H%M%SZ)-$$"}
mkdir -p -- "$(dirname -- "$out")"
mkdir -- "$out"
out=$(cd -- "$out" && pwd)
build=$(mktemp -d)
cleanup() { rm -rf -- "$build"; }
mkdir "$build/bin"
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cc -std=c11 -O2 -Wall -Wextra -Werror "$root/examples/gpu-latency/fences.c" -lvulkan -o "$build/bin/fences"
{
    date -u; uname -a
    git -C "$root" rev-parse HEAD
    printf 'samples=%s repeats=%s runtime=%s image=%s\n' "$samples" "$repeats" "$runtime" "$image"
    pacman -Q nvidia-utils libkrun libkrunfw virglrenderer vulkan-virtio vkmark 2>/dev/null || true
    command -v nvidia-smi >/dev/null && nvidia-smi || true
    podman --version || true
    if [[ $mode == all || $mode == vm ]]; then
        "$runtime" --version || true
        podman --remote=false image inspect --format '{{.Id}}' "$image" || true
    fi
} > "$out/environment.txt" 2>&1
printf 'run,exit_code\n' > "$out/status.csv"
failed=0
capture() {
    local label=$1 extension=$2 rc=0
    shift 2
    printf '\n=== %s ===\n' "$label"
    "$@" > "$out/$label.$extension" 2> "$out/$label.log" || rc=$?
    printf '%s,%s\n' "$label" "$rc" >> "$out/status.csv"
    if (( rc != 0 )); then failed=1; fi
    printf 'Exit: %s\n' "$rc"
    tail -n 8 "$out/$label.log"
    return 0
}
vm() {
    local cidfile rc=0 cid session
    session=$(mktemp -d "$build/run.XXXXXXXX") || return 1
    cidfile="$session/cid"
    timeout -k 5s "${VEYKERN_BENCH_TIMEOUT:-90s}" podman --remote=false --runtime "$runtime" run --rm \
        --cidfile "$cidfile" --pull=never --network=none \
        --annotation krun.gpu_flags=962 --annotation krun.ram_mib=4096 \
        -v "$build/bin:/probe:ro" -e "VK_DRIVER_FILES=$guest_icd" \
        -e 'VK_LOADER_LAYERS_DISABLE=~implicit~' -e VN_DEBUG= "$@" || rc=$?
    if [[ -f $cidfile ]]; then
        cid=$(cat -- "$cidfile")
        if [[ $cid =~ ^[[:xdigit:]]{64}$ ]]; then
            timeout -k 2s 10s podman --remote=false rm -f --ignore "$cid" >&2 || true
        fi
        rm -f -- "$cidfile"
    fi
    rmdir -- "$session"
    return "$rc"
}
for ((i=1; i<=repeats; i++)); do
    if [[ $mode == all || $mode == native ]]; then
        capture "native-$i" csv timeout -k 5s 90s env \
            VK_DRIVER_FILES="$native_icd" VK_LOADER_LAYERS_DISABLE='~implicit~' VN_DEBUG= VN_PERF= \
            "$build/bin/fences" native "$samples"
    fi
    if [[ $mode == all || $mode == vtest ]]; then
        capture "vtest-$i" csv timeout -k 5s 90s env \
            VK_DRIVER_FILES="$venus_icd" VK_LOADER_LAYERS_DISABLE='~implicit~' VN_DEBUG=vtest VN_PERF= \
            "$build/bin/fences" venus "$samples"
    fi
    if [[ $mode == all || $mode == vm ]]; then
        for profile in default no_timeline_sync no_async_queue_submit; do
            perf=$profile; [[ $profile == default ]] && perf=
            capture "vm-$profile-$i" csv vm -e "VN_PERF=$perf" "$image" /probe/fences venus "$samples"
        done
        if [[ ${VEYKERN_WSI_SWEEP:-1} == 1 ]]; then
            for profile in default no_timeline_sync no_async_present fifo; do
                perf=$profile; present=mailbox
                if [[ $profile == default || $profile == fifo ]]; then perf=; fi
                [[ $profile != fifo ]] || present=fifo
                capture "wsi-$profile-$i" txt vm -e "VN_PERF=$perf" "$image" \
                    vkmark --winsys headless --size 1920x1080 --present-mode "$present" \
                    -b clear:duration=5.0 -b shading:shading=phong:duration=5.0
                tail -n 5 "$out/wsi-$profile-$i.txt"
            done
        fi
    fi
done
python3 "$root/scripts/summarize-gpu-latency.py" "$out" "$samples" | tee "$out/summary.txt" || failed=1
printf '\nRaw results: %s\n' "$out"
exit "$failed"
