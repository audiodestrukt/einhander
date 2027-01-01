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
#   7 gates    drc_check, dfm_check (hole spacing, via sizes), check_floating, no via in an SMD pad.
#              Any failure: exit 1, the routed board goes to build/rejected.kicad_pcb, no fab/ folder.
#   8 bundle   make_fab.sh, then check_cpl.py (placement rotations against the library footprints)
# Exit 0 means the board and fab/ can be uploaded as they are. There is no "bundle anyway".
set -eu
cd "$(dirname "$0")/.."
export PATH="$HOME/.bun/bin:$PATH"
SRC=index.circuit.tsx; BOARD=index.circuit.kicad_pcb; PRO=index.circuit.kicad_pro
KPY="${CIRCUIT_SKILLS_KICAD_PYTHON:-/usr/bin/python3}"
FAB="${FAB:-jlcpcb}"; POUR="${POUR:-GND:In1.Cu V3V3:In2.Cu}"
export FREERT="${FREERT:-$HOME/.local/bin/freert260}"
HOLE_GAP="${HOLE_GAP:-0.5}"   # drilled hole edge to edge, mm: the figure dfm_check gates on
mkdir -p build
q() { grep -v 'Debug: Adding duplicate image handler' || true; }

echo "[1/8] export the placed board + outline gate"
./node_modules/.bin/tsci export -f kicad_pcb "$SRC" -o "$BOARD" 2>&1 | grep -iE 'exported|error:' || true
node scripts/outline-check.mjs "$SRC" || { [ "${FORCE:-}" = 1 ] || { echo "fix placement"; exit 1; }; }

echo "[2/8] nets, strip routing, inner planes, fab rules"
python3 scripts/merge_nets.py "$BOARD" --write | tail -1
POURS=""; for p in $POUR; do POURS="$POURS --pour $p"; done
"$KPY" scripts/prep_board.py "$BOARD" $POURS --fab "$FAB" 2>&1 | grep -E '^prep_board' || true

echo "[3/8] the rules the router will get"
python3 - "$PRO" <<'EOF'
import json, sys
c = json.load(open(sys.argv[1]))['net_settings']['classes'][0]
print(f"      default class: track {c['track_width']} mm, clearance {c['clearance']} mm, via {c['via_diameter']}/{c['via_drill']} mm")
if c['clearance'] > 0.16 or c['track_width'] > 0.16:
    sys.exit("      these are not fab minimums: a fine-pitch part cannot escape with them. Fix the .kicad_pro first.")
EOF

echo "[4/8] plane fan-out by script (locked)"
"$KPY" scripts/fanout_dense.py "$BOARD" --hole-gap "$HOLE_GAP" ${FANOUT_ARGS:-} 2>&1 | q || { [ "${FORCE:-}" = 1 ] || { echo "stuck pads: move those parts, then re-run"; exit 1; }; }

echo "[5/8] gate: fan-out is DRC-clean and every plane net is closed"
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

echo "[6/8] route the signals: outer layers only, fan-out kept"
cp "$BOARD" build/fanout.kicad_pcb; cp "$PRO" build/fanout.kicad_pro
rm -f build/routed.kicad_pcb
"$KPY" scripts/route_kicad_dsn.py build/fanout.kicad_pcb -o build/routed.kicad_pcb --backend freerouting \
  --keep-routing --outer-only --hole-gap "$HOLE_GAP" --no-via-in-pad --passes "${PASSES:-20}" --time "${MAXT:-900}" 2>&1 | grep -E '^route_kicad_dsn|candidate|failed' || true
[ -s build/routed.kicad_pcb ] || { echo "the router saved nothing"; exit 1; }
cp build/routed.kicad_pcb "$BOARD"

echo "[7/8] order gates: every one must pass, or there is no board and no bundle"
"$KPY" scripts/zone_fill.py "$BOARD" 2>&1 | q | tail -1
FAIL=""
gate() { local name="$1"; shift; if "$@" > "build/gate-$name.log" 2>&1; then echo "      pass  $name"; else echo "      FAIL  $name   (build/gate-$name.log)"; grep -E '✗|FAIL|UNVERIFIED|via in pad|unconnected=|^ +[0-9.]+ mm ' "build/gate-$name.log" | head -8 | sed 's/^/            /'; FAIL="$FAIL $name"; fi; }
gate drc          python3 scripts/drc_check.py "$BOARD"
gate dfm          "$KPY" scripts/dfm_check.py "$BOARD" --hole-gap "$HOLE_GAP"
gate floating     "$KPY" scripts/check_floating.py "$BOARD"
gate vias-in-pads bash -c "'$KPY' scripts/check_route.py '$BOARD' ${ROUTE_ARGS:-} | tee /dev/stderr | grep -qx 'vias in pads: 0'"
grep -E '^[A-Z].*/' build/gate-vias-in-pads.log | sort -u | sed 's/^/      /' || true
"$KPY" scripts/board_metrics.py "$BOARD" 2>/dev/null | grep -E 'Cu"|track_mm_total|"vias"' | head -6 || true
if [ -n "$FAIL" ]; then
  mv "$BOARD" build/rejected.kicad_pcb; cp build/fanout.kicad_pcb "$BOARD"; rm -rf fab
  echo "NOT ORDERABLE:$FAIL. The routed board is build/rejected.kicad_pcb; $BOARD is back to the fan-out; fab/ removed."
  exit 1
fi

echo "[8/8] fab bundle, and the placement rotations against the library footprints"
rm -rf fab
bash scripts/make_fab.sh "$BOARD" "${NAME:-$(basename "$PWD")}" "${FAB_TARGET:-both}" 2>&1 | grep -E 'CPL:|DONE|⚠' || true
if "$KPY" scripts/check_cpl.py "$BOARD" fab/*-cpl.csv > build/gate-cpl.log 2>&1; then echo "      pass  placement rotations ($(grep -c '^  ok' build/gate-cpl.log) parts)"
else grep -E 'FAIL|UNVERIFIED' build/gate-cpl.log | sed 's/^/      /'; rm -rf fab; echo "NOT ORDERABLE: placement rotations (build/gate-cpl.log). fab/ removed."; exit 1; fi
echo "ORDERABLE: $BOARD and fab/ passed every gate."
