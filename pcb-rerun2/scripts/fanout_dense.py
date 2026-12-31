#!/usr/bin/python3
"""fanout_dense.py — lay the plane fan-out by script BEFORE any router runs, and lock it.

  /usr/bin/python3 fanout_dense.py board.kicad_pcb [-o out.kicad_pcb] [--nets GND V3V3]
                                   [--via 0.5/0.3] [--track 0.2] [--clearance 0.127] [--hole-gap 0.25]

Why: on a board with inner planes, the hard copper is the escape of the fine-pitch part's supply pins and
of every decoupling capacitor around it. Left to an autorouter those become tracks on the signal layers
(or signals pushed onto the planes). Here every SMD pad of a plane net gets its via first:

  dense part pin  (part with >= 16 pads)   a dog-bone along the pin's own axis: inward (under the chip,
                                            between the pin row and the exposed pad) first, then outward
  exposed pad     (smaller side >= 1.4 mm)  a grid of vias inside the pad
  any other pad   (capacitor, regulator)    a via beside the pad, away from the part's other pads first

A pad within reach of a via already placed for its net shares it. Each via and stub is checked against
every other-net pad on both outer layers, every drilled hole, and the copper placed so far; nothing is
placed that does not clear. Pads with no legal spot are listed and the exit code is 1: those are placement
questions (move the capacitor), not something a router fixes. Plane nets default to the nets that own a
zone on an inner layer. Placed copper is locked so routers treat it as fixed. Run KiCad DRC afterwards.
"""
import sys, math, argparse
sys.path.insert(0, "/usr/lib/python3/dist-packages")
import pcbnew

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("board"); ap.add_argument("-o", "--output")
ap.add_argument("--nets", nargs="*", default=[]); ap.add_argument("--via", nargs="+", default=["0.6/0.3", "0.5/0.3"], help="pad/hole mm, tried in order: the first that fits is used")
ap.add_argument("--track", type=float, default=0.2); ap.add_argument("--clearance", type=float, default=None, help="default: the board's default net class, at least 0.127")
ap.add_argument("--hole-gap", type=float, default=0.25, help="hole edge to hole edge, mm")
ap.add_argument("--dense-pads", type=int, default=16); ap.add_argument("--share", type=float, default=1.2, help="reuse a same-net via within this many mm")
ap.add_argument("--skip", nargs="*", default=[], help="REF or REF.PAD to leave alone")
A = ap.parse_args()
SIZES = [tuple(float(x) for x in v.split("/")) for v in A.via]
VIA_D, VIA_H = SIZES[0]; VR = VIA_D / 2
mm, nm = pcbnew.ToMM, pcbnew.FromMM

b = pcbnew.LoadBoard(A.board)
if A.clearance is None:
    A.clearance = max(0.127, mm(b.GetDesignSettings().m_NetSettings.GetDefaultNetclass().GetClearance()))
CLR = A.clearance + 0.015                      # margin for rounding
planes = set(A.nets)
if not planes:
    for z in b.Zones():
        if not z.GetIsRuleArea() and any(pcbnew.In1_Cu <= l <= pcbnew.In30_Cu and l not in (pcbnew.F_Cu, pcbnew.B_Cu) for l in z.GetLayerSet().Seq()):
            planes.add(z.GetNetname())
planes.discard("")
if not planes:
    sys.exit("fanout_dense: no plane nets (no zones on inner layers; pass --nets)")


class Rect:
    """A pad as a rotated rectangle (round and custom shapes are taken at their bounding size: conservative)."""
    def __init__(s, pad):
        p = pad.GetPosition(); s.x, s.y = mm(p.x), mm(p.y)
        if pad.GetShape(pcbnew.F_Cu if pad.IsOnLayer(pcbnew.F_Cu) else pcbnew.B_Cu) == pcbnew.PAD_SHAPE_CUSTOM:
            bb = pad.GetBoundingBox(); s.hx, s.hy, a = mm(bb.GetWidth()) / 2, mm(bb.GetHeight()) / 2, 0.0
            c = bb.GetCenter(); s.x, s.y = mm(c.x), mm(c.y)
        else:
            sz = pad.GetSize(pcbnew.F_Cu if pad.IsOnLayer(pcbnew.F_Cu) else pcbnew.B_Cu)
            s.hx, s.hy, a = mm(sz.x) / 2, mm(sz.y) / 2, math.radians(pad.GetOrientation().AsDegrees())
        s.c, s.s = math.cos(a), math.sin(a)        # KiCad angles are counter-clockwise with y down
        s.net = pad.GetNetname(); s.pad = pad
        s.front, s.back = pad.IsOnLayer(pcbnew.F_Cu), pad.IsOnLayer(pcbnew.B_Cu)
        d = pad.GetDrillSize(); s.hole = mm(max(d.x, d.y)) / 2 if pad.HasHole() else 0.0
        s.smd = not pad.HasHole()
    def local(s, x, y):
        dx, dy = x - s.x, y - s.y
        return dx * s.c - dy * s.s, dx * s.s + dy * s.c
    def world(s, u, v):
        return s.x + u * s.c + v * s.s, s.y - u * s.s + v * s.c
    def dist(s, x, y):
        u, v = s.local(x, y)
        return math.hypot(max(abs(u) - s.hx, 0), max(abs(v) - s.hy, 0))


pads = [Rect(p) for f in b.GetFootprints() for p in f.Pads()]
holes = [(r.x, r.y, r.hole) for r in pads if r.hole]            # x, y, radius
new_vias, new_segs = [], []                                     # (x, y, net) / (x1, y1, x2, y2, w, front, net)
for t in b.GetTracks():                                         # copper already on the board is an obstacle too
    if t.GetClass() == "PCB_VIA":
        q = t.GetPosition(); new_vias.append((mm(q.x), mm(q.y), t.GetNetname(), mm(t.GetWidth(pcbnew.F_Cu)) / 2, mm(t.GetDrillValue()) / 2, False))
    else:
        s0, s1 = t.GetStart(), t.GetEnd()
        new_segs.append((mm(s0.x), mm(s0.y), mm(s1.x), mm(s1.y), mm(t.GetWidth()), t.GetLayer() == pcbnew.F_Cu, t.GetNetname(), False))
edge = b.GetBoardEdgesBoundingBox()
X0, Y0, X1, Y1 = mm(edge.GetLeft()) + 0.5, mm(edge.GetTop()) + 0.5, mm(edge.GetRight()) - 0.5, mm(edge.GetBottom()) - 0.5


def seg_pt(x1, y1, x2, y2, px, py):
    dx, dy = x2 - x1, y2 - y1; L = dx * dx + dy * dy
    t = 0 if L == 0 else max(0, min(1, ((px - x1) * dx + (py - y1) * dy) / L))
    return math.hypot(px - x1 - t * dx, py - y1 - t * dy)


def samples(x1, y1, x2, y2, step=0.05):
    n = max(1, int(math.hypot(x2 - x1, y2 - y1) / step))
    return [(x1 + (x2 - x1) * i / n, y1 + (y2 - y1) * i / n) for i in range(n + 1)]


def via_ok(x, y, net, own):
    if not (X0 <= x <= X1 and Y0 <= y <= Y1):
        return False
    for r in pads:
        if abs(r.x - x) > 12 or abs(r.y - y) > 12:
            continue
        d = r.dist(x, y)
        if r.net != net:
            if d < VR + CLR:
                return False
        elif r is not own and r.smd and min(r.hx, r.hy) < 0.7 and d < VR * 0.6:
            return False                                         # not inside another small pad of its own net
        if r.hole and math.hypot(r.x - x, r.y - y) < r.hole + VIA_H / 2 + A.hole_gap:
            return False
    for vx, vy, vnet, vr, vh, _ in new_vias:
        d = math.hypot(vx - x, vy - y)
        if d < vh + VIA_H / 2 + A.hole_gap or (vnet != net and d < vr + VR + CLR):
            return False
    for x1, y1, x2, y2, w, _, snet, _ in new_segs:
        if snet != net and seg_pt(x1, y1, x2, y2, x, y) < w / 2 + VR + CLR:
            return False
    return True


def stub_ok(x1, y1, x2, y2, w, front, net):
    pts = samples(x1, y1, x2, y2)
    for r in pads:
        if r.net == net or not (r.front if front else r.back):
            continue
        if abs(r.x - x1) > 12 or abs(r.y - y1) > 12:
            continue
        if any(r.dist(px, py) < w / 2 + CLR for px, py in pts):
            return False
    for hx, hy, hr in holes:
        if any(math.hypot(hx - px, hy - py) < hr + w / 2 + 0.2 for px, py in pts):
            # a hole of the stub's own net pad is fine only at the ends; keep it simple: reject
            return False
    for vx, vy, vnet, vr, vh, _ in new_vias:
        if vnet != net and seg_pt(x1, y1, x2, y2, vx, vy) < vr + w / 2 + CLR:
            return False
    for a1, b1, a2, b2, w2, f2, snet, _ in new_segs:
        if snet != net and f2 == front and any(seg_pt(a1, b1, a2, b2, px, py) < (w + w2) / 2 + CLR for px, py in pts):
            return False
    return True


def place(r, cands, w):
    """First candidate (via point, stub start) that clears; shares a via of the same net when one is near."""
    front = r.front
    for vx, vy, vnet, vr, vh, mine in sorted(new_vias, key=lambda v: math.hypot(v[0] - r.x, v[1] - r.y)):
        d = math.hypot(vx - r.x, vy - r.y)
        if d > A.share:
            break
        if vnet == r.net and stub_ok(r.x, r.y, vx, vy, w, front, r.net):
            new_segs.append((r.x, r.y, vx, vy, w, front, r.net, True)); return "shared"
    for x, y in cands:
        if via_ok(x, y, r.net, r) and stub_ok(r.x, r.y, x, y, w, front, r.net):
            new_vias.append((x, y, r.net, VR, VIA_H / 2, True)); new_segs.append((r.x, r.y, x, y, w, front, r.net, True)); return "via"
    return None


skip = set(A.skip); done = {"via": 0, "shared": 0, "grid": 0}; stuck = []
fps = sorted(b.GetFootprints(), key=lambda f: -len(f.Pads()))
for f in fps:
    ref = f.GetReference(); fc = f.GetPosition(); fx, fy = mm(fc.x), mm(fc.y)
    mine = [r for r in pads if r.pad.GetParentFootprint() is not None and r.pad.GetParentFootprint().GetReference() == ref and r.pad.GetParentFootprint().GetPosition() == fc]
    dense = len(mine) >= A.dense_pads
    for r in mine:
        if r.net not in planes or not r.smd or ref in skip or f"{ref}.{r.pad.GetNumber()}" in skip:
            continue
        w = min(A.track, 2 * min(r.hx, r.hy))
        if dense and w > 0.15 and 2 * min(r.hx, r.hy) <= 0.25: w = 0.15      # neck: a stub as wide as a fine-pitch pin sits on the clearance limit
        if min(r.hx, r.hy) >= 0.7:                               # exposed pad: a grid of vias inside it
            n = 0; pitch = max(1.0, VIA_H + A.hole_gap + 0.3)
            nu, nv = max(1, int((2 * r.hx - VIA_D) / pitch) + 1), max(1, int((2 * r.hy - VIA_D) / pitch) + 1)
            for i in range(nu):
                for j in range(nv):
                    u = (i - (nu - 1) / 2) * pitch; v = (j - (nv - 1) / 2) * pitch
                    x, y = r.world(u, v)
                    if via_ok(x, y, r.net, r):
                        new_vias.append((x, y, r.net, VR, VIA_H / 2, True)); n += 1
            done["grid"] += n
            if not n: stuck.append(f"{ref}.{r.pad.GetNumber()} {r.net} (exposed pad)")
            continue
        long_u = r.hx >= r.hy                                    # the pad's long axis, in its own frame
        half, side = (r.hx, r.hy) if long_u else (r.hy, r.hx)
        def at(along, across):
            return r.world(along, across) if long_u else r.world(across, along)
        ox, oy = at(1, 0); out = 1 if math.hypot(ox - fx, oy - fy) > math.hypot(r.x - fx, r.y - fy) else -1
        how = None
        for VIA_D, VIA_H in SIZES:
            VR = VIA_D / 2
            cands = []
            if dense:
                for g in (0.14, 0.25, 0.4, 0.6):                     # inward first, then outward, straight then staggered
                    for lat in (0, 0.2, -0.2):
                        cands.append(at(-out * (half + VR + g), lat))
                for g in (0.14, 0.3, 0.5, 0.8, 1.1, 1.5):
                    for lat in (0, 0.2, -0.2, 0.4, -0.4):
                        cands.append(at(out * (half + VR + g), lat))
            else:
                for g in (0.15, 0.3, 0.5, 0.8, 1.2):
                    cands.append(at(out * (half + VR + g), 0))           # away from the part's centre along the pad
                    cands.append(at(0, side + VR + g)); cands.append(at(0, -(side + VR + g)))
                    cands.append(at(out * (half + VR + g), side + VR)); cands.append(at(out * (half + VR + g), -(side + VR)))
                for g in (0.15, 0.4):
                    cands.append(at(-out * (half + VR + g), 0))
            how = place(r, cands, w)
            if how: break
        VIA_D, VIA_H = SIZES[0]; VR = VIA_D / 2
        if how: done[how] += 1
        else: stuck.append(f"{ref}.{r.pad.GetNumber()} {r.net}")

for x, y, net, vr, vh, is_new in new_vias:
    if not is_new: continue
    v = pcbnew.PCB_VIA(b); v.SetPosition(pcbnew.VECTOR2I(nm(x), nm(y))); v.SetViaType(pcbnew.VIATYPE_THROUGH)
    v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); v.SetDrill(nm(2 * vh)); v.SetWidth(pcbnew.F_Cu, nm(2 * vr))
    v.SetNet(b.FindNet(net)); v.SetLocked(True); b.Add(v)
for x1, y1, x2, y2, w, front, net, is_new in new_segs:
    if not is_new or math.hypot(x2 - x1, y2 - y1) < 0.001: continue
    t = pcbnew.PCB_TRACK(b); t.SetStart(pcbnew.VECTOR2I(nm(x1), nm(y1))); t.SetEnd(pcbnew.VECTOR2I(nm(x2), nm(y2)))
    t.SetWidth(nm(w)); t.SetLayer(pcbnew.F_Cu if front else pcbnew.B_Cu); t.SetNet(b.FindNet(net)); t.SetLocked(True); b.Add(t)
pcbnew.ZONE_FILLER(b).Fill(b.Zones())
pcbnew.SaveBoard(A.output or A.board, b)
print(f"fanout_dense: plane nets {sorted(planes)}; vias {" then ".join(A.via)} mm ({sum(1 for v in new_vias if v[5] and v[3] < SIZES[0][0] / 2 - 1e-6)} at a smaller size), clearance {A.clearance} mm; {done['via']} pads with their own via, "
      f"{done['shared']} sharing one, {done['grid']} vias in exposed pads; {len(stuck)} stuck")
for s in stuck: print("  stuck:", s)
sys.exit(1 if stuck else 0)
