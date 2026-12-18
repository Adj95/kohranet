#!/usr/bin/env bash
# Download hourly METAR/SYNOP archives for the KohraNet stations from the NOAA
# Global Hourly (ISD) dataset on the AWS Open Data registry (no AWS account needed).
set -euo pipefail
cd "$(dirname "$0")/.."
IDS=$(python3 -c "from kohranet.stations import STATIONS; print(' '.join(s.isd_id for s in STATIONS))")
for y in $(seq 2015 2025); do
  mkdir -p "data/raw/$y"
  for s in $IDS; do
    f="data/raw/$y/$s.csv"
    [ -s "$f" ] || curl -sf -m 300 -o "$f" "https://noaa-global-hourly-pds.s3.amazonaws.com/$y/$s.csv" || rm -f "$f" &
  done
  wait
done
echo "downloaded: $(ls data/raw/*/*.csv | wc -l) files"
