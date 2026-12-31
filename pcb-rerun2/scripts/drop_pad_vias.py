#!/usr/bin/python3
"""After the ground fill: delete a plane-net via that still sits in an SMD pad, if the pad stays connected without it.

  /usr/bin/python3 drop_pad_vias.py board.kicad_pcb [--net GND] [--skip U1.129 ...] [--max-pad 1.4]

KiCad's own connection check decides: the via goes only if the count of unconnected items does not rise after a
refill. Run it after vias_out_of_pads.py and the fill. Rewrites the board in place: work on a copy.
"""
import sys, re, json, subprocess, shutil, tempfile, os, argparse
sys.path.insert(0, "/usr/lib/python3/dist-packages")
import pcbnew
ap = argparse.ArgumentParser(); ap.add_argument("board"); ap.add_argument("--net", default="GND")
ap.add_argument("--skip", nargs="*", default=[]); ap.add_argument("--max-pad", type=float, default=1.4)
A = ap.parse_args(); path = A.board
tmp = tempfile.mkdtemp(prefix="drop_pad_vias-")
def opens():
    out = os.path.join(tmp, "drc.json")
    subprocess.run(["kicad-cli", "pcb", "drc", "--format", "json", "--severity-all", "-o", out, path], capture_output=True)
    return len(json.load(open(out))["unconnected_items"])
b = pcbnew.LoadBoard(path)
todo = []
for f in b.GetFootprints():
    for q in f.Pads():
        ref = f.GetReference()
        if q.GetAttribute() != pcbnew.PAD_ATTRIB_SMD or min(q.GetSize().x, q.GetSize().y) > A.max_pad * 1e6 or ref in A.skip or f"{ref}.{q.GetNumber()}" in A.skip: continue
        for v in b.GetTracks():
            if v.GetClass() == "PCB_VIA" and q.HitTest(v.GetPosition()) and v.GetNetname().split("_source")[0] == A.net:
                todo.append((ref, q.GetNumber(), pcbnew.ToMM(v.GetX()), pcbnew.ToMM(v.GetY())))
del b
base = opens() if todo else 0
bak = os.path.join(tmp, "before.kicad_pcb")
for ref, num, x, y in todo:
    shutil.copy(path, bak)
    s = open(path).read()
    n = 0
    def cut(m):
        global n
        if abs(float(m.group(1)) - x) < 0.002 and abs(float(m.group(2)) - y) < 0.002: n += 1; return ""
        return m.group(0)
    s = re.sub(r'\n\s*\(via\s*\(at ([-\d.]+) ([-\d.]+)\)(?:[^()]|\([^()]*\))*\)', cut, s)
    open(path, "w").write(s)
    bb = pcbnew.LoadBoard(path); pcbnew.ZONE_FILLER(bb).Fill(bb.Zones()); pcbnew.SaveBoard(path, bb); del bb
    if n == 1 and opens() <= base: print(f"drop_pad_vias: removed the {A.net} via in {ref}.{num}; the pad is connected through the fill")
    else: shutil.copy(bak, path); print(f"drop_pad_vias: kept the via in {ref}.{num} ({n} matches)")
shutil.rmtree(tmp, ignore_errors=True)
print(f"drop_pad_vias: {len(todo)} candidate(s)")
