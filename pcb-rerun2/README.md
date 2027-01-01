# pcb-rerun2 — einhander routed again with the current pcb-layout skill (2026-12-31)

Third pass at the same circuit and the same placement (`index.circuit.tsx`, `modules/`, `lib/`,
`imports/` are copied unchanged from [`../pcb-rerun`](../pcb-rerun)). Only the pipeline changed:
the headless bare-board path (`prep_board.py` + `route_eval.py`) instead of `route4.sh` over KiCad IPC.

## Update, same day: the rules were wrong, and `scripts/route_dense.sh`

Every run above was routed with **0.2 mm track and 0.2 mm clearance**, not JLCPCB's 0.15 / 0.127:
`prep_board.py` applied the fab rules and its last save then rewrote the `.kicad_pro` with pcbnew's default
net class. The RP2040's pins are 0.2 mm apart, so nothing could pass beside a pin. Fixed in this folder's
`scripts/prep_board.py`; the tables above describe the wrong-rules runs and are kept as the record.

With the rules right, Freerouting 2.6.0 on the outer layers only (`route_kicad_dsn.py --outer-only`, new):

|                               | open | shorts | track on planes | vias | track | vias in pads | hole pairs < 0.5 mm | route time |
|-------------------------------|------|--------|-----------------|------|-------|--------------|---------------------|-----------|
| no scripted fan-out (control) | 0    | 0      | 0               | 71   | 939 mm | 0           | 6                   | 3 s |
| `route_dense.sh` (applied)    | 0    | 0      | 0               | 89   | 917 mm | 6           | 4                   | 5 s |

`route_dense.sh` = export, planes + fab rules, **stop if the net class is not the fab's**, `fanout_dense.py`
(every GND/3V3 SMD pad gets its via before routing: dog-bones under the chip, a 3 x 3 grid in the exposed
pad, a via beside each capacitor pad; 60 vias, 0 stuck, DRC-clean, locked), then signals only.
On this board the fan-out was not what made it route: the control is as good or better. Its value here is
that power never depends on the router (the control left 71 mm of GND/3V3 as tracks) and that stuck pads
show up as placement questions before any routing. The hole pairs are 0.43-0.49 mm, above JLCPCB's 0.2 mm.

## Update 2: the pipeline ends in an orderable board or in no board

The board above still failed our own order checks (4 hole pairs under 0.5 mm, 6 vias in the flash chip's
pads, placement rotations unchecked). `route_dense.sh` now closes all three and refuses to leave a bundle
otherwise:

- `route_kicad_dsn.py --hole-gap 0.5 --no-via-in-pad`: via keep-outs in the router's input, round every
  drilled hole and on every SMD pad, plus a via-to-via clearance. The router cannot place those vias;
- step 7 gates are hard: `drc_check`, `dfm_check`, `check_floating`, no via in an SMD pad. A failure exits 1,
  moves the routed board to `build/rejected.kicad_pcb` and deletes `fab/`;
- step 8 builds `fab/` and runs `scripts/check_cpl.py`: every placed part's pads must lie on its
  `imports/` footprint at the rotation in the placement file.

This board, two runs: 0 open, 0 shorts, 0 hole pairs under 0.5 mm, 0 vias in pads, 76-84 vias,
995-1032 mm of track, USB skew 0.2-2.2 mm with no vias, 27 of 27 rotations confirmed. `NAME=einhander bash
scripts/route_dense.sh` prints `ORDERABLE`. Left to JLCPCB's placement preview: a tape orientation they
correct on their side, which no offline check sees.

**Correction:** the first bundle from this pipeline listed all 27 parts as Top. 18 of them (the 0402/0805
parts round the RP2040) are on the bottom: tscircuit exports every footprint as front-side. `make_fab.sh`
now takes the side from the pads and `check_cpl.py` fails on a mismatch. Assembly is two-sided.

## Result (wrong-rules runs)

|                      | Shipped `../pcb` (July, hand-finished) | `../pcb-rerun` (Oct, unattended) | this run |
|----------------------|------|------|------|
| Shorts               | 0    | 0    | 0 |
| Unconnected          | 0    | 2    | **0** |
| Clearance errors     | —    | 0    | 0 |
| Hand steps           | 3 patch scripts | 0 | 0 (one scripted via-upsize pass) |
| Track length         | 1464 mm | 1421 mm | 1343 mm |
| Vias                 | 49   | 32   | 59 |
| Signal track on plane layers | 0 | 0 | **427 mm** (In1 256, In2 172) |

`drc_check.py`: CLEAN. `check_floating.py`: OK. Both planes fill as one island.

## Open points before ordering this one

- **Signals run through the GND and 3V3 plane layers** (KEYn, ENC_*, RUN, VBUS, XIN, QSPI_SD0/SD3,
  USB_DM). TraceMaker has no outer-layers-only switch; a track keepout on the inner layers also
  stopped its vias (0 vias, 29 open), so that test says nothing about an outer-only route.
- **USB pair is not routed as a pair**: DP 31.5 mm with no vias, DM 26.5 mm with 2 vias, DM partly on In2.
  Full-speed USB tolerates this; it is not what you would draw by hand.
- **`dfm_check.py` still flags** 4 hole pairs at 0.30-0.38 mm edge to edge and 7 vias with a 0.10 mm
  annular ring. Both are inside JLCPCB's published limits (0.2 mm hole to hole, 0.1 mm ring) and
  tighter than the script's own 0.5 / 0.13 mm thresholds. 11 of 18 small vias were enlarged to
  0.6/0.3; the other 7 have no room.
- **11 vias sit in SMD pads** (Y1, C12, C2, C5, C7, C10, C_IN, U2.1, J1.14): order plugged vias or move them.
  `vias_out_of_pads.py` moved all of them but created 3 shorts, so it was not applied.
- `fab/` was generated to prove the bundle builds; CPL rotations are unchecked.

## Router comparison (same board, same gates, `route-evals/20261231-100321/summary.md`)

| backend | shorts | open | DFM | clearance | vias | track mm | time |
|---|---|---|---|---|---|---|---|
| tracemaker (applied) | 0 | 0 | 4 | 0 | 59 | 1343 | 92 s |
| srj:all | 0 | 0 | 3 | 119 | 72 | 1374 | 26 s |
| srj-legal:all | 0 | 0 | 14 | 0 | 100 | 2017 | 172 s |
| srj:outer | 3 | 0 | 3 | 136 | 87 | 1370 | 22 s |
| freerouting 2.2.4 | 0 | 38 | 0 | 1 | 47 | 173 | 21 s |
| freerouting 2.1.0 | no session saved in 190 s | | | | | | |
| freerouting 2.6.0 (20 passes) | 0 | 8 | 0 | 0 | 75 | 886 | ~300 s |
| freerouting 2.6.0 + tracemaker tail | 0 | 3 | 1 | 0 | 78 | 974 | +120 s |

Freerouting 2.6.0 (`route-evals/20261231-fr260/`) has no vias in pads, but leaves 8 connections open and puts
678 mm of track on the plane layers (In1 320, In2 359); TraceMaker closed 5 of the 8, the other three pins
(XIN, QSPI_SD2, KEY3 at U1) are boxed in by Freerouting's copper. It needs `--passes`: under a time limit
alone it is killed without saving.

Freerouting 2.2.4 did far worse here than in `../pcb-rerun` (2 open): on the bare-board path the planes go
out as real planes and it stops with 38 connections unrouted.

## Reproduce

```bash
npm ci
export PATH="$HOME/.bun/bin:$PATH"
./node_modules/.bin/tsci export -f kicad_pcb index.circuit.tsx -o index.circuit.kicad_pcb
node scripts/outline-check.mjs index.circuit.tsx
/usr/bin/python3 scripts/prep_board.py index.circuit.kicad_pcb --pour GND:In1.Cu --pour V3V3:In2.Cu --fab jlcpcb
python3 ~/.claude/skills/pcb-layout/scripts/route_eval.py index.circuit.kicad_pcb \
  --backends freerouting,tracemaker,srj:outer,srj:all,srj-legal:all --time 180 --apply
python3 scripts/drc_check.py index.circuit.kicad_pcb
```

No running KiCad or IPC server is needed. TraceMaker ran under `systemd-run --user --scope -p MemoryMax=12G`.
