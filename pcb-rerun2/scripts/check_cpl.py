#!/usr/bin/python3
"""check_cpl.py — is each rotation in the placement file the one the assembler will read?

  /usr/bin/python3 check_cpl.py board.kicad_pcb fab/name-cpl.csv [--imports imports]

The placement file carries KiCad's footprint rotation. That number means something only if the footprint's
own zero orientation is the assembler's. tscircuit breaks this in one way: it can write a rotated part's
pads already rotated and report 0 degrees. The board is right and the placement file is 90 degrees off.

For every part in the placement file, from the pad positions on the board:
- a part imported from the JLCPCB/EasyEDA library (imports/<Footprint>.tsx): the board's pads, turned back by
  the reported rotation, must lie on the import's pads. The import is the library footprint, so the
  rotation is then in the library's frame. A part that fits only after another quarter turn FAILS, with the
  rotation it should carry;
- a two-pad part: the pads must lie along the part's own X axis (the library zero for chip parts). Which
  pad is left does not matter for resistors and capacitors;
- the side: the placement file's Layer must be the side the part's SMD pads are on (tscircuit exports every
  footprint as front-side, with a bottom part's pads on B.Cu, so KiCad's own position file says Top);
- anything else (several pads and no import to compare with; or a bottom-side part that is not a plain
  two-pad one) is UNVERIFIED and fails, unless named in --accept.
Exits 1 on any FAIL or UNVERIFIED. What it cannot see: a library part whose tape orientation JLCPCB
corrects on their side. Their placement preview is the only check for that.
"""
import argparse, csv, math, re, sys
from pathlib import Path
sys.path.insert(0, "/usr/lib/python3/dist-packages")
import pcbnew

ap = argparse.ArgumentParser()
ap.add_argument("board"); ap.add_argument("cpl"); ap.add_argument("--imports", default=None)
ap.add_argument("--accept", nargs="*", default=[], help="references checked by hand")
A = ap.parse_args()
imports = Path(A.imports) if A.imports else Path(A.board).resolve().parent / "imports"
PAD = re.compile(r'portHints=\{\["(?:pin)?([^"]+)"\]\}\s+pcbX="([-\d.]+)mm"\s+pcbY="([-\d.]+)mm"')


def centred(pts):
    cx, cy = sum(p[0] for p in pts.values()) / len(pts), sum(p[1] for p in pts.values()) / len(pts)
    return {k: (x - cx, y - cy) for k, (x, y) in pts.items()}


def local_pads(fp):
    """Pad centres in the footprint's own frame, Y up, rotation undone."""
    a = math.radians(fp.GetOrientationDegrees()); out = {}
    for p in fp.Pads():
        if not p.GetNumber() or p.GetNumber() in out:
            continue
        d = p.GetPosition() - fp.GetPosition(); x, y = d.x / 1e6, d.y / 1e6
        out[p.GetNumber()] = (x * math.cos(a) - y * math.sin(a), -(x * math.sin(a) + y * math.cos(a)))
    return out


board = pcbnew.LoadBoard(A.board)
fps = {f.GetReference(): f for f in board.GetFootprints()}
bad = 0
for row in csv.DictReader(open(A.cpl)):
    ref, rot = row["Designator"], float(row["Rotation"])
    fp = fps.get(ref)
    if fp is None:
        print(f"  FAIL        {ref}: in the placement file, not on the board"); bad += 1; continue
    if ref in A.accept:
        print(f"  accepted    {ref}"); continue
    if abs((fp.GetOrientationDegrees() - rot + 180) % 360 - 180) > 0.01:
        print(f"  FAIL        {ref}: placement file says {rot:g}, board says {fp.GetOrientationDegrees():g}: regenerate the bundle"); bad += 1; continue
    pads = local_pads(fp)
    name = str(fp.GetFPID().GetLibItemName())
    imp = imports / f"{name}.tsx"
    smd = [p for p in fp.Pads() if p.GetAttribute() == pcbnew.PAD_ATTRIB_SMD]
    bottom = bool(smd) and all(p.IsOnLayer(pcbnew.B_Cu) and not p.IsOnLayer(pcbnew.F_Cu) for p in smd)
    if (row["Layer"].strip().lower() == "bottom") != bottom:
        print(f"  FAIL        {ref}: placement file says {row['Layer']}, its pads are on the {'bottom' if bottom else 'top'}"); bad += 1; continue
    if bottom and (imp.exists() or len(pads) != 2):
        print(f"  UNVERIFIED  {ref}: bottom side and not a two-pad part (mirrored rotation is not checked here)"); bad += 1; continue
    if imp.exists():
        ref_pads = {n: (float(x), float(y)) for n, x, y in PAD.findall(imp.read_text())}
        common = sorted(set(pads) & set(ref_pads))
        if len(common) < 2:
            print(f"  UNVERIFIED  {ref}: pad names do not match {imp.name}"); bad += 1; continue
        got, want = centred({k: pads[k] for k in common}), centred({k: ref_pads[k] for k in common})
        errs = []
        for k in range(4):     # does the board's part fit the library's after k more quarter turns?
            c, s = round(math.cos(k * math.pi / 2)), round(math.sin(k * math.pi / 2))
            errs.append(max(math.hypot(got[n][0] - (want[n][0] * c - want[n][1] * s), got[n][1] - (want[n][0] * s + want[n][1] * c)) for n in common))
        k = errs.index(min(errs))
        if errs[0] < 0.05:
            print(f"  ok          {ref}: {rot:g} deg, pads on {imp.name} ({len(common)} pads)")
        elif min(errs) < 0.05:
            print(f"  FAIL        {ref}: pads are drawn {k * 90} deg from {imp.name}: the placement file should say {(rot + k * 90) % 360:g}, not {rot:g}"); bad += 1
        else:
            print(f"  UNVERIFIED  {ref}: pads fit {imp.name} at no quarter turn (off by {min(errs):.2f} mm)"); bad += 1
    elif len(pads) == 2:
        (x1, y1), (x2, y2) = pads.values()
        if abs(y1 - y2) < 0.05 and abs(x1 - x2) > 0.1:
            print(f"  ok          {ref}: {rot:g} deg, two pads along X{', bottom' if bottom else ''}")
        else:
            print(f"  FAIL        {ref}: pads are drawn along Y at a reported {rot:g} deg: the placement file should say {(rot + 90) % 180:g}"); bad += 1
    else:
        print(f"  UNVERIFIED  {ref}: {len(pads)} pads, no import to compare with"); bad += 1
print(f"check_cpl: {'OK' if not bad else f'{bad} to fix'}")
sys.exit(1 if bad else 0)
