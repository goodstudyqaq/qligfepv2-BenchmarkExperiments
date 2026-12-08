#!/bin/bash
# Hybrid-topology (tmd) inputs for every edge of a mapping.json, both legs, with David's QligFEP.
#
#   QLIGFEP_SRC=/path/to/QligFEP/src [KARTOGRAF=/path/with/kartograf>=1.2.0] [QPY=python] \
#       ./build_all.sh SRC WORK
#
# SRC   mapping.json, protein.pdb, water.pdb and <ligand>.{lib,prm,pdb,sdf}
# WORK  gets 1.water/ and 2.protein/ with FEP_<a>_<b>/inputfiles; edges already built are skipped.
# QLIGFEP_SRC must be the feature/hybrid-topology branch (--hybrid-topology). Afterwards:
#   python finalise.py WORK DATASET [--langevin]      and      python check_poses.py SRC WORK/2.protein
set -u
SRC=$(realpath "$1"); WORK=$(realpath -m "$2")
QPY=${QPY:-$HOME/micromamba/envs/qligfep_new/bin/python}
export PATH=$(dirname "$QPY"):$PATH PYTHONPATH=${KARTOGRAF:+$KARTOGRAF:}$QLIGFEP_SRC
"$QPY" -c "
import json
for e in json.load(open('$SRC/mapping.json'))['edges']: print(e['from'], e['to'])" > "$WORK.edges" || exit 1
for leg in 1.water 2.protein; do
  mkdir -p "$WORK/$leg"
  ln -sf "$SRC"/*.lib "$SRC"/*.prm "$SRC"/*.pdb "$SRC"/*.sdf "$WORK/$leg/"
done
while read -r a b; do
  for pair in "1.water water" "2.protein protein"; do
    set -- $pair
    [ -f "$WORK/$1/FEP_${a}_${b}/inputfiles/dualtop.top" ] && continue
    (cd "$WORK/$1" && "$QPY" -m QligFEP.CLI.qligfep_cli --lig1 "$a" --lig2 "$b" -FF AMBER14sb --system "$2" \
       --cluster SNELLIUS --sphereradius 25 --cysbond auto --start 0.5 --temperature 298 --replicates 1 \
       --sampling sigmoidal --timestep 2fs --hybrid-topology tmd > "log_${a}_${b}.txt" 2>&1 || echo "FAILED $1 $a $b")
  done
done < "$WORK.edges"
rm -f "$WORK.edges"
for leg in 1.water 2.protein; do
  echo "$leg: $(ls -d "$WORK/$leg"/FEP_*/inputfiles/dualtop.top 2>/dev/null | wc -l) edges built"
done
