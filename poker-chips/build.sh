#!/usr/bin/env bash
# Rigenera STL, etichette e progetto 3MF per un taglio.  Uso: ./build.sh 10
set -euo pipefail
cd "$(dirname "$0")"
V="${1:-10}"
mkdir -p stl
openscad -D 'parte="corpo"' -o "stl/fiche-$V-corpo.stl" fiche.scad
openscad -D 'parte="spot"'  -o "stl/fiche-$V-spot.stl"  fiche.scad
python3 etichette.py "$V"
python3 make_3mf.py "$V"
