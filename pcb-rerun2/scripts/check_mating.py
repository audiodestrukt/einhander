#!/usr/bin/python3
"""Do two boards that plug together agree, pad by pad?   (a module on its carrier, a daughterboard, a mezzanine)

  /usr/bin/python3 check_mating.py upper.kicad_pcb lower.kicad_pcb --at X,Y
        [--upper-refs J1,J2] [--lower-refs J1,J2] [--face-to-face | --stacked] [--rot DEG]
        [--tol-along 0.06] [--tol-across 0.4] [--allow LOWER_NET=UPPER_NET ...] [--max-pad N]

Every pad of the upper board's connectors is laid onto the lower board by POSITION and the nets are compared, so
the result does not depend on how either footprint numbers its pads (drawings of mezzanine connectors often do
not number the contacts at all, and plug and socket libraries number them differently).

  --at X,Y        where the upper board's centre sits on the lower board, in mm from the lower board's centre,
                  x right and y up as the lower board is drawn in KiCad (its front view).
  --face-to-face  (default) the upper board is turned over onto the lower one: its connectors are on its back and
                  the lower board's are on its front, or the upper's are on its back and the lower's on its back
                  with the upper mounted behind. Either way the two KiCad top views are mirror images in x.
  --stacked       both boards face the same way (pin headers through both): no mirror.
  --rot           extra rotation of the upper board about its centre, degrees counter-clockwise, applied first.
Centres are the centres of each board's Edge.Cuts bounding box.

A pad is right when it lands on exactly one lower pad and (a) the nets have the same name, or (b) the lower pad is
unused, and the upper pad is unused or ground, or (c) the pair is listed with --allow (for example a carrier's
unused lanes grounded on the module: --allow DSI_D2_P=GND). Net names are compared after dropping tscircuit's
"_source_net_N" suffix. Exits 1 on any mismatch. Test the checker once by shifting --at by one pad pitch: it must fail.
"""
import sys, math, argparse
sys.path.insert(0, "/usr/lib/python3/dist-packages")
import pcbnew
ap = argparse.ArgumentParser(); ap.add_argument("upper"); ap.add_argument("lower"); ap.add_argument("--at", required=True)
ap.add_argument("--upper-refs", default="J1,J2"); ap.add_argument("--lower-refs", default="J1,J2")
g = ap.add_mutually_exclusive_group(); g.add_argument("--face-to-face", action="store_true"); g.add_argument("--stacked", action="store_true")
ap.add_argument("--rot", type=float, default=0); ap.add_argument("--tol-along", type=float, default=0.06); ap.add_argument("--tol-across", type=float, default=0.4)
ap.add_argument("--allow", nargs="*", default=[]); ap.add_argument("--max-pad", type=int, help="ignore pads numbered above this (shell / mounting pads)")
ap.add_argument("--ground", default="GND")
A = ap.parse_args()
ax, ay = (float(v) for v in A.at.split(","))
allow = {tuple(a.split("=")) for a in A.allow}
net = lambda n: "" if n.startswith("unconnected") or not n else n.split("_source_net")[0]
def pads(path, refs):
    b = pcbnew.LoadBoard(path); c = b.GetBoardEdgesBoundingBox().GetCenter(); out = []
    for f in b.GetFootprints():
        if f.GetReference() in refs:
            for p in f.Pads():
                if A.max_pad and p.GetNumber().isdigit() and int(p.GetNumber()) > A.max_pad: continue
                q = p.GetPosition(); bb = p.GetBoundingBox()
                out.append((f.GetReference(), p.GetNumber(), pcbnew.ToMM(q.x - c.x), pcbnew.ToMM(c.y - q.y), net(p.GetNetname()), bb.GetWidth() >= bb.GetHeight()))
    return out
up, lo = pads(A.upper, A.upper_refs.split(",")), pads(A.lower, A.lower_refs.split(","))
if not up or not lo: sys.exit(f"check_mating: no pads found (upper {len(up)}, lower {len(lo)}): check --upper-refs / --lower-refs")
cs, sn = math.cos(math.radians(A.rot)), math.sin(math.radians(A.rot))
bad = used = 0
for ref, num, x, y, un, wide in up:
    x, y = x * cs - y * sn, x * sn + y * cs
    X, Y = (ax + x if A.stacked else ax - x), ay + y
    # "along" the connector is the direction the pads are narrow in; a pad wider than tall sits in a column
    hit = [l for l in lo if (abs(l[2] - X) < (A.tol_across if l[5] else A.tol_along) and abs(l[3] - Y) < (A.tol_along if l[5] else A.tol_across))]
    if len(hit) != 1: bad += 1; print(f"  {ref}.{num} ({un or 'unused'}) lands on {len(hit)} lower pads at ({X:.2f}, {Y:.2f})"); continue
    lr, ln, _, _, cn, _ = hit[0]
    if cn: used += 1
    if un == cn or (cn, un) in allow: continue
    if not cn and un in ("", A.ground): continue
    bad += 1
    print(f"  {ref}.{num} '{un or 'unused'}' lands on lower {lr}.{ln} '{cn or 'unused'}'" + ("  (drives an unused pad)" if not cn else ""))
print(f"check_mating: {len(up)} upper pads, {used} land on a used lower pad, {bad} wrong")
sys.exit(1 if bad else 0)
