#!/usr/bin/env bash
# Run every Cody job in order. Safe to rerun: finished jobs are skipped.
# Survives a Hermes disconnect: setsid -f bash cody/queue.sh   (progress: .cody/queue.log)
cd "$(dirname "$0")/.." || exit 1
mkdir -p .cody
exec 9>.cody/lock; flock -n 9 || { echo "already running"; exit 0; }
exec >>.cody/queue.log 2>&1
echo "== start $(date '+%F %T')"
python3 -u cody/cody.py cody/jobs.json server
python3 -u cody/cody.py cody/jobs_fix.json server
python3 -u cody/cody.py cody/jobs_ui.json app/lib/views
echo "== end $(date '+%F %T')"
