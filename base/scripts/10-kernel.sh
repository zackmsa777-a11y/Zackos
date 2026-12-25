#!/bin/bash
set -uo pipefail
LFS=/app/lfs_build
STAMPS="$LFS/.stamps10"
mkdir -p "$STAMPS"
LOG="$LFS/ch10_output.log"

run_step () {
  local name="$1"
  local script="$2"
  if [ -f "$STAMPS/$name" ]; then
    echo "[$(date +%T)] $name already done" | tee -a "$LOG"
    return 0
  fi
  echo "[$(date +%T)] === $name ===" | tee -a "$LOG"
  if bash /app/lfs_build/scripts/chroot-run.sh "$script" >> "$LOG" 2>&1; then
    touch "$STAMPS/$name"
    echo "[$(date +%T)] === $name DONE ===" | tee -a "$LOG"
  else
    echo "[$(date +%T)] !!! $name FAILED !!!" | tee -a "$LOG"
    exit 1
  fi
}

source_dir="$(cd "$(dirname "$0")/../.." && pwd)/system/kernel"
staged="$LFS/patches/kernel-configs"
if [[ -d "$source_dir" && ! "$source_dir" -ef "$staged" ]]; then
  install -d "$staged" || exit 1
  install -m644 "$source_dir"/linux.sha256 "$source_dir"/config-*-lfs-12.4-bochs-drm.config "$staged/" || exit 1
fi
[[ -f "$staged/linux.sha256" ]] || { echo "Stage system/kernel/ in $staged." >&2; exit 1; }
run_step "fstab"  /scripts_chroot/fstab.sh
read -r _ archive < "$staged/linux.sha256" || exit 1
run_step "${archive%.tar.xz}" /scripts_chroot/kernel.sh

echo "[$(date +%T)] === CHAPTER 10 COMPLETE ===" | tee -a "$LOG"
