#!/usr/bin/python3
"""Clean up a routed board before the ground fill: vias out of solder pads, and vias too close together.

  /usr/bin/python3 vias_out_of_pads.py board.kicad_pcb [--skip U1.129 ...] [--max-pad 1.4] [--plane-layers In2.Cu]

1. deletes zero-length track pieces;
2. moves every via that sits in an SMD pad to the nearest free spot beside it (an open via drains solder from the
   joint), joined by a short track on each layer that used it. Three tries: a 0.2 mm stub within 2 mm, 0.15 mm
   within 3 mm, then 0.127 mm at JLCPCB's own minimums; last, it drags the other layers' track ends with the via;
3. pushes apart vias whose holes are closer than 0.35 mm (different nets) or 0.254 mm (same net).
A move is kept only if it clears all other copper and holes on both outer layers and, for a net that has a plane
area on --plane-layers, stays inside that area. Pads whose smaller side is over --max-pad mm (exposed pads under
chips, bare test pads) are left alone, as is anything named with --skip.
Prints each via it could not move: those are real congestion (fix the placement or accept them), and re-routing
the whole board only moves them elsewhere. Rewrites the board in place: work on a copy.
Tracks are deleted as text because removing them through pcbnew crashes its Python bindings.
"""
import sys, math
sys.path.insert(0, "/usr/lib/python3/dist-packages")
import pcbnew
import re, argparse
ap = argparse.ArgumentParser(); ap.add_argument("board"); ap.add_argument("--skip", nargs="*", default=[], help="REF.PAD or REF")
ap.add_argument("--max-pad", type=float, default=1.4); ap.add_argument("--plane-layers", default="", help="comma list; default: every inner layer")
A = ap.parse_args(); path = A.board
# (as text: removing tracks through pcbnew crashes its Python bindings)
n0 = 0
def drop(m):
    global n0
    a = [float(x) for x in m.group(1, 2, 3, 4)]
    if abs(a[0] - a[2]) < 0.001 and abs(a[1] - a[3]) < 0.001: n0 += 1; return ""
    return m.group(0)
txt = re.sub(r'\n\s*\(segment\s*\(start ([-\d.]+) ([-\d.]+)\)\s*\(end ([-\d.]+) ([-\d.]+)\)(?:[^()]|\([^()]*\))*\)', drop, open(path).read())
open(path, "w").write(txt)
b = pcbnew.LoadBoard(path)
DIFF, SAME, M, CLR, HOLE, EDGE = 0.35e6, 0.254e6, 0.012e6, 0.14e6, 0.215e6, 0.32e6
L = [pcbnew.F_Cu, pcbnew.B_Cu]
SKIP = set(A.skip)
PLANES = [x for x in A.plane_layers.split(",") if x]
V = pcbnew.VECTOR2I

tr = list(b.GetTracks())
vias = [t for t in tr if t.GetClass() == "PCB_VIA"]
segs = [t for t in tr if t.GetClass() != "PCB_VIA"]
pads = [q for f in b.GetFootprints() for q in f.Pads()]
smd = [q for q in pads if q.GetAttribute() == pcbnew.PAD_ATTRIB_SMD and min(q.GetSize().x, q.GetSize().y) <= A.max_pad * 1e6
       and q.GetParentFootprint().GetReference() not in SKIP and q.GetParentFootprint().GetReference() + "." + q.GetNumber() not in SKIP]
holes = [(v, None, v.GetDrillValue()) for v in vias] + [(q, q.GetPosition(), max(q.GetDrillSize().x, q.GetDrillSize().y)) for q in pads if q.GetDrillSize().x > 0]
bb = b.GetBoardEdgesBoundingBox()
home = {}                                             # net -> its layer-3 area, shrunk so a via ring fits inside
for z in b.Zones():
    inner = z.GetLayerName() in PLANES if PLANES else z.GetLayerName() not in ("F.Cu", "B.Cu")
    if inner and z.GetNetCode() > 0:
        p = pcbnew.SHAPE_POLY_SET(z.Outline()); p.Deflate(int(0.45e6), pcbnew.CORNER_STRATEGY_CHAMFER_ALL_CORNERS, 10000); home.setdefault(z.GetNetCode(), []).append(p)

def need(a, c): return SAME if a.GetNetCode() == c.GetNetCode() and a.GetNetCode() > 0 else DIFF
def gap(pa, da, pb, db): return math.hypot(pa.x - pb.x, pa.y - pb.y) - (da + db) / 2
def sd(p, q, a, c):
    def pt(p, a, c):
        vx, vy = c[0] - a[0], c[1] - a[1]; l = vx * vx + vy * vy
        t = 0 if l == 0 else max(0, min(1, ((p[0] - a[0]) * vx + (p[1] - a[1]) * vy) / l))
        return math.hypot(p[0] - a[0] - t * vx, p[1] - a[1] - t * vy)
    def cr(o, a, c): return (a[0] - o[0]) * (c[1] - o[1]) - (a[1] - o[1]) * (c[0] - o[0])
    if p != q and a != c and cr(p, q, a) * cr(p, q, c) < 0 and cr(a, c, p) * cr(a, c, q) < 0: return 0
    return min(pt(p, a, c), pt(q, a, c), pt(a, p, q), pt(c, p, q))
def geo(o, l):
    if isinstance(o, pcbnew.PCB_VIA):
        c = (o.GetX(), o.GetY()); return [(c, c, o.GetWidth(l) / 2)]
    if isinstance(o, pcbnew.PCB_TRACK):
        return [((o.GetStart().x, o.GetStart().y), (o.GetEnd().x, o.GetEnd().y), o.GetWidth() / 2)]
    ps = pcbnew.SHAPE_POLY_SET(); o.TransformShapeToPolygon(ps, l, 0, 5000, pcbnew.ERROR_INSIDE)
    ol = ps.Outline(0); pts = [(ol.CPoint(i).x, ol.CPoint(i).y) for i in range(ol.PointCount())]
    return [(pts[i], pts[(i + 1) % len(pts)], 0) for i in range(len(pts))]
def dist(g1, g2): return min(sd(p, q, a, c) - r - s for p, q, r in g1 for a, c, s in g2)
PADG = {}
def g(o, l):
    if isinstance(o, pcbnew.PAD):
        k = (o.GetParentFootprint().GetReference(), o.GetNumber(), l)
        if k not in PADG: PADG[k] = geo(o, l)
        return PADG[k]
    return geo(o, l)
def in_pad(v):
    pos = v.GetPosition()
    for q in smd:
        if abs(q.GetPosition().x - pos.x) > 4e6 or abs(q.GetPosition().y - pos.y) > 4e6: continue
        l = pcbnew.F_Cu if q.IsOnLayer(pcbnew.F_Cu) else pcbnew.B_Cu
        if q.HitTest(pos) or dist(geo(v, l), g(q, l)) < 0.03e6: return q
    return None
def ok(v, mine):
    pos = v.GetPosition(); c = (pos.x, pos.y); r = v.GetWidth(pcbnew.F_Cu) / 2 + EDGE
    if not (bb.GetLeft() + r < pos.x < bb.GetRight() - r and bb.GetTop() + r < pos.y < bb.GetBottom() - r): return False
    if v.GetNetCode() in home and not any(p.Contains(pos) for p in home[v.GetNetCode()]): return False
    if in_pad(v): return False
    for o, op, od in holes:
        if o is v: continue
        if isinstance(o, pcbnew.PCB_VIA): op = o.GetPosition()
        if gap(pos, v.GetDrillValue(), op, od) < (need(v, o) if isinstance(o, pcbnew.PCB_VIA) else DIFF) + M / 2: return False
    hole = [(c, c, v.GetDrillValue() / 2)]
    box = v.GetBoundingBox()
    for m in mine: box.Merge(m.GetBoundingBox())
    box.Inflate(int(1e6))
    for o in segs + vias + pads:
        if o is v or any(o is m for m in mine) or o.GetNetCode() == v.GetNetCode(): continue
        if not box.Intersects(o.GetBoundingBox()): continue
        for l in L:
            if not o.IsOnLayer(l): continue
            so = g(o, l)
            if dist(hole, so) < HOLE: return False
            for m in [v] + mine:
                if m.IsOnLayer(l) and dist(g(m, l), so) < CLR: return False
        if isinstance(o, pcbnew.PCB_VIA):
            oh = [((o.GetX(), o.GetY()),) * 2 + (o.GetDrillValue() / 2,)]
            for m in mine:
                if dist(g(m, m.GetLayer()), oh) < HOLE: return False
    return True
def ring(R, step=5):
    return sorted(((dx, dy) for dx in range(-R, R + 1, step) for dy in range(-R, R + 1, step) if (dx or dy)), key=lambda d: d[0] ** 2 + d[1] ** 2)
def ends(v):
    old = v.GetPosition()
    return [(s, 0) for s in segs if s.GetNetCode() == v.GetNetCode() and s.GetStart() == old] + \
           [(s, 1) for s in segs if s.GetNetCode() == v.GetNetCode() and s.GetEnd() == old]

# 2. vias out of pads
moved = stuck = 0
for v in vias:
    q = in_pad(v)
    if not q: continue
    old = V(v.GetPosition())
    layers = {s.GetLayer() for s, _ in ends(v)} | {pcbnew.F_Cu if q.IsOnLayer(pcbnew.F_Cu) else pcbnew.B_Cu}
    done = False
    for w, R in ((0.2, 200), (0.15, 300), (0.127, 300)):
        if w < 0.13: CLR, HOLE, DIFF = 0.128e6, 0.205e6, 0.25e6      # last resort: JLCPCB's own minimums, no margin
        for dx, dy in ring(R):
            new = V(old.x + dx * 10000, old.y + dy * 10000)
            v.SetPosition(new)
            mine = []
            for l in layers:
                t = pcbnew.PCB_TRACK(b); t.SetStart(old); t.SetEnd(new); t.SetWidth(int(w * 1e6)); t.SetLayer(l); t.SetNetCode(v.GetNetCode()); mine.append(t)
            if ok(v, mine):
                for t in mine: b.Add(t); segs.append(t)
                done = True; break
        if done: break
    if not done:                                      # second way: drag the other layers' track ends along with the via
        v.SetPosition(old)
        lp = pcbnew.F_Cu if q.IsOnLayer(pcbnew.F_Cu) else pcbnew.B_Cu
        drag = [(s_, w_) for s_, w_ in ends(v) if s_.GetLayer() != lp]
        for dx, dy in ring(150):
            new = V(old.x + dx * 10000, old.y + dy * 10000)
            for s_, w_ in drag: (s_.SetStart if w_ == 0 else s_.SetEnd)(new)
            v.SetPosition(new)
            t = pcbnew.PCB_TRACK(b); t.SetStart(old); t.SetEnd(new); t.SetWidth(int(0.15e6)); t.SetLayer(lp); t.SetNetCode(v.GetNetCode())
            if ok(v, [t] + [s_ for s_, _ in drag]):
                b.Add(t); segs.append(t); done = True; break
            for s_, w_ in drag: (s_.SetStart if w_ == 0 else s_.SetEnd)(old)
        if not done: v.SetPosition(old)
    CLR, HOLE, DIFF = 0.14e6, 0.215e6, 0.35e6
    moved += done; stuck += not done
    print(f"  {'moved' if done else 'STUCK'} {v.GetNetname().split('_source')[0]} via at {q.GetParentFootprint().GetReference()}.{q.GetNumber()}" + (f" by ({dx/100:+.2f},{-dy/100:+.2f})" if done else ""))

# 3. hole spacing
fixed = failed = 0
pairs = [(a, c) for i, a in enumerate(vias) for c in vias[i + 1:] if gap(a.GetPosition(), a.GetDrillValue(), c.GetPosition(), c.GetDrillValue()) < need(a, c)]
for a, c in pairs:
    if gap(a.GetPosition(), a.GetDrillValue(), c.GetPosition(), c.GetDrillValue()) >= need(a, c): continue
    done = False
    for dx, dy in ring(60, 2):
        for v in (a, c):
            old = V(v.GetPosition()); mine = ends(v); new = V(old.x + dx * 10000, old.y + dy * 10000)
            for s, w in mine: (s.SetStart if w == 0 else s.SetEnd)(new)
            v.SetPosition(new)
            if ok(v, [s for s, _ in mine]): done = True; break
            for s, w in mine: (s.SetStart if w == 0 else s.SetEnd)(old)
            v.SetPosition(old)
        if done: break
    fixed += done; failed += not done
    if not done: print(f"  TOO CLOSE, no legal move: {a.GetNetname()} / {c.GetNetname()} at KiCad ({a.GetX()/1e6:.2f}, {a.GetY()/1e6:.2f}) mm")
pcbnew.ZONE_FILLER(b).Fill(b.Zones())
pcbnew.SaveBoard(path, b)
print(f"vias_out_of_pads: {n0} zero-length pieces removed; vias out of pads: {moved} moved, {stuck} stuck; close pairs: {fixed} fixed, {failed} left")
