#!/usr/bin/env python3
"""Rebuild exactly the cohort + features of run_eeg_neuroprivacy.py and cache them.

Uses that script's own build_blocks() (same subject selection, first full session,
200 Hz resample, 2 s epochs) and EEGLoader band power (95 features/phase).
Output: results/iaseai27/aszed_features.npz (X per phase, subject, epoch idx, label)
"""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "scripts"))
import numpy as np
import run_eeg_neuroprivacy as m
from behavioral_decoding.io.eeg import EEGLoader

phase_epochs, phase_meta, labels, n_used = m.build_blocks(None)
print("subjects", n_used, flush=True)
loader = EEGLoader(include_erp=False)
out = {}
subs = sorted(phase_epochs[0].keys())
S, E, Y = [], [], []
for sn in subs:
    for e in range(phase_epochs[0][sn].shape[0]):
        S.append(sn); E.append(e); Y.append(labels[sn])
for p in range(m.N_PHASES):
    sfreq, times = phase_meta[p]
    arr = np.concatenate([phase_epochs[p][sn] for sn in subs], axis=0)
    ids = [s for s in S]
    blk = loader.from_arrays(arr, sfreq, times, ids, [f"ep{e}" for e in E], source=f"p{p}")
    out[f"X{p+1}"] = np.asarray(blk.features if hasattr(blk, "features") else blk.X)
    print("phase", p + 1, out[f"X{p+1}"].shape, flush=True)
np.savez(ROOT / "results/iaseai27/aszed_features.npz", subject=np.array(S), epoch=np.array(E), y=np.array(Y), **out)
print("saved", len(S), "epochs")
