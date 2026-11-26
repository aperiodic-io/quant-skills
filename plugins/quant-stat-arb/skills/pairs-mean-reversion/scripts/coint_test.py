#!/usr/bin/env python3
"""Cointegration tests that use the right critical values: Engle-Granger in both directions with
MacKinnon (2010) p-values (statsmodels `coint`), Johansen for baskets, and a screen over many pairs
with the number tested and a Benjamini-Hochberg adjustment.

    python3 coint_test.py --input prices.parquet --a ETH --b BTC
    python3 coint_test.py --input prices.parquet --cols ETH BTC SOL          # basket: Johansen
    python3 coint_test.py --input prices.parquet --screen                    # every pair of columns
    python3 coint_test.py --source aperiodic --sample btc-5m --dataset derivative_price \
        --a last_price --b index_price                                       # positive control

Input: a time column (`time`, or --time-col) and one price column per instrument, aligned on the
same bars. Log prices are used unless --no-log. Pass --formation-end to estimate on the formation
window only. The naive ADF-on-residuals p-value is printed for contrast only: its critical values
are wrong for estimated residuals. Offline except --source aperiodic; never places orders.
"""
from __future__ import annotations

import argparse
import inspect
import itertools
import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.tsa.stattools import adfuller, coint
from statsmodels.tsa.vector_ar.vecm import coint_johansen

sys.path.insert(0, str(Path(__file__).resolve().parent))
import qsio  # noqa: E402

# statsmodels 0.15 announces that adfuller will return a result object; ask for today's tuple
# explicitly where the keyword exists (older statsmodels has no such keyword and returns a tuple).
ADF_KW = {"result_object": False} if "result_object" in inspect.signature(adfuller).parameters else {}
MIN_BARS = 20


def engle_granger(y: np.ndarray, x: np.ndarray, maxlag: int | None = None,
                  autolag: str | None = "aic", trend: str = "c") -> dict:
    """EG test of y on x: residual ADF statistic with MacKinnon p-value (statsmodels coint)."""
    t, p, cv = coint(y, x, trend=trend, maxlag=maxlag, autolag=autolag)
    fit = sm.OLS(y, sm.add_constant(x)).fit()
    return {"t": float(t), "p": float(p), "crit_1_5_10": [float(c) for c in cv],
            "alpha": float(fit.params[0]), "beta": float(fit.params[1])}


def naive_adf_on_residuals(y: np.ndarray, x: np.ndarray, maxlag: int | None = None,
                           autolag: str | None = "AIC") -> dict:
    """The common mistake: OLS residuals into adfuller, read against ADF critical values
    (-2.87 at 5%). Returned only to show how far it is from the EG answer."""
    resid = sm.OLS(y, sm.add_constant(x)).fit().resid
    st, p = adfuller(resid, maxlag=maxlag, autolag=autolag, **ADF_KW)[:2]
    return {"t": float(st), "p_wrong": float(p)}


def johansen(Y: np.ndarray, det_order: int = 0, k_ar_diff: int = 1) -> dict:
    """Johansen trace test; rank = number of hypotheses r <= k rejected in sequence at 5%."""
    with warnings.catch_warnings():   # statsmodels casts eigenvalues with ~0 imaginary parts
        warnings.simplefilter("ignore", np.exceptions.ComplexWarning)
        r = coint_johansen(Y, det_order, k_ar_diff)
    trace, cv95 = r.lr1, r.cvt[:, 1]
    rank = 0
    while rank < len(trace) and trace[rank] > cv95[rank]:
        rank += 1
    vec = r.evec[:, 0] / r.evec[0, 0]
    return {"trace": trace.tolist(), "crit95": cv95.tolist(), "rank": int(rank),
            "first_vector_normalised": vec.tolist()}


def bh_adjust(p: np.ndarray) -> np.ndarray:
    """Benjamini-Hochberg adjusted p-values."""
    p = np.asarray(p, float)
    n = len(p)
    order = np.argsort(p)
    adj = np.empty(n)
    adj[order] = np.minimum.accumulate((p[order] * n / np.arange(1, n + 1))[::-1])[::-1]
    return np.minimum(adj, 1.0)


def pair_report(a: np.ndarray, b: np.ndarray, alpha: float, maxlag, autolag) -> dict:
    ab = engle_granger(a, b, maxlag, autolag)
    ba = engle_granger(b, a, maxlag, autolag)
    naive = naive_adf_on_residuals(a, b, maxlag, "AIC" if autolag else None)
    rej = (ab["p"] < alpha, ba["p"] < alpha)
    verdict = ("cointegrated (both directions reject)" if all(rej) else
               "fragile (only one direction rejects: report both p-values, trust the larger)" if any(rej)
               else "not cointegrated")
    return {"eg_a_on_b": ab, "eg_b_on_a": ba, "naive_adf_on_residuals": naive,
            "verdict": verdict, "corr_of_levels": float(np.corrcoef(a, b)[0, 1])}


def screen(df: pd.DataFrame, cols: list[str], alpha: float, maxlag, autolag) -> pd.DataFrame:
    rows = []
    for a, b in itertools.combinations(cols, 2):
        pa = engle_granger(df[a].values, df[b].values, maxlag, autolag)["p"]
        pb = engle_granger(df[b].values, df[a].values, maxlag, autolag)["p"]
        rows.append({"a": a, "b": b, "p_a_on_b": pa, "p_b_on_a": pb, "p_pair": max(pa, pb)})
    out = pd.DataFrame(rows)
    out["p_bh"] = bh_adjust(out["p_pair"].values)
    return out.sort_values("p_pair").reset_index(drop=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    qsio.add_source_args(ap)
    ap.add_argument("--a", help="first price column (the dependent leg in the first EG direction)")
    ap.add_argument("--b", help="second price column")
    ap.add_argument("--cols", nargs="+", help="three or more columns: Johansen basket test")
    ap.add_argument("--screen", action="store_true",
                    help="test every pair of --cols (or of all numeric columns) with BH adjustment")
    ap.add_argument("--no-log", action="store_true", help="test price levels instead of log prices")
    ap.add_argument("--formation-end", default=None, help="use only bars before this time (UTC)")
    ap.add_argument("--alpha", type=float, default=0.05)
    ap.add_argument("--n-tested", type=int, default=1,
                    help="pairs screened to find this one (also those tried elsewhere): Bonferroni")
    ap.add_argument("--maxlag", type=int, default=None, help="ADF lags in the EG test (default: AIC)")
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)

    df, prov = qsio.load_from_args(args)
    tc = args.time_col
    if args.formation_end:
        if tc not in df.columns:
            raise SystemExit(f"--formation-end needs the time column '{tc}'")
        df = df[df[tc] < pd.Timestamp(args.formation_end, tz="UTC")]
    if bool(args.a) != bool(args.b):
        raise SystemExit("pass both --a and --b (a pair), --cols A B C (a basket), or --screen")
    cols = args.cols or ([args.a, args.b] if args.a and args.b else
                         [c for c in df.columns if c != tc and pd.api.types.is_numeric_dtype(df[c])])
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise SystemExit(f"columns {missing} not found; columns are {list(df.columns)}")
    if len(cols) < 2:
        raise SystemExit(f"need at least two price columns, got {cols}: pass --a and --b, or --cols")
    if len(cols) > 12 and not args.screen:
        raise SystemExit(f"{len(cols)} columns: Johansen critical values exist for up to 12 series; "
                         "pass --cols with fewer, or --screen to test every pair")
    px = df[cols].astype(float)
    if len(px) < MIN_BARS:
        raise SystemExit(f"{len(px)} bars (after --formation-end): a cointegration test needs at least "
                         f"{MIN_BARS}, and hundreds to have any power; add history")
    flat = [c for c in cols if px[c].nunique() < 2]
    if flat:
        raise SystemExit(f"constant price column(s) {flat}: nothing to test; check the data")
    if px.isna().any().any():
        raise SystemExit(f"{int(px.isna().any(axis=1).sum())} rows have a missing price: align the "
                         "series on common bars first (inner join on time), do not forward-fill gaps")
    if not args.no_log:
        if (px <= 0).any().any():
            raise SystemExit("non-positive prices: cannot take logs (use --no-log for spreads/rates)")
        px = np.log(px)
    autolag = None if args.maxlag is not None else "aic"
    lvl = "levels" if args.no_log else "log prices"
    print(f"## Cointegration ({lvl}, {len(px)} bars)\n\n- Data: {prov}.")
    out: dict = {"provenance": prov, "n": int(len(px)), "log": not args.no_log}

    if args.screen:
        tab = screen(px, cols, args.alpha, args.maxlag, autolag)
        n = len(tab)
        raw = int((tab["p_pair"] < args.alpha).sum())
        bh = int((tab["p_bh"] < args.alpha).sum())
        print(f"- Pairs tested: {n}. p_pair = the larger EG p-value of the two directions.")
        print(f"- Raw p_pair < {args.alpha}: {raw} of {n} pairs. After Benjamini-Hochberg: {bh}. "
              "A raw hit among this many tests is not evidence on its own.\n")
        print("| a | b | p a~b | p b~a | p_pair | p_BH |\n|---|---|---|---|---|---|")
        for r in tab.head(10).itertuples():
            print(f"| {r.a} | {r.b} | {r.p_a_on_b:.4f} | {r.p_b_on_a:.4f} | {r.p_pair:.4f} | {r.p_bh:.4f} |")
        print("\nReport N with any pair you keep, and hand the selection to overfitting-control.")
        out["screen"] = tab.to_dict("records")
        out.update(pairs_tested=n, raw_rejections=raw, bh_rejections=bh)
    elif len(cols) == 2:
        r = pair_report(px[cols[0]].values, px[cols[1]].values, args.alpha, args.maxlag, autolag)
        a, b = cols
        ab, ba, nv = r["eg_a_on_b"], r["eg_b_on_a"], r["naive_adf_on_residuals"]
        print(f"- Engle-Granger {a} on {b}: t = {ab['t']:.2f}, MacKinnon p = {ab['p']:.4f} "
              f"(5% critical value {ab['crit_1_5_10'][1]:.2f}); hedge ratio {ab['beta']:.4f}.")
        print(f"- Engle-Granger {b} on {a}: t = {ba['t']:.2f}, MacKinnon p = {ba['p']:.4f}.")
        if args.n_tested > 1:
            pb = min(1.0, max(ab["p"], ba["p"]) * args.n_tested)
            print(f"- Bonferroni over {args.n_tested} pairs tested: p = {pb:.4f}.")
            r["p_bonferroni"] = pb
        print(f"- **Verdict at {args.alpha:.0%}: {r['verdict']}.**")
        print(f"- Do not use: ADF on the OLS residuals reads p = {nv['p_wrong']:.4f} (t = {nv['t']:.2f}) "
              "against ADF critical values (-2.87 at 5%), which ignore that the hedge ratio was "
              "estimated.")
        print(f"- Correlation of the {lvl}: {r['corr_of_levels']:.3f} (not evidence of cointegration).")
        print(f"- Hedge ratio above is full-sample: descriptive only. Trade with a trailing estimate "
              f"(spread_backtest.py).")
        out.update(r)
    else:
        j = johansen(px.values)
        print(f"- Johansen trace test, {len(cols)} series (constant, 1 lagged difference):")
        print("\n| H0 | trace | 5% critical |\n|---|---|---|")
        for k, (t, c) in enumerate(zip(j["trace"], j["crit95"])):
            print(f"| rank <= {k} | {t:.2f} | {c:.2f} |")
        print(f"\n- **Cointegration rank at 5%: {j['rank']}.** First vector (normalised on {cols[0]}): "
              + ", ".join(f"{c} {v:.4f}" for c, v in zip(cols, j["first_vector_normalised"])) + ".")
        print("- The trace test over-rejects in samples of a few hundred bars (about 1 in 10 "
              "independent random-walk pairs at n = 500): confirm a basket out of sample.")
        out["johansen"] = j
    if args.json:
        Path(args.json).write_text(json.dumps(out, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
