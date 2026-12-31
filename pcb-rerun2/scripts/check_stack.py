#!/usr/bin/python3
"""Parts facing each other between two stacked boards: does anything on one sit over something on the other?

  /usr/bin/python3 check_stack.py upper.kicad_pcb lower.kicad_pcb --at X,Y [--gap 1.5] [--ignore J1,J2]
        [--upper-side back] [--lower-side back] [--stacked] [--heights heights.json]

--at is where the upper board's centre sits on the lower board (mm from the lower board's centre, x right, y up,
lower board's KiCad front view), as in check_mating.py. By default the upper board is turned over (mirror in x);
--stacked keeps both the same way up. --upper-side / --lower-side name the sides that face each other
(front or back, default back and back: a module mounted behind a carrier, both seen from their fronts).
Parts are taken as the box around their SMD pads. Without --heights every overlap is reported, to be judged by
hand against --gap (the mated connector height). With --heights {"REF or value": mm} an overlap fails only when the
two heights add up to more than the gap; a part with no height listed always counts.
Connectors that mate (--ignore) are left out. Exits 1 if anything is reported.
"""
import sys, json, argparse
sys.path.insert(0, "/usr/lib/python3/dist-packages")
import pcbnew
ap = argparse.ArgumentParser(); ap.add_argument("upper"); ap.add_argument("lower"); ap.add_argument("--at", required=True)
ap.add_argument("--gap", type=float, default=1.5); ap.add_argument("--ignore", default="J1,J2"); ap.add_argument("--stacked", action="store_true")
ap.add_argument("--upper-side", default="back", choices=["front", "back"]); ap.add_argument("--lower-side", default="back", choices=["front", "back"]); ap.add_argument("--heights")
A = ap.parse_args(); ax, ay = (float(v) for v in A.at.split(",")); ign = set(A.ignore.split(","))
H = json.load(open(A.heights)) if A.heights else {}
mm = pcbnew.ToMM
def parts(path, side):
    b = pcbnew.LoadBoard(path); e = b.GetBoardEdgesBoundingBox(); c = e.GetCenter(); L = pcbnew.B_Cu if side == "back" else pcbnew.F_Cu; out = []
    for f in b.GetFootprints():
        ps = [p for p in f.Pads() if p.GetAttribute() == pcbnew.PAD_ATTRIB_SMD]
        if not f.GetReference() or f.GetReference() in ign or not ps or not all(p.IsOnLayer(L) for p in ps): continue
        bb = ps[0].GetBoundingBox()
        for p in ps: bb.Merge(p.GetBoundingBox())
        out.append((f.GetReference(), f.GetValue(), mm(bb.GetLeft() - c.x), mm(bb.GetRight() - c.x), mm(c.y - bb.GetBottom()), mm(c.y - bb.GetTop())))
    return out, mm(e.GetWidth()) / 2, mm(e.GetHeight()) / 2
up, hw, hh = parts(A.upper, A.upper_side)
up = [(r, v, *((ax + x0, ax + x1) if A.stacked else (ax - x1, ax - x0)), ay + y0, ay + y1) for r, v, x0, x1, y0, y1 in up]
lo, _, _ = parts(A.lower, A.lower_side)
under = [c for c in lo if c[3] > ax - hw and c[2] < ax + hw and c[5] > ay - hh and c[4] < ay + hh]
print(f"check_stack: {len(up)} upper parts; {len(under)} lower parts under the upper board:", sorted(c[0] for c in under))
h = lambda p: H.get(p[0], H.get(p[1]))
n = 0
for m in up:
    for c in under:
        if m[2] < c[3] and c[2] < m[3] and m[4] < c[5] and c[4] < m[5]:
            a, d = h(m), h(c)
            if a is not None and d is not None and a + d <= A.gap: continue
            n += 1; print(f"  {m[0]} ({m[1]}) is over lower {c[0]} ({c[1]})" + (f": {a} + {d} mm > {A.gap} mm" if a is not None and d is not None else f": add the two heights and compare with {A.gap} mm"))
print("check_stack:", "nothing overlaps" if not n else f"{n} overlap(s)")
sys.exit(1 if n else 0)
