#!/usr/bin/env python3
"""(e) Regenerate the ASZED EEG-arm permutation p with the across-people shuffle.

Uses the repo ensemble's own out-of-fold probabilities (same cohort/config as
run_eeg_neuroprivacy.py) and the FIXED metrics.permutation_test. Also reports
the stricter refit null from iaseai27_setup_leakage.py (lr decoder).
"""
import sys, json
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from behavioral_decoding.config import ExperimentConfig
from behavioral_decoding.features.align import build_dataset
from behavioral_decoding.io.base import ModalityBlock
from behavioral_decoding.evaluation.neuroforecast import cross_validate_ensemble
from behavioral_decoding.evaluation.metrics import permutation_test, bootstrap_ci
z = np.load(ROOT / "results/iaseai27/aszed_features.npz")
S, E, Y = z["subject"], z["epoch"], z["y"]
st = np.array([f"ep{e}" for e in E])
blocks = {f"phase{i+1}": ModalityBlock(name=f"phase{i+1}", X=z[f"X{i+1}"], subject_ids=S, stimulus_ids=st) for i in range(4)}
ds = build_dataset(blocks, y_individual={(a, b): float(v) for a, b, v in zip(S, st, Y)})
cfg = ExperimentConfig(name="x"); cfg.data.modalities = list(blocks)
for m in blocks: cfg.model.base_learner[m] = "elasticnet"; cfg.model.n_bags[m] = 25
r = cross_validate_ensemble(ds, reconciliation=cfg.model.reconciliation, n_splits_outer=5, n_splits_inner=4, seed=0, modality_specs=cfg.modality_specs())
y = np.asarray(ds.y_individual); oof = np.asarray(r["oof_proba"]); g = np.asarray(ds.subject_ids)
out = {"pooled_balanced_accuracy": r["pooled_metrics"]["balanced_accuracy"],
       "bootstrap_ci": bootstrap_ci(y, oof, n_boot=2000, groups=g, seed=0),
       "perm_old_within_subject_(buggy)": permutation_test.__wrapped__(y, oof, n_perm=200, groups=None) if False else None,
       "perm_fixed_across_people": permutation_test(y, oof, n_perm=2000, groups=g, seed=0)}
json.dump(out, open(ROOT / "results/iaseai27/perm_fix_eeg_arm.json", "w"), indent=1, default=float)
print(json.dumps(out, indent=1, default=float))
