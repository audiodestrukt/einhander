#!/usr/bin/env bash
# route_dense.sh — boards with a fine-pitch part over inner planes: script the plane fan-out, lock it,
# and give the router only the signals, on the outer layers. Headless (no live KiCad).
#
#   bash scripts/route_dense.sh
#   POUR="GND:In1.Cu V3V3:In2.Cu" FAB=jlcpcb PASSES=20 FREERT=~/.local/bin/freert260 bash scripts/route_dense.sh
#
#   1 export   tsci export the placed board; outline gate
#   2 prep     merge_nets, prep_board: strip routing, pour the inner planes, fab rules in the .kicad_pro
#   3 rules    STOP unless the default net class is the fab's (a 0.2 mm clearance on 0.4 mm pitch is unroutable)
#   4 fan-out  fanout_dense.py: every plane-net SMD pad gets its via (dog-bones at the chip, grid in the
#              exposed pad, a via beside each capacitor pad), checked for clearance, locked
#   5 gate     DRC: no errors, and no plane net left open. Stuck pads are placement work: stop here.
#   6 route    Freerouting, --keep-routing --outer-only, ended by its pass count so it saves
#   7 verify   refill, drc_check, dfm_check, check_floating, check_route
set -eu
cd "$(dirname "$0")/.."
export PATH="$HOME/.bun/bin:$PATH"
SRC=index.circuit.tsx; BOARD=index.circuit.kicad_pcb; PRO=index.circuit.kicad_pro
KPY="${CIRCUIT_SKILLS_KICAD_PYTHON:-/usr/bin/python3}"
FAB="${FAB:-jlcpcb}"; POUR="${POUR:-GND:In1.Cu V3V3:In2.Cu}"
export FREERT="${FREERT:-$HOME/.local/bin/freert260}"
mkdir -p build
q() { grep -v 'Debug: Adding duplicate image handler' || true; }

echo "[1/7] export the placed board + outline gate"
./node_modules/.bin/tsci export -f kicad_pcb "$SRC" -o "$BOARD" 2>&1 | grep -iE 'exported|error:' || true
node scripts/outline-check.mjs "$SRC" || { [ "${FORCE:-}" = 1 ] || { echo "fix placement"; exit 1; }; }

echo "[2/7] nets, strip routing, inner planes, fab rules"
python3 scripts/merge_nets.py "$BOARD" --write | tail -1
POURS=""; for p in $POUR; do POURS="$POURS --pour $p"; done
"$KPY" scripts/prep_board.py "$BOARD" $POURS --fab "$FAB" 2>&1 | grep -E '^prep_board' || true

echo "[3/7] the rules the router will get"
python3 - "$PRO" <<'EOF'
import json, sys
c = json.load(open(sys.argv[1]))['net_settings']['classes'][0]
print(f"      default class: track {c['track_width']} mm, clearance {c['clearance']} mm, via {c['via_diameter']}/{c['via_drill']} mm")
if c['clearance'] > 0.16 or c['track_width'] > 0.16:
    sys.exit("      these are not fab minimums: a fine-pitch part cannot escape with them. Fix the .kicad_pro first.")
EOF

echo "[4/7] plane fan-out by script (locked)"
"$KPY" scripts/fanout_dense.py "$BOARD" ${FANOUT_ARGS:-} 2>&1 | q || { [ "${FORCE:-}" = 1 ] || { echo "stuck pads: move those parts, then re-run"; exit 1; }; }

echo "[5/7] gate: fan-out is DRC-clean and every plane net is closed"
kicad-cli pcb drc --format json --severity-error -o build/fanout-drc.json "$BOARD" >/dev/null
python3 - "$BOARD" <<'EOF'
import json, re, sys
d = json.load(open('build/fanout-drc.json'))
zones = set(re.findall(r'\(zone\s*\(net \d+\)\s*\(net_name "([^"]+)"', open(sys.argv[1]).read()))
bad = [v for v in d['violations'] if v['type'] in ('clearance', 'hole_clearance', 'shorting_items', 'hole_to_hole', 'annular_width', 'via_diameter', 'copper_edge_clearance')]
plane_open = [u for u in d['unconnected_items'] if any(f'[{z}]' in u['items'][0]['description'] for z in zones)]
print(f"      {len(bad)} copper errors, {len(plane_open)} plane-net items open, {len(d['unconnected_items']) - len(plane_open)} signal connections left for the router")
sys.exit(1 if bad or plane_open else 0)
EOF

echo "[6/7] route the signals: outer layers only, fan-out kept"
cp "$BOARD" build/fanout.kicad_pcb; cp "$PRO" build/fanout.kicad_pro
rm -f build/routed.kicad_pcb
"$KPY" scripts/route_kicad_dsn.py build/fanout.kicad_pcb -o build/routed.kicad_pcb --backend freerouting \
  --keep-routing --outer-only --passes "${PASSES:-20}" --time "${MAXT:-900}" 2>&1 | grep -E '^route_kicad_dsn|candidate|failed' || true
[ -s build/routed.kicad_pcb ] || { echo "the router saved nothing"; exit 1; }
cp build/routed.kicad_pcb "$BOARD"

echo "[7/7] verify"
"$KPY" scripts/zone_fill.py "$BOARD" 2>&1 | q | tail -1
python3 scripts/drc_check.py "$BOARD" | tail -2
"$KPY" scripts/dfm_check.py "$BOARD" 2>&1 | q | grep -E '✗|✓' || true
"$KPY" scripts/check_floating.py "$BOARD" 2>&1 | q | tail -1
"$KPY" scripts/board_metrics.py "$BOARD" 2>/dev/null | grep -E 'Cu"|track_mm_total|"vias"' | head -6 || true
"$KPY" scripts/check_route.py "$BOARD" 2>&1 | q | grep -E '^[A-Z].*/|vias in pads:' || true
