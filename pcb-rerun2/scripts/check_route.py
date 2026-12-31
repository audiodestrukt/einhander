#!/usr/bin/python3
"""What a rule check does not report about a routed board.

  /usr/bin/python3 check_route.py board.kicad_pcb [--pairs USB_DP:USB_DM ...] [--nets XIN XOUT ...]
                                  [--power V5 V3V3 ...] [--skip U1.129 ...] [--max-pad 1.4] [--max-skew MM] [--max-pair-vias N]

- differential pairs: routed length of each line, the difference, and vias per line. Pairs named X_P/X_N, X+/X-
  or XDP/XDM (XD+/XD-) are found by name; --pairs adds others;
- --nets: length and via count of single nets that matter (crystal, clocks);
- --power: vias and track length by width for each supply net (a supply carried on a 0.15 mm track shows here);
- every via inside an SMD pad (pads over --max-pad mm on their smaller side are exposed or test pads: ignored).
Lengths are copper length, not delay. Exits 1 when a pair breaks --max-skew / --max-pair-vias; in-pad vias are
listed but do not fail the run (some are accepted on purpose).
"""
import sys, collections, re, argparse
sys.path.insert(0, "/usr/lib/python3/dist-packages")
import pcbnew
ap = argparse.ArgumentParser(); ap.add_argument("board"); ap.add_argument("--pairs", nargs="*", default=[]); ap.add_argument("--nets", nargs="*", default=[])
ap.add_argument("--power", nargs="*", default=[]); ap.add_argument("--skip", nargs="*", default=[]); ap.add_argument("--max-pad", type=float, default=1.4)
ap.add_argument("--max-skew", type=float); ap.add_argument("--max-pair-vias", type=int)
A = ap.parse_args()
b = pcbnew.LoadBoard(A.board); mm = pcbnew.ToMM
base = lambda n: n.split("_source_net")[0]
L, V, W = collections.Counter(), collections.Counter(), collections.defaultdict(collections.Counter)
vias = []
for t in b.GetTracks():
    n = base(t.GetNetname())
    if t.Type() == pcbnew.PCB_VIA_T: V[n] += 1; vias.append(t)
    else: L[n] += mm(t.GetLength()); W[n][round(mm(t.GetWidth()), 2)] += mm(t.GetLength())
names = {base(str(n)) for n in b.GetNetsByName().keys()}
pairs = [tuple(p.split(":")) for p in A.pairs]
for n in sorted(names):
    for a, c in (("_P", "_N"), ("+", "-"), ("DP", "DM"), ("D+", "D-")):
        if n.endswith(a) and n[:-len(a)] + c in names and (n, n[:-len(a)] + c) not in pairs: pairs.append((n, n[:-len(a)] + c))
bad = 0
if pairs: print(f"{'pair':24s}   P mm   N mm   skew  vias P/N")
for p, n in pairs:
    skew = abs(L[p] - L[n]); flag = ""
    if A.max_skew is not None and skew > A.max_skew: flag += "  SKEW"
    if A.max_pair_vias is not None and max(V[p], V[n]) > A.max_pair_vias: flag += "  VIAS"
    if V[p] != V[n]: flag += "  (unequal vias)"
    bad += ("SKEW" in flag) + ("VIAS" in flag)
    print(f"{p + ' / ' + n:24s} {L[p]:6.1f} {L[n]:6.1f} {skew:6.1f}   {V[p]}/{V[n]}{flag}")
for n in A.nets: print(f"{n:12s}{L[n]:6.1f} mm, {V[n]} vias")
for n in A.power: print(f"{n:8s} vias {V[n]:3d}  track mm by width {({k: round(v, 1) for k, v in sorted(W[n].items())})}")
n = 0
for f in b.GetFootprints():
    for pad in f.Pads():
        ref = f.GetReference()
        if pad.GetAttribute() != pcbnew.PAD_ATTRIB_SMD or min(pad.GetSize().x, pad.GetSize().y) > A.max_pad * 1e6 or ref in A.skip or f"{ref}.{pad.GetNumber()}" in A.skip: continue
        for v in vias:
            if pad.HitTest(v.GetPosition()): n += 1; print("  via in pad", ref, pad.GetNumber(), base(v.GetNetname()))
print("vias in pads:", n)
sys.exit(1 if bad else 0)
