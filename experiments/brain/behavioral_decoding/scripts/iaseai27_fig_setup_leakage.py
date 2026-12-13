#!/usr/bin/env python3
"""Figure: diagnosis decode (pooled vs date-matched window) next to setup-prediction controls."""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.metrics import balanced_accuracy_score
ROOT = Path(__file__).resolve().parents[1]
R = json.load(open(ROOT / "results/iaseai27/setup_leakage.json")); B = R["b_decoding"]
# metadata-only (no EEG at all) with subject-level bootstrap CI; features = recording day only, and age+sex+day+n_epochs
z = np.load(ROOT / "results/iaseai27/aszed_features.npz")
h = pd.read_csv(ROOT / "results/iaseai27/aszed_headers.csv"); sp = pd.read_csv(ROOT / "data/raw/aszed/ASZED_SpreadSheet.csv")
subs = sorted(set(z["subject"]))
d = h[(h.phase == "Phase 1") & h.subject.isin(subs)].drop_duplicates("subject").merge(sp, left_on="subject", right_on="sn")
d["days"] = (pd.to_datetime(d.startdate, format="%d.%m.%y") - pd.to_datetime(d.startdate, format="%d.%m.%y").min()).dt.days
d["y"] = (d.category == "Patient").astype(int); d["male"] = (d.gender == "M").astype(int)
d["n_ep"] = d.subject.map(pd.Series(z["subject"]).value_counts())
def meta(cols):
    y = d.y.values; P = np.zeros(len(y))
    for s in range(20):
        cv = StratifiedGroupKFold(5, shuffle=True, random_state=s)
        for tr, te in cv.split(d, y, np.arange(len(y))):
            m = make_pipeline(StandardScaler(), LogisticRegression(class_weight="balanced")).fit(d[cols].values[tr], y[tr]); P[te] += m.predict_proba(d[cols].values[te])[:, 1] / 20
    pred = (P >= .5).astype(int); rng = np.random.default_rng(0); v = []
    for _ in range(2000):
        i = rng.integers(0, len(y), len(y))
        if len(set(y[i])) > 1: v.append(balanced_accuracy_score(y[i], pred[i]))
    return balanced_accuracy_score(y, pred), np.percentile(v, 2.5), np.percentile(v, 97.5)
mday = meta(["days"]); mall = meta(["age", "male", "days", "n_ep"])
R["b_metadata_only_ci"] = {"day_only": mday, "age_sex_day_nepochs": mall}
json.dump(R, open(ROOT / "results/iaseai27/setup_leakage.json", "w"), indent=1, default=float)

def g(k, f="bal_acc_seedavg_pred"):
    r = B[k]; v = r.get(f, r.get("bal_acc")); return v, r["ci95_subject_bootstrap"]
bars = [
    ("Diagnosis, pooled\n(76 subj, repo ens.)", *g("diag_pooled|ens"), "#c0392b"),
    ("Diagnosis, pooled\n(logistic control)", *g("diag_pooled|lr"), "#c0392b"),
    ("Diagnosis, date-matched\nwindow (42 subj, ens.)", *g("diag_shared_window|ens"), "#2c7fb8"),
    ("Diagnosis, date-matched\nwindow (logistic)", *g("diag_shared_window|lr"), "#2c7fb8"),
    ("Diagnosis from recording\nday ONLY (no EEG)", mday[0], (mday[1], mday[2]), "#7f7f7f"),
    ("Recording window from EEG,\npatients only (+control)", *g("setup_window_within_patients|lr"), "#e08e0b"),
]
fig, ax = plt.subplots(figsize=(9.2, 4.6))
for i, (lab, v, ci, c) in enumerate(bars):
    ax.bar(i, v, color=c, width=.65, yerr=[[v - ci[0]], [ci[1] - v]], capsize=4, ecolor="k")
    ax.text(i, ci[1] + .015, f"{v:.2f}", ha="center", fontsize=9)
ax.axhline(.5, color="k", ls="--", lw=1); ax.text(len(bars) - .45, .505, "chance", fontsize=8, ha="right", va="bottom")
ax.set_xticks(range(len(bars))); ax.set_xticklabels([b[0] for b in bars], fontsize=7.5)
ax.set_ylim(.3, 1.0); ax.set_ylabel("balanced accuracy (95% subject-bootstrap CI)")
ax.set_title("ASZED: diagnosis decode vs recording-setup controls\nDevice prediction not testable: all 76 cohort subjects share one amplifier (Contec KT-88)", fontsize=9.5)
plt.tight_layout(); out = ROOT / "figures/iaseai27_setup_leakage.pdf"; plt.savefig(out); print("saved", out)
