#!/bin/bash
# Consolidated audit: unit suite + every live battery against production.
set -u
cd /home/user/vision-ai
export LIVE_BASE=https://vision-ai-backend-production.up.railway.app
export LIVE_TOKEN=$(cat /home/user/backend-token.txt)
OUT=/home/user/audit_r1_r5.log
echo "== AUDIT $(date -u +%FT%TZ) ==" > $OUT

echo "-- unit tests" >> $OUT
python3 -m pytest tests-backend -q >> $OUT 2>&1

echo "-- live battery (M-level)" >> $OUT
python3 -u Scripts/live_battery.py /home/user/audit_battery.json >> $OUT 2>&1
tail -1 /home/user/audit_battery.json >/dev/null 2>&1

echo "-- R1 large (model + builder + agent)" >> $OUT
python3 -u Scripts/r1_large_live.py /home/user/audit_r1.json >> $OUT 2>&1

echo "-- R2 improve" >> $OUT
python3 -u Scripts/r2_improve_live.py /home/user/audit_r2.json >> $OUT 2>&1

echo "-- R3 media" >> $OUT
python3 -u Scripts/r3_media_live.py /home/user/audit_r3_media >> $OUT 2>&1

echo "-- R4 memory (includes a real service restart)" >> $OUT
python3 -u Scripts/r4_memory_live.py /home/user/audit_r4.json >> $OUT 2>&1

echo "-- R5 models (includes an agent job)" >> $OUT
python3 -u Scripts/r5_models_live.py /home/user/audit_r5.json >> $OUT 2>&1

echo "== DONE ==" >> $OUT
