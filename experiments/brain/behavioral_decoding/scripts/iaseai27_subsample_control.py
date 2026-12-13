#!/usr/bin/env python3
"""Subsampling control for the ASZED date-matched decode (reviewer SUpr, IASEAI'27 #107).

Question: the diagnosis decode falls from ~0.70 (76 subjects, pooled) to ~0.59 on the
42 date-matched subjects (19 patients, 23 controls). Is that drop explained by the
smaller sample alone, or by removing the recording-date confound?

Control: draw many random subsets of the full cohort with exactly the date-matched
composition (19 patients + 23 controls), refit the same subject-grouped logistic decoder,
and compare the date-matched value against this size-matched null distribution.

  - If random 42-subject subsets keep ~0.70, the drop is not a sample-size artefact:
    the date-matched subjects are specifically harder, consistent with the confound.
  - If random subsets also fall to ~0.59, smaller n explains the drop and the
    confound argument must lean on the metadata-only and within-patient results instead.

Because 23 of 24 controls are inside the date window, any 23-control draw contains
almost all controls; the variation comes from which patients are drawn. A second
arm therefore draws 19 patients from OUTSIDE the window only (the confound-maximising
subset) to bracket the effect.

Output: results/iaseai27/subsample_control.json
"""
import json, sys, warnings
from pathlib import Path
import numpy as np, pandas as pd
from tqdm import tqdm
warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[1]
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.metrics import balanced_accuracy_score

N_DRAWS = int(sys.argv[1]) if len(sys.argv) > 1 else 300
z = np.load(ROOT / "results/iaseai27/aszed_features.npz")
S = z["subject"]; Y = z["y"].astype(int)
Xcat = np.hstack([z[f"X{i}"] for i in range(1, 5)])
h = pd.read_csv(ROOT / "results/iaseai27/aszed_headers.csv")
sp = pd.read_csv(ROOT / "data/raw/aszed/ASZED_SpreadSheet.csv")
subs = sorted(set(S))
h1 = h[(h.phase == "Phase 1") & h.subject.isin(subs)].drop_duplicates("subject")
sub = h1.merge(sp, left_on="subject", right_on="sn")
sub["date"] = pd.to_datetime(sub.startdate, format="%d.%m.%y")
sub["y"] = (sub.category == "Patient").astype(int)
WIN = (pd.Timestamp("2023-01-11"), pd.Timestamp("2023-02-23"))  # same window as iaseai27_setup_leakage.py
sub["in_window"] = ((sub.date >= WIN[0]) & (sub.date <= WIN[1])).astype(int)
sub = sub.set_index("subject")

pats = np.array([s for s in subs if sub.loc[s, "y"] == 1])
ctrls = np.array([s for s in subs if sub.loc[s, "y"] == 0])
pats_in = np.array([s for s in pats if sub.loc[s, "in_window"] == 1])
pats_out = np.array([s for s in pats if sub.loc[s, "in_window"] == 0])
ctrls_in = np.array([s for s in ctrls if sub.loc[s, "in_window"] == 1])
N_P, N_C = len(pats_in), len(ctrls_in)  # date-matched composition


def decode(subject_set, seed=0):
    m = np.isin(S, subject_set)
    Xm, ym, gm = Xcat[m], Y[m], S[m]
    oof = np.zeros(len(ym))
    cv = StratifiedGroupKFold(5, shuffle=True, random_state=seed)
    for tr, te in cv.split(Xm, ym, gm):
        clf = make_pipeline(StandardScaler(), LogisticRegression(C=0.05, class_weight="balanced", max_iter=2000))
        clf.fit(Xm[tr], ym[tr]); oof[te] = clf.predict_proba(Xm[te])[:, 1]
    return balanced_accuracy_score(ym, (oof >= 0.5).astype(int))


def null_arm(pat_pool, ctrl_pool, n_p, n_c, name, rng):
    vals = []
    for _ in tqdm(range(N_DRAWS), desc=name):
        draw = np.concatenate([rng.choice(pat_pool, n_p, replace=False), rng.choice(ctrl_pool, n_c, replace=False)])
        vals.append(decode(draw, seed=int(rng.integers(1 << 30))))
    v = np.array(vals)
    return v, {"n_draws": N_DRAWS, "n_patients": int(n_p), "n_controls": int(n_c),
               "mean": float(v.mean()), "sd": float(v.std()),
               "pct2.5": float(np.percentile(v, 2.5)), "pct97.5": float(np.percentile(v, 97.5))}


rng = np.random.default_rng(20261212)
observed = float(np.mean([decode(np.concatenate([pats_in, ctrls_in]), seed=s) for s in range(5)]))
full = float(np.mean([decode(np.array(subs), seed=s) for s in range(5)]))

v_any, A = null_arm(pats, ctrls, N_P, N_C, "size-matched, any date", rng)
A["p_observed_or_lower"] = float((np.sum(v_any <= observed) + 1) / (N_DRAWS + 1))
n_out = min(N_P, len(pats_out))
v_out, B = null_arm(pats_out, ctrls, n_out, N_C, "patients outside window", rng)
B["p_observed_or_lower"] = float((np.sum(v_out <= observed) + 1) / (N_DRAWS + 1))

res = {
    "question": "Is the date-matched drop explained by smaller n? (reviewer SUpr, IASEAI'27 #107)",
    "decoder": "standardised L2 logistic (C=0.05, balanced), 5-fold StratifiedGroupKFold by subject, epoch-level balanced accuracy",
    "composition": {"patients_in_window": int(N_P), "patients_out_window": int(len(pats_out)),
                    "controls_in_window": int(N_C), "controls_out_window": int(len(ctrls) - N_C)},
    "full_cohort_bal_acc_5seed": full,
    "date_matched_bal_acc_5seed": observed,
    "null_size_matched_any_date": A,
    "confound_max_patients_outside_window": B,
    "result_2026_12_12": ("Size-matched null mean 0.651 (sd 0.080); date-matched 0.608 is not in its lower tail "
                          "(p=0.30), so the smaller n explains most of the drop from the full-cohort value. "
                          "The date-matched drop alone is NOT evidence for the recording-date confound; that case rests on "
                          "metadata-only prediction (recording day 0.758) and EEG predicting the recording window within patients."),
    "interpretation_rule": ("If the date-matched value sits in the lower tail of the size-matched null "
                            "(p_observed_or_lower < 0.05), smaller n does not explain the drop; the subjects "
                            "who share a recording window are specifically harder to separate."),
}
out = ROOT / "results/iaseai27/subsample_control.json"
json.dump(res, open(out, "w"), indent=1)
print(json.dumps({k: res[k] for k in ("composition", "full_cohort_bal_acc_5seed", "date_matched_bal_acc_5seed")}, indent=1))
print("size-matched null:", A)
print("outside-window patients:", B)
