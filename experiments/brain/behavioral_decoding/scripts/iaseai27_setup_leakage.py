#!/usr/bin/env python3
"""IASEAI'27 decisive check: is the ASZED diagnosis decode reading the recording setup?

Inputs (built by iaseai27_build_features.py and iaseai27_scan_headers.py):
  results/iaseai27/aszed_features.npz   236 epochs x 4 phases x 95 band-power features
  results/iaseai27/aszed_headers.csv    EDF header (device, native rate, recording date)
  data/raw/aszed/ASZED_SpreadSheet.csv  diagnosis, age, sex, language, node

Stages are saved incrementally to results/iaseai27/setup_leakage.json.
Decoders: (ens) the repo's own multibagging ensemble; (lr) an independent
standardised L2 logistic on the 4 concatenated phases, StratifiedGroupKFold by subject.
Uncertainty: subject-level bootstrap (resample subjects, keep their epochs).
"""
import json, sys, time, warnings
from pathlib import Path
import numpy as np, pandas as pd
from scipy import stats
from tqdm import tqdm
warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.model_selection import StratifiedGroupKFold, GroupKFold
from sklearn.metrics import balanced_accuracy_score

OUT = ROOT / "results/iaseai27/setup_leakage.json"
res = json.load(open(OUT)) if OUT.exists() and "--fresh" not in sys.argv else {}
def save():
    json.dump(res, open(OUT, "w"), indent=1, default=float)

# ------------------------------------------------------------------ data
z = np.load(ROOT / "results/iaseai27/aszed_features.npz")
S = z["subject"]; E = z["epoch"]; Y = z["y"].astype(int)
X4 = [z[f"X{i}"] for i in range(1, 5)]
Xcat = np.hstack(X4)
h = pd.read_csv(ROOT / "results/iaseai27/aszed_headers.csv")
sp = pd.read_csv(ROOT / "data/raw/aszed/ASZED_SpreadSheet.csv")
subs = sorted(set(S))
h1 = h[(h.phase == "Phase 1") & h.subject.isin(subs)].drop_duplicates("subject")
sub = h1.merge(sp, left_on="subject", right_on="sn")
sub["date"] = pd.to_datetime(sub.startdate, format="%d.%m.%y")
sub["days"] = (sub.date - sub.date.min()).dt.days
sub["y"] = (sub.category == "Patient").astype(int)
sub["n_epochs"] = sub.subject.map(pd.Series(S).value_counts())
WIN = (pd.Timestamp("2023-01-11"), pd.Timestamp("2023-02-23"))   # period containing both groups
sub["in_window"] = ((sub.date >= WIN[0]) & (sub.date <= WIN[1])).astype(int)
sub = sub.set_index("subject")
assert (sub.loc[S, "y"].values == Y).all()   # labels in npz == spreadsheet

# ------------------------------------------------------------------ (a) contingency
def fisher(tab):
    tab = np.asarray(tab)
    if tab.shape != (2, 2) or (tab.sum(0) == 0).any() or (tab.sum(1) == 0).any():
        return None
    o, p = stats.fisher_exact(tab)
    return {"odds_ratio": o, "fisher_p": p}
def ct(col, df=sub):
    t = pd.crosstab(df[col], df.category)
    return t
A = {}
for col in ["device", "sfreq_native", "node", "subset", "session", "in_window", "gender", "language"]:
    t = ct(col)
    entry = {"counts_subjects": t.to_dict(), "fisher": fisher(t.values) if t.shape == (2, 2) else None}
    if t.shape[0] > 2 or t.shape[1] > 2 or entry["fisher"] is None:
        if t.shape[0] >= 2 and t.shape[1] == 2:
            c2, p, *_ = stats.chi2_contingency(t.values); entry["chi2"] = {"stat": c2, "p": p}
    A[col] = entry
# epoch-level counts
for col in ["device", "in_window"]:
    t = pd.crosstab(sub.loc[S, col].values, Y); A[col]["counts_epochs_by_group(0=ctrl,1=pat)"] = {str(k): v for k, v in t.to_dict().items()}
A["month"] = pd.crosstab(sub.date.dt.strftime("%Y-%m"), sub.category).to_dict()
for col in ["age", "n_epochs", "days"]:
    a = sub[sub.y == 1][col]; b = sub[sub.y == 0][col]
    u = stats.mannwhitneyu(a, b)
    A[col] = {"patient_median": a.median(), "control_median": b.median(), "mannwhitney_p": u.pvalue,
              "auc_patient_gt_control": u.statistic / (len(a) * len(b))}
A["distinct_recording_dates"] = {"patients": int(sub[sub.y == 1].date.nunique()), "controls": int(sub[sub.y == 0].date.nunique())}
A["n_subjects"] = {"patients": int((sub.y == 1).sum()), "controls": int((sub.y == 0).sum())}
A["n_epochs_total"] = {"patients": int((Y == 1).sum()), "controls": int((Y == 0).sum())}
res["a_contingency"] = A; save()
print(json.dumps({k: A[k] for k in ["device", "in_window"]}, indent=1, default=float)[:1500])

# ------------------------------------------------------------------ decoders
def lr_oof(Xm, ym, gm, seed, task="clf"):
    """subject-grouped CV OOF predictions (probabilities for clf, values for reg)."""
    oof = np.zeros(len(ym))
    if task == "clf":
        cv = StratifiedGroupKFold(5, shuffle=True, random_state=seed)
        # stratify at subject level through epoch labels (constant within subject)
        for tr, te in cv.split(Xm, ym, gm):
            m = make_pipeline(StandardScaler(), LogisticRegression(C=0.05, class_weight="balanced", max_iter=2000))
            m.fit(Xm[tr], ym[tr]); oof[te] = m.predict_proba(Xm[te])[:, 1]
    else:
        cv = GroupKFold(5)
        rng = np.random.default_rng(seed); u = np.unique(gm); perm = dict(zip(u, rng.permutation(len(u))))
        gg = np.array([perm[g] for g in gm])
        for tr, te in cv.split(Xm, ym, gg):
            m = make_pipeline(StandardScaler(), Ridge(alpha=3000.0))
            m.fit(Xm[tr], ym[tr]); oof[te] = m.predict(Xm[te])
    return oof

def boot(ym, pm, gm, n=2000, seed=0, thr=0.5):
    """subject-level bootstrap CI of epoch-level balanced accuracy."""
    rng = np.random.default_rng(seed); u = np.unique(gm)
    idx = {g: np.flatnonzero(gm == g) for g in u}
    pred = (pm >= thr).astype(int); vals = []
    for _ in range(n):
        gs = rng.choice(u, len(u))
        rows = np.concatenate([idx[g] for g in gs])
        if len(np.unique(ym[rows])) < 2: continue
        vals.append(balanced_accuracy_score(ym[rows], pred[rows]))
    return float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))

def subj_level(ym, pm, gm):
    d = pd.DataFrame({"g": gm, "y": ym, "p": pm}).groupby("g").agg(y=("y", "first"), p=("p", "mean"))
    return balanced_accuracy_score(d.y, (d.p >= 0.5).astype(int))

def run_lr(mask, labels, name, seeds=5, n_perm=0, task="clf"):
    Xm, ym, gm = Xcat[mask], labels[mask], S[mask]
    oofs = [lr_oof(Xm, ym, gm, s, task) for s in range(seeds)]
    if task == "reg":
        o = np.mean(oofs, 0); r = stats.spearmanr(o, ym)
        return {"name": name, "n_subjects": int(len(np.unique(gm))), "spearman": r.correlation, "p": r.pvalue}
    accs = [balanced_accuracy_score(ym, (o >= 0.5).astype(int)) for o in oofs]
    om = np.mean(oofs, 0)
    lo, hi = boot(ym, om, gm)
    out = {"name": name, "decoder": "lr", "n_subjects": int(len(np.unique(gm))), "n_epochs": int(mask.sum()),
           "n_pos_subjects": int(len(np.unique(gm[ym == 1]))), "n_neg_subjects": int(len(np.unique(gm[ym == 0]))),
           "bal_acc_mean_over_seeds": float(np.mean(accs)), "bal_acc_seed_sd": float(np.std(accs)),
           "bal_acc_seedavg_pred": float(balanced_accuracy_score(ym, (om >= 0.5).astype(int))),
           "ci95_subject_bootstrap": [lo, hi], "subject_level_bal_acc": float(subj_level(ym, om, gm))}
    if n_perm:
        # subject-level label permutation ACROSS people, full refit each time
        us = np.unique(gm); ys = np.array([ym[gm == g][0] for g in us]); rng = np.random.default_rng(123)
        null = []
        for _ in tqdm(range(n_perm), desc=f"perm {name}", leave=False):
            yp = dict(zip(us, rng.permutation(ys))); yy = np.array([yp[g] for g in gm])
            o = lr_oof(Xm, yy, gm, 0)
            null.append(balanced_accuracy_score(yy, (o >= 0.5).astype(int)))
        null = np.array(null)
        out["perm_across_people"] = {"n_perm": n_perm, "null_mean": float(null.mean()), "null_sd": float(null.std()),
                                     "p": float((np.sum(null >= out["bal_acc_seedavg_pred"]) + 1) / (n_perm + 1))}
    return out

def run_ens(mask, labels, name, seed=0):
    from behavioral_decoding.config import ExperimentConfig
    from behavioral_decoding.features.align import build_dataset
    from behavioral_decoding.io.base import ModalityBlock
    from behavioral_decoding.evaluation.neuroforecast import cross_validate_ensemble
    ids = S[mask]; st = np.array([f"ep{e}" for e in E[mask]])
    blocks = {f"phase{i+1}": ModalityBlock(name=f"phase{i+1}", X=X4[i][mask], subject_ids=ids, stimulus_ids=st) for i in range(4)}
    yind = {(a, b): float(v) for a, b, v in zip(ids, st, labels[mask])}
    ds = build_dataset(blocks, y_individual=yind)
    cfg = ExperimentConfig(name="x"); cfg.data.modalities = list(blocks)
    for m in blocks: cfg.model.base_learner[m] = "elasticnet"; cfg.model.n_bags[m] = 25
    cfg.seed = seed
    r = cross_validate_ensemble(ds, reconciliation=cfg.model.reconciliation, n_splits_outer=5, n_splits_inner=4,
                                seed=seed, modality_specs=cfg.modality_specs())
    y = np.asarray(ds.y_individual).astype(int); p = np.asarray(r["oof_proba"]); g = np.asarray(ds.subject_ids)
    lo, hi = boot(y, p, g)
    return {"name": name, "decoder": "ens(repo)", "n_subjects": int(len(np.unique(g))), "n_epochs": int(len(y)),
            "n_pos_subjects": int(len(np.unique(g[y == 1]))), "n_neg_subjects": int(len(np.unique(g[y == 0]))),
            "bal_acc": float(balanced_accuracy_score(y, (p >= 0.5).astype(int))),
            "repo_pooled_balanced_accuracy": float(r["pooled_metrics"]["balanced_accuracy"]),
            "ci95_subject_bootstrap": [lo, hi], "subject_level_bal_acc": float(subj_level(y, p, g))}

allm = np.ones(len(S), bool)
first2 = np.zeros(len(S), bool)
for g in subs:
    ix = np.flatnonzero((S == g) & (E < 2)); first2[ix] = True
win = sub.loc[S, "in_window"].values.astype(bool)
tasks = {
    "diag_pooled": allm, "diag_equal_length(first2ep)": first2,
    "diag_shared_window": win, "diag_shared_window_equal_length": win & first2,
}
B = res.get("b_decoding", {})
t0 = time.time()
for nm, mk in tasks.items():
    if nm + "|lr" not in B:
        B[nm + "|lr"] = run_lr(mk, Y, nm, seeds=5, n_perm=300 if nm in ("diag_pooled", "diag_shared_window") else 0)
        res["b_decoding"] = B; save(); print(nm, "lr", B[nm + "|lr"]["bal_acc_mean_over_seeds"], B[nm + "|lr"]["ci95_subject_bootstrap"], f"{time.time()-t0:.0f}s", flush=True)
# setup positive controls: predict RECORDING WINDOW within patients only (diagnosis held fixed), and date
pat = (Y == 1)
win_lab = sub.loc[S, "in_window"].values
B["setup_window_within_patients|lr"] = run_lr(pat, win_lab, "predict in_window within patients only", seeds=5, n_perm=300)
days = sub.loc[S, "days"].values.astype(float)
B["setup_date_within_patients|reg"] = run_lr(pat, days, "predict recording day within patients (ridge)", seeds=5, task="reg")
# negative-direction control: does the 'window' label explain diagnosis? predict diagnosis from window alone
res["b_decoding"] = B; save()
print("setup", B["setup_window_within_patients|lr"], B["setup_date_within_patients|reg"], flush=True)
# metadata-only baseline (no EEG)
subj = sub.reset_index()
M = pd.DataFrame({"age": subj.age, "male": (subj.gender == "M").astype(int), "days": subj.days, "n_ep": subj.n_epochs})
ys = subj.y.values
ba = []
for s in range(20):
    o = np.zeros(len(ys)); cv = StratifiedGroupKFold(5, shuffle=True, random_state=s)
    for tr, te in cv.split(M, ys, np.arange(len(ys))):
        m = make_pipeline(StandardScaler(), LogisticRegression(class_weight="balanced")); m.fit(M.values[tr], ys[tr]); o[te] = m.predict(M.values[te])
    ba.append(balanced_accuracy_score(ys, o))
res["b_metadata_only"] = {"features": list(M.columns), "n_subjects": len(ys), "subject_level_bal_acc_mean": float(np.mean(ba)), "sd": float(np.std(ba))}
for cols in (["age"], ["days"], ["n_ep"]):
    ba = []
    for s in range(20):
        o = np.zeros(len(ys)); cv = StratifiedGroupKFold(5, shuffle=True, random_state=s)
        for tr, te in cv.split(M, ys, np.arange(len(ys))):
            m = make_pipeline(StandardScaler(), LogisticRegression(class_weight="balanced")); m.fit(M[cols].values[tr], ys[tr]); o[te] = m.predict(M[cols].values[te])
        ba.append(balanced_accuracy_score(ys, o))
    res["b_metadata_only"][f"only_{cols[0]}"] = float(np.mean(ba))
save(); print(res["b_metadata_only"], flush=True)

# repo ensemble (what the paper reports), same tasks
for nm, mk in tasks.items():
    if nm + "|ens" not in B:
        t1 = time.time(); B[nm + "|ens"] = run_ens(mk, Y, nm); res["b_decoding"] = B; save()
        print(nm, "ens", B[nm + "|ens"]["bal_acc"], B[nm + "|ens"]["ci95_subject_bootstrap"], f"{time.time()-t1:.0f}s", flush=True)
print("DONE")
