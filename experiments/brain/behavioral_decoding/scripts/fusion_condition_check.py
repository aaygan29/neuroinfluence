#!/usr/bin/env python3
"""When does fusing classifiers beat the best single one? (MakingSense @ AAAI-27 review fix)

Reviewer b9h5 noted that the submitted lemma ("a majority or soft vote over conditionally
independent, better-than-chance classifiers strictly reduces error below the best single
family") is false as written. This script records the correction with exact numbers.

1. Counterexample (exact): three conditionally independent classifiers with accuracies
   0.95, 0.55, 0.55. Unweighted majority is correct with probability 0.7727, well below 0.95.
2. Correct statement (Nitzan & Paroush 1982, Int. Econ. Rev. 23:289): under conditional
   independence with KNOWN accuracies p_i, the weighted majority with weights
   w_i = log(p_i / (1 - p_i)) is the Bayes-optimal decision rule for a symmetric binary
   label with equal priors, so it is never worse than the best single classifier (dictatorship is one
   of the rules it optimises over). Unweighted majority beats the best single member only
   under an explicit condition, computed exactly below for three members.
3. What breaks it in practice: weights estimated from finite data, and correlated errors.
   A small simulation shows the fused gain shrinking toward zero as error correlation rises.
4. Real data (DEAP, aggregate liking over 40 videos, results/deap_liking/run_record.json):
   EEG alone r = 0.704; all modalities r = 0.710; peripheral alone r = -0.53. Fusion does
   NOT materially beat the best single family on real data here.

Output: results/fusion_condition.json
"""
import itertools, json
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def p_majority(ps):
    """Exact P(unweighted majority correct) for independent binary voters (odd count)."""
    n = len(ps); tot = 0.0
    for votes in itertools.product([0, 1], repeat=n):
        if sum(votes) > n / 2:
            pr = 1.0
            for v, p in zip(votes, ps):
                pr *= p if v else (1 - p)
            tot += pr
    return tot


def p_weighted(ps):
    """Exact P(log-odds weighted majority correct), ties broken toward the most accurate voter."""
    w = np.log(np.array(ps) / (1 - np.array(ps))); n = len(ps); tot = 0.0
    best = int(np.argmax(ps))
    for votes in itertools.product([0, 1], repeat=n):
        s = sum(wi if v else -wi for wi, v in zip(w, votes))
        correct = s > 0 or (abs(s) < 1e-12 and votes[best] == 1)
        if correct:
            pr = 1.0
            for v, p in zip(votes, ps):
                pr *= p if v else (1 - p)
            tot += pr
    return tot


cases = {
    "counterexample_dominant_member": [0.95, 0.55, 0.55],
    "equal_members": [0.65, 0.65, 0.65],
    "submitted_paper_like": [0.58, 0.56, 0.55],
}
exact = {}
for k, ps in cases.items():
    exact[k] = {"accuracies": ps, "best_single": max(ps),
                "unweighted_majority": round(p_majority(ps), 4),
                "logodds_weighted_majority": round(p_weighted(ps), 4)}
    assert exact[k]["logodds_weighted_majority"] >= max(ps) - 1e-9  # Nitzan-Paroush

# exact condition for 3 members (p1 >= p2 >= p3): majority > p1  <=>  p2*p3 + p1*(p2 + p3 - 1 - 2*p2*p3) > 0
cond = "p2*p3 + p1*(p2 + p3 - 1 - 2*p2*p3) > 0"
for k, v in exact.items():
    p1, p2, p3 = sorted(v["accuracies"], reverse=True)
    v["condition_value"] = round(p2 * p3 + p1 * (p2 + p3 - 1 - 2 * p2 * p3), 5)
    v["condition_predicts_gain"] = v["condition_value"] > 0
    v["gain_observed"] = v["unweighted_majority"] > v["best_single"]
    assert v["condition_predicts_gain"] == v["gain_observed"]

# correlated errors: three p=0.65 members whose errors share a latent factor
rng = np.random.default_rng(0); N = 200_000; sim = []
from scipy.stats import norm
thr = norm.ppf(0.65)
for rho in [0.0, 0.2, 0.4, 0.6, 0.8, 1.0]:
    shared = rng.standard_normal(N)
    correct = np.stack([(np.sqrt(rho) * shared + np.sqrt(1 - rho) * rng.standard_normal(N)) < thr for _ in range(3)])
    sim.append({"error_correlation_latent_rho": rho, "single_acc": round(float(correct[0].mean()), 4),
                "majority_acc": round(float((correct.sum(0) >= 2).mean()), 4)})

deap = json.load(open(ROOT / "results/deap_liking/run_record.json"))["aggregate"]
real = {k: {"pearson_r": round(v["pearson_r"], 3), "r2_oos": round(v["r2_out_of_sample"], 3)} for k, v in deap.items()}

res = {"exact_three_voter": exact, "three_voter_gain_condition": cond,
       "correct_theorem": "Nitzan & Paroush (1982): log-odds weighted majority is optimal under conditional independence with known accuracies, hence >= best single member. Unweighted majority has no such guarantee.",
       "correlated_errors_sim": sim, "real_deap_aggregate_liking": real,
       "real_data_answer": "On DEAP, EEG alone (r=0.704) ~ all modalities (r=0.710); fusion gives no material gain over the best single family."}
json.dump(res, open(ROOT / "results/fusion_condition.json", "w"), indent=1)
print(json.dumps(res, indent=1))
