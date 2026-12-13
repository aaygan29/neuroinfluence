#!/usr/bin/env python3
"""Scan EDF headers of every ASZED Phase file; record device string, native sfreq, date.

Header-only reads (first 256 + 256*ns bytes), no signal decoding.
Output: results/iaseai27/aszed_headers.csv
"""
import csv, sys
from pathlib import Path
from tqdm import tqdm
ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/raw/aszed"
# Restrict to the cohort files (first full 4-phase session per subject) if a list is given.
import os
lst = os.environ.get("COHORT_FILES")
files = [DATA / x for x in open(lst).read().split("\0") if x] if lst else sorted(DATA.rglob("Phase *.edf"))
rows = []
for f in tqdm(files, desc="edf headers"):
    with open(f, "rb") as fh:
        h = fh.read(256)
        ns = int(h[252:256])
        sh = fh.read(256 * ns)
    rec = h[88:168].decode("latin1").strip()
    dur = float(h[244:252]); nrec = int(h[236:244])
    # samples per record field: offset after labels(16),transducer(80),phys dim(8),physmin(8),physmax(8),digmin(8),digmax(8),prefilter(80)
    off = ns * (16 + 80 + 8 + 8 + 8 + 8 + 8 + 80)
    spr = [int(sh[off + 8 * i: off + 8 * i + 8]) for i in range(ns)]
    pre = sh[ns*(16+80+8*5): ns*(16+80+8*5)+80].decode("latin1").strip()
    sfreq = max(set(spr), key=spr.count) / dur
    parts = f.resolve().relative_to(DATA.resolve()).parts
    subj = next(p for p in parts if p.startswith("subject_"))
    sess = parts[parts.index(subj) + 1]
    rows.append(dict(subject=subj, session=sess, phase=f.stem, subset=next((p for p in parts if p.startswith("subset_")), ""),
                     recording_field=rec, device=" ".join(rec.split()[-1:]), startdate=h[168:176].decode().strip(),
                     patient_field=h[8:88].decode("latin1").strip(), n_signals=ns, sfreq_native=sfreq, n_records=nrec,
                     duration_s=dur * nrec, prefilter=pre))
out = ROOT / "results/iaseai27/aszed_headers.csv"
with open(out, "w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
print("wrote", out, len(rows))
