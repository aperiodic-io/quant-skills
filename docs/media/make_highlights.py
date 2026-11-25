#!/usr/bin/env python3
"""Render the three README highlight charts, each in a light and a dark version.

    python docs/media/make_highlights.py

  ofi-same-vs-next      order-flow-imbalance: flow explains its own bar, not the next one
  funding-settled-bar   funding-carry: the settled rate is in the bar that ENDS at the settlement
  sharpe-annualisation  performance-metrics: 252 vs 105,120 periods a year, with the 95% interval

Every number on a chart is computed here, from Aperiodic's free sample (Binance BTC-USDT
perpetual, 5m bars, May 2025, no key) loaded through the skills' own qsio.py, by the skills' own
functions (ofi.py, settled_funding.py, metrics.py), and printed to stdout. qsio caches the
sample under QUANT_SKILLS_CACHE (default ~/.cache/quant-skills) and downloads it when absent.
Binance's settled funding history for the month is the committed test fixture
tests/fixtures/backtest-audit/BTCUSDT-fundingRate-2025-05.csv.

Fonts: the published PNGs use Mona Sans and JetBrains Mono (both SIL Open Font License). Set
QS_FONT_DIR to a folder holding MonaSans-Regular.ttf, MonaSans-Bold.ttf and JetBrainsMono.ttf
(QS_MONO_FONT may name the mono file on its own). They are not shipped with this repository;
without them the charts fall back to DejaVu Sans, with the same numbers.
Needs numpy, pandas, matplotlib, Pillow, statsmodels, pyarrow, and the `aperiodic` client when
the sample is not cached yet. Output is deterministic: the same inputs give the same PNG bytes.
"""
from __future__ import annotations

import io
import math
import os
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.ticker import FuncFormatter, MaxNLocator  # noqa: E402
from PIL import Image  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
SCRIPTS = [ROOT / "plugins/quant-microstructure/skills/order-flow-imbalance/scripts",
           ROOT / "plugins/quant-crypto-perps/skills/funding-carry/scripts",
           ROOT / "plugins/quant-foundations/skills/performance-metrics/scripts"]
for p in SCRIPTS:  # every copy of qsio.py is identical (tools/check.py fails if one drifts)
    sys.path.insert(0, str(p))

import metrics  # noqa: E402
import ofi  # noqa: E402
import qsio  # noqa: E402
import settled_funding as sf  # noqa: E402

SAMPLE = "btc-5m"
DATA_LINE = "Binance BTC-USDT perpetual, 5m bars, May 2025, Aperiodic free sample"
BINANCE_HISTORY = ROOT / "tests/fixtures/backtest-audit/BTCUSDT-fundingRate-2025-05.csv"

THEMES = {
    "light": {"paper": "#f6f6f5", "ink": "#141414", "muted": "#5e6066", "rule": "#d0d6de",
              "signal": "#e8571d"},
    "dark": {"paper": "#0c0c0d", "ink": "#efefed", "muted": "#9a9aa1", "rule": "#232323",
             "signal": "#ef5a1f"},
}
WIDTH_IN, DPI = 10.0, 160          # 1600 px wide: 800 CSS px at 2x
BODY, HEAD, TITLE = 13, 14, 19     # pt; 13 pt at 160 dpi is 14.4 CSS px at 800 CSS px wide
MAX_BYTES = 300_000


# --------------------------------------------------------------------------- look
def setup_fonts() -> tuple[list[str], list[str]]:
    font_dir = Path(os.environ.get("QS_FONT_DIR", ""))
    sans, mono = ["DejaVu Sans"], ["DejaVu Sans Mono"]
    regular, bold = font_dir / "MonaSans-Regular.ttf", font_dir / "MonaSans-Bold.ttf"
    if regular.exists() and bold.exists():
        font_manager.fontManager.addfont(str(regular))
        font_manager.fontManager.addfont(str(bold))
        sans = [font_manager.FontProperties(fname=str(regular)).get_name(), "DejaVu Sans"]
    mono_file = Path(os.environ.get("QS_MONO_FONT", font_dir / "JetBrainsMono.ttf"))
    if mono_file.exists():
        font_manager.fontManager.addfont(str(mono_file))
        mono = [font_manager.FontProperties(fname=str(mono_file)).get_name(), "DejaVu Sans Mono"]
    print(f"fonts: text {sans[0]}, numbers {mono[0]}")
    return sans, mono


SANS, MONO = setup_fonts()
plt.rcParams.update({
    "font.family": SANS, "font.size": BODY, "axes.unicode_minus": True,
    "axes.spines.top": False, "axes.spines.right": False, "axes.linewidth": 1.0,
    "xtick.major.size": 0, "ytick.major.size": 0, "xtick.major.pad": 6, "ytick.major.pad": 6,
    "xtick.labelsize": BODY, "ytick.labelsize": BODY, "axes.labelsize": BODY,
    "savefig.dpi": DPI,
})


MARGIN_IN = 0.35                   # left edge of title, subtitle and note


class Frame:
    """A figure laid out in inches from the top-left corner."""

    def __init__(self, height_in: float, t: dict) -> None:
        self.t, self.h = t, height_in
        self.fig = plt.figure(figsize=(WIDTH_IN, height_in), dpi=DPI, facecolor=t["paper"])

    def y(self, top_in: float) -> float:
        return 1 - top_in / self.h

    def axes(self, left_in: float, top_in: float, width_in: float, height_in: float):
        ax = self.fig.add_axes((left_in / WIDTH_IN, self.y(top_in + height_in),
                                width_in / WIDTH_IN, height_in / self.h))
        style(ax, self.t)
        return ax

    def text(self, left_in: float, top_in: float, s: str, **kw):
        kw = {"va": "top", "ha": "left", "fontsize": BODY, "color": self.t["muted"], **kw}
        return self.fig.text(left_in / WIDTH_IN, self.y(top_in), s, **kw)

    def header(self, title: str) -> None:
        txt = self.text(MARGIN_IN, 0.28, title, fontsize=TITLE, fontweight="bold",
                        color=self.t["ink"])
        renderer = self.fig.canvas.get_renderer()
        room = (WIDTH_IN - 2 * MARGIN_IN) * DPI
        while txt.get_window_extent(renderer).width > room:  # a wider fallback font
            txt.set_fontsize(txt.get_fontsize() - 0.5)
        self.text(MARGIN_IN, 0.74, DATA_LINE)

    def note(self, top_in: float, s: str) -> None:
        self.text(MARGIN_IN, top_in, s, linespacing=1.05)


def style(ax, t: dict) -> None:
    ax.set_facecolor(t["paper"])
    for s in ("left", "bottom"):
        ax.spines[s].set_color(t["rule"])
    ax.tick_params(colors=t["muted"], labelcolor=t["muted"], labelfontfamily=MONO)


def minus(s: str) -> str:
    return s.replace("-", "\u2212")


def inline(ax, x: float, y: float, parts: list[tuple[str, dict]], transform=None) -> None:
    """Text runs side by side (e.g. a word in Mona Sans, then a number in JetBrains Mono)."""
    renderer = ax.figure.canvas.get_renderer()
    dx = 0.0
    for s, kw in parts:
        txt = ax.annotate(s, xy=(x, y), xycoords=transform or ax.transAxes, xytext=(dx, 0),
                          textcoords="offset points", ha="left", va="top",
                          annotation_clip=False, **kw)
        dx += txt.get_window_extent(renderer).width * 72 / DPI


def save(frame: Frame, name: str, mode: str) -> None:
    fig = frame.fig
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=DPI, facecolor=fig.get_facecolor())
    plt.close(fig)
    im = Image.open(io.BytesIO(buf.getvalue())).convert("RGB")
    path = OUT / f"{name}-{mode}.png"
    im.save(path, optimize=True)
    for colors in (256, 128, 64):  # flat colours and anti-aliasing survive a palette
        if path.stat().st_size <= MAX_BYTES:
            break
        im.quantize(colors=colors, method=Image.Quantize.MEDIANCUT,
                    dither=Image.Dither.NONE).save(path, optimize=True)
    print(f"wrote {path.relative_to(ROOT)}: {im.width} x {im.height} px, "
          f"{path.stat().st_size / 1000:.0f} KB")


# --------------------------------------------------------------------------- 1. order flow
def ofi_numbers() -> dict:
    """The skill's own `ofi.py bars --source aperiodic --sample btc-5m --horizons 1` path."""
    flow = qsio.fetch_aperiodic("flow", sample=SAMPLE)
    ohlcv = qsio.fetch_aperiodic("ohlcv", sample=SAMPLE)
    df = flow.merge(ohlcv[["time", "close", "volume", "volume_notional"]], on="time", how="inner")
    interval = qsio.FREE_SAMPLES[SAMPLE]["interval"]
    bars = ofi.bar_bars(df, "close", interval, pd.Timedelta("0s"), [1])
    bars = ofi.add_flow_features(bars, "taker_buy_volume", "taker_sell_volume", 60)
    res = ofi.analyse(bars, "imbalance", [1], drop_empty=False)
    panels = []
    for col, reg in (("ret", res["contemporaneous"]), ("fwd_1", res["predictive"]["1"])):
        d = bars[["imbalance", col]].replace([np.inf, -np.inf], np.nan).dropna()
        # ofi.regress returns the slope but not the intercept; the OLS intercept follows from the
        # slope and the means of the same rows, and is used only to draw the fitted line.
        intercept = d[col].mean() - reg["slope"] * d["imbalance"].mean()
        panels.append({"x": d["imbalance"].to_numpy(), "y_bp": d[col].to_numpy() * 1e4,
                       "slope_bp": reg["slope"] * 1e4, "intercept_bp": intercept * 1e4, **reg})
    pooled = np.abs(np.concatenate([p["y_bp"] for p in panels]))
    q995 = float(np.percentile(pooled, 99.5))
    lim = math.ceil(q995 / 10) * 10
    for p in panels:
        p["outside"] = int((np.abs(p["y_bp"]) > lim).sum())
    print("\n[ofi-same-vs-next] ofi.bar_bars + ofi.add_flow_features + ofi.analyse, feature "
          "'imbalance' = (taker_buy - taker_sell) / (taker_buy + taker_sell), latency 0")
    for name, p in zip(("same bar (ret)", "next bar (fwd_1)"), panels):
        print(f"  {name}: R2 {p['r2']:.4f} (raw {p['r2']:.6g}), n {p['n']:,}, slope "
              f"{p['slope_bp']:.4f} bp per unit imbalance, HAC t {p['t']:.2f}, "
              f"bars beyond +/-{lim} bp not drawn: {p['outside']}")
    print(f"  y axis clip: 99.5th percentile of |log return| over both panels {q995:.2f} bp, "
          f"rounded up to {lim} bp")
    return {"panels": panels, "lim": lim, "q995": q995, "res": res}


def chart_ofi(d: dict, mode: str) -> None:
    t = THEMES[mode]
    f = Frame(5.45, t)
    f.header("Order flow explains the bar it is measured in, not the next one")
    left_in, gap_in, w_in, top_in, h_in = 0.95, 0.45, 4.15, 1.6, 2.55
    lim = d["lim"]
    titles = ("The same bar's return", "The next bar's return")
    for i, (p, ttl) in enumerate(zip(d["panels"], titles)):
        ax = f.axes(left_in + i * (w_in + gap_in), top_in, w_in, h_in)
        ax.axhline(0, color=t["rule"], linewidth=1.0, zorder=1)
        ax.axvline(0, color=t["rule"], linewidth=1.0, zorder=1)
        ax.scatter(p["x"], p["y_bp"], s=2.2, color=t["ink"], alpha=0.2, linewidths=0,
                   rasterized=True, zorder=2)
        xs = np.array([-0.9, 0.9])
        ax.plot(xs, p["intercept_bp"] + p["slope_bp"] * xs, color=t["signal"], linewidth=2.4,
                solid_capstyle="round", zorder=3)
        ax.set_xlim(-0.9, 0.9)
        ax.set_ylim(-lim, lim)
        ax.set_xticks([-0.5, 0, 0.5])
        ax.set_xticklabels([minus(f"{v:g}") for v in (-0.5, 0, 0.5)])
        yt = [-lim, -lim / 2, 0, lim / 2, lim]
        ax.set_yticks(yt)
        ax.set_yticklabels([minus(f"{v:g}") for v in yt] if i == 0 else [])
        ax.set_title(ttl, loc="left", fontsize=HEAD, fontweight="bold", color=t["ink"], pad=10)
        box = {"boxstyle": "square,pad=0.2", "facecolor": t["paper"], "edgecolor": "none",
               "alpha": 0.85}
        inline(ax, 0.04, 0.96, [("R²  ", {"fontsize": 21, "fontweight": "bold",
                                          "color": t["ink"], "bbox": box}),
                                (f"{p['r2']:.4f}", {"fontsize": 21, "fontfamily": MONO,
                                                    "color": t["ink"], "bbox": box})])
        inline(ax, 0.04, 0.80, [(f"{p['n']:,} bars", {"color": t["muted"], "bbox": box})])
        if i == 0:
            ax.set_ylabel("Log return, bp", color=t["muted"], labelpad=8)
    f.text(left_in + w_in + gap_in / 2, top_in + h_in + 0.43,
           "Taker imbalance in the bar: (buy − sell) / (buy + sell)", ha="center")
    l_out, r_out = (p["outside"] for p in d["panels"])
    same = f"{l_out} bars in each panel lie" if l_out == r_out else \
        f"{l_out} bars on the left and {r_out} on the right lie"
    f.note(top_in + h_in + 0.92, f"The axes stop at ±{lim} bp; {same} beyond. "
                                 "R² uses every bar. Fit and R² from ofi.py.")
    save(f, "ofi-same-vs-next", mode)


# --------------------------------------------------------------------------- 2. funding
# The chart's window. In May 2025 the bar labelled at a settlement is never far from the bar that
# ends there (at most 0.04 bp), so the chart zooms on two settlements where the gap is clear and of
# opposite sign (+0.0302 and -0.0225 bp), and where the bar ending at the settlement equals
# Binance's archived rate to float precision, so the numbers on the chart agree with each other.
# The note under the chart gives the count over the 92 settlements of the month in the sample.
CONTEXT = (pd.Timestamp("2025-05-17 20:00", tz="UTC"), pd.Timestamp("2025-05-19 20:00", tz="UTC"))
ZOOM = [pd.Timestamp("2025-05-18 08:00", tz="UTC"), pd.Timestamp("2025-05-19 08:00", tz="UTC")]
ZOOM_HALF = pd.Timedelta("40min")
TOL = 1e-6  # settled_funding.py's default validation tolerance: 1e-6 = 0.01 bp


def funding_numbers() -> dict:
    bars = qsio.fetch_aperiodic("funding", sample=SAMPLE)
    bar = qsio.interval_timedelta(qsio.FREE_SAMPLES[SAMPLE]["interval"])
    sched, how = sf.load_venue_history(str(BINANCE_HISTORY), sf.DEFAULT_INTERVAL_H["binance"])
    start, end = bars["time"].iloc[0], bars["time"].iloc[-1] + bar
    sched = sched[(sched["settle_ts"] >= start) & (sched["settle_ts"] < end)].reset_index(drop=True)
    m = sf.rebuild(bars, sched, bar, "time", "funding_rate", "funding_rate_update_frequency")
    val = sf.validate(m, TOL)
    cmp_ = m[m["rate"].notna() & m["venue_rate"].notna() & m["rate_labelled"].notna()]
    labelled_ok = int(((cmp_["rate_labelled"] - cmp_["venue_rate"]).abs() < TOL).sum())
    assert labelled_ok == round(val["labelled_bar_share_within_tol"] * len(cmp_))
    print("\n[funding-settled-bar] settled_funding.load_venue_history + rebuild + validate")
    print(f"  schedule: {how}; intervals (h: count) "
          f"{sched['interval_h'].value_counts().to_dict()}; settlement hours UTC "
          f"{sorted(sched['settle_ts'].dt.hour.unique().tolist())}; {len(sched)} settlements")
    print(f"  bar ending at the settlement within {TOL:g} of Binance: {val['within_tol']} of "
          f"{val['compared']} (max abs err {val['max_abs_err']:.2e}); bar labelled at it: "
          f"{labelled_ok} of {len(cmp_)} ({val['labelled_bar_share_within_tol']:.1%})")
    win = m[(m["settle_ts"] > CONTEXT[0]) & (m["settle_ts"] < CONTEXT[1])]
    print("  settlements in the chart's window (bp per 8h): settled = bar ending there, "
          "labelled = bar labelled there, binance = archive")
    for r in win.itertuples():
        print(f"    {r.settle_ts:%d %b %H:%M}  settled {r.rate * 1e4:.4f}  labelled "
              f"{r.rate_labelled * 1e4:.4f}  binance {r.venue_rate * 1e4:.4f}  "
              f"labelled - settled {(r.rate_labelled - r.rate) * 1e4:+.4f}  status {r.status}")
    series = bars.set_index("time")["funding_rate"] * 1e4
    return {"m": m, "val": val, "labelled_ok": labelled_ok, "n_cmp": len(cmp_),
            "series": series, "bar": bar, "window": win}


def _step(ax, s: pd.Series, bar: pd.Timedelta, **kw) -> None:
    """Each bar drawn flat from its open to its close (left-labelled bars)."""
    x = list(s.index) + [s.index[-1] + bar]
    y = list(s.values) + [s.values[-1]]
    ax.step(x, y, where="post", **kw)


def chart_funding(d: dict, mode: str) -> None:
    t = THEMES[mode]
    f = Frame(5.625, t)
    f.header("The bar labelled at a settlement holds the next period's estimate")
    bar, series, m = d["bar"], d["series"], d["m"]
    left_in, plot_w = 0.95, 8.75

    # two days of the running estimate, with the settled rates
    ax = f.axes(left_in, 1.2, plot_w, 0.85)
    ctx = series[(series.index >= CONTEXT[0]) & (series.index < CONTEXT[1])]
    for z in ZOOM:
        ax.axvspan(z - ZOOM_HALF, z + ZOOM_HALF, color=t["rule"],
                   alpha=0.6 if mode == "light" else 1.0, linewidth=0, zorder=0)
    _step(ax, ctx, bar, color=t["muted"], linewidth=1.3, zorder=2)
    win = d["window"]
    ax.scatter(win["settle_ts"], win["rate"] * 1e4, s=34, color=t["signal"], zorder=3,
               linewidths=0)
    ax.text(0.008, 0.04, "5m running estimate", transform=ax.transAxes, color=t["muted"],
            va="bottom", ha="left")
    ax.set_xlim(CONTEXT[0], CONTEXT[1])
    ax.set_ylim(0, 1.15)
    ax.set_yticks([0, 0.5, 1.0])
    ax.set_yticklabels(["0", "0.5", "1.0"])
    ticks = pd.date_range(CONTEXT[0].ceil("12h"), CONTEXT[1], freq="12h")
    ax.set_xticks(ticks)
    ax.set_xticklabels([f"{x.day} {x:%b %H:%M}" for x in ticks])
    ax.set_ylabel("bp per 8h", color=t["muted"], labelpad=8)

    # what the two markers are
    handles = [Line2D([], [], color=t["signal"], linewidth=3.2, marker="o", markersize=8,
                      markeredgewidth=0),
               Line2D([], [], color=t["muted"], linewidth=3.2, marker="o", markersize=8,
                      markerfacecolor=t["paper"], markeredgecolor=t["muted"],
                      markeredgewidth=1.8)]
    f.fig.legend(handles, ["Settled: the bar ending at the settlement",
                           "Next period's estimate: the bar labelled at it"],
                 loc="upper left", bbox_to_anchor=(MARGIN_IN / WIDTH_IN, f.y(2.55)), ncol=2,
                 frameon=False, fontsize=BODY, labelcolor=t["ink"], handlelength=1.8,
                 handletextpad=0.6, columnspacing=2.2, borderaxespad=0, borderpad=0)

    # 40 minutes either side of two settlements
    zw, zgap = 4.1, 0.55
    for i, T in enumerate(ZOOM):
        row = m.loc[m["settle_ts"] == T].iloc[0]
        settled, labelled = row["rate"] * 1e4, row["rate_labelled"] * 1e4
        z = series[(series.index >= T - ZOOM_HALF) & (series.index < T + ZOOM_HALF)]
        ax = f.axes(left_in + i * (zw + zgap), 3.3, zw, 1.4)
        ax.axvline(T, color=t["muted"], linewidth=1.0, linestyle=(0, (3, 3)), zorder=1)
        _step(ax, z, bar, color=t["muted"], linewidth=1.3, zorder=2)
        ax.plot([T - bar, T], [settled, settled], color=t["signal"], linewidth=3.2,
                solid_capstyle="butt", zorder=3)
        ax.scatter([T - bar / 2], [settled], s=64, color=t["signal"], zorder=4, linewidths=0)
        ax.plot([T, T + bar], [labelled, labelled], color=t["muted"], linewidth=3.2,
                solid_capstyle="butt", zorder=3)
        ax.scatter([T + bar / 2], [labelled], s=64, facecolor=t["paper"], edgecolor=t["muted"],
                   linewidths=1.8, zorder=4)
        lo, hi = float(z.min()), float(z.max())
        ax.set_ylim(lo - 0.3 * (hi - lo), hi + 0.3 * (hi - lo))
        ax.set_xlim(T - ZOOM_HALF, T + ZOOM_HALF)
        xt = [T - pd.Timedelta("30min"), T, T + pd.Timedelta("30min")]
        ax.set_xticks(xt)
        ax.set_xticklabels([f"{x:%H:%M}" for x in xt])
        ax.yaxis.set_major_locator(MaxNLocator(nbins=3))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.2f}"))
        ax.set_title(f"{T.day} {T:%B}, settlement at {T:%H:%M} UTC", loc="left", fontsize=HEAD,
                     fontweight="bold", color=t["ink"], pad=10)
        up = labelled > settled  # the path rises through the settlement: label away from it
        ax.annotate(f"{settled:.4f}", xy=(T - bar / 2, settled), xytext=(-9, 7 if up else -7),
                    textcoords="offset points", ha="right", va="bottom" if up else "top",
                    fontfamily=MONO, fontsize=BODY + 1, fontweight="bold", color=t["ink"])
        ax.annotate(f"{labelled:.4f}", xy=(T + bar / 2, labelled), xytext=(9, -7 if up else 7),
                    textcoords="offset points", ha="left", va="top" if up else "bottom",
                    fontfamily=MONO, fontsize=BODY + 1, color=t["muted"])
        if i == 0:
            ax.set_ylabel("bp per 8h", color=t["muted"], labelpad=8)
    paid = " and ".join(f"{r.venue_rate * 1e4:.4f} bp{' paid' if k == 0 else ''} on "
                        f"{r.settle_ts.day} {r.settle_ts:%B}"
                        for k, r in enumerate(m[m["settle_ts"].isin(ZOOM)].itertuples()))
    v = d["val"]
    f.note(5.07, f"Binance's archive shows {paid}. Over {v['compared']} May\n"
                 f"settlements, the bar ending at each matches it within 0.01 bp {v['within_tol']} "
                 f"times; the labelled bar, {d['labelled_ok']}.")
    save(f, "funding-settled-bar", mode)


# --------------------------------------------------------------------------- 3. Sharpe
def sharpe_numbers() -> dict:
    """The skill's own `metrics.py --source aperiodic --sample btc-5m` path: buy and hold of the
    ohlcv close, simple returns, periods per year from the time column on a 24/7 calendar."""
    ohlcv = qsio.fetch_aperiodic("ohlcv", sample=SAMPLE)
    args = type("Args", (), {"time_col": "time", "ret_col": None, "equity_col": None,
                             "price_col": "close", "log_returns": False})()
    r, times, what = metrics.returns_from_frame(ohlcv, args)
    ppy, sec, how = metrics.resolve_periods(times, None, "24/7", None)
    res = metrics.compute(r, ppy, times=times, interval_seconds=sec)
    out = {"n": res["n_returns"], "ppy": ppy, "sr": res["sharpe_annual"],
           "sr252": res["sharpe_if_252"], "ci": res["sharpe_ci95_annual"], "psr": res["psr_vs_0"],
           "ratio": res["sharpe_annual"] / res["sharpe_if_252"]}
    print("\n[sharpe-annualisation] metrics.returns_from_frame + resolve_periods + compute")
    print(f"  input: {what}, {out['n']:,} returns; annualisation: {how}")
    print(f"  sharpe_annual {out['sr']:.4f} -> {out['sr']:.2f}; sharpe_if_252 {out['sr252']:.4f} "
          f"-> {out['sr252']:.2f}; ratio {out['ratio']:.4f} = sqrt({ppy:,.0f} / 252) "
          f"{math.sqrt(ppy / 252):.4f}")
    print(f"  sharpe_ci95_annual [{out['ci'][0]:.4f}, {out['ci'][1]:.4f}] -> "
          f"[{out['ci'][0]:.2f}, {out['ci'][1]:.2f}]; PSR vs 0 {out['psr']:.3f} (not on the chart)")
    return out


def chart_sharpe(d: dict, mode: str) -> None:
    t = THEMES[mode]
    f = Frame(4.95, t)
    f.header(f"The periods-per-year factor alone moves this Sharpe {d['ratio']:.1f} times")
    ax = f.axes(2.75, 1.3, 6.95, 2.3)
    ax.spines["left"].set_visible(False)
    lo, hi = d["ci"]
    ax.set_xlim(-5, 12)
    ax.set_ylim(-1.0, 1.55)
    ax.axvline(0, color=t["ink"], linewidth=1.2, zorder=1)
    ax.grid(axis="x", color=t["rule"], linewidth=0.8)
    ax.set_axisbelow(True)
    ax.set_xticks([-5, 0, 5, 10])
    ax.set_xticklabels([minus(f"{v}") for v in (-5, 0, 5, 10)])
    ax.set_yticks([])
    h = 0.42
    y_wrong, y_right = 1.1, 0.15
    ax.barh(y_wrong, d["sr252"], height=h, color=t["muted"], zorder=2)
    ax.barh(y_right, d["sr"], height=h, color=t["signal"], zorder=2)
    num = {"fontfamily": MONO, "fontsize": 17, "va": "center"}
    ax.text(d["sr252"] + 0.3, y_wrong, f"{d['sr252']:.2f}", color=t["ink"], ha="left", **num)
    ax.text(d["sr"] - 0.3, y_right, f"{d['sr']:.2f}", color=t["paper"], ha="right",
            fontweight="bold", **num)
    # the 95% interval of the right one, just under its bar
    yw = y_right - h / 2 - 0.2
    ax.plot([lo, hi], [yw, yw], color=t["ink"], linewidth=1.8, zorder=3, solid_capstyle="butt")
    for x in (lo, hi):
        ax.plot([x, x], [yw - 0.09, yw + 0.09], color=t["ink"], linewidth=1.8, zorder=3)
    small = {"fontfamily": MONO, "fontsize": BODY, "color": t["ink"], "va": "center"}
    ax.text(lo - 0.3, yw, minus(f"{lo:.2f}"), ha="right", **small)
    ax.text(hi + 0.3, yw, minus(f"{hi:.2f}"), ha="left", **small)
    ax.text((lo + hi) / 2, yw - 0.2, "95% interval: one month of data cannot tell it from zero",
            color=t["muted"], ha="center", va="top", zorder=4,
            bbox={"boxstyle": "square,pad=0.15", "facecolor": t["paper"], "edgecolor": "none"})
    lbl = {"ha": "right", "va": "center", "transform": ax.get_yaxis_transform()}
    ax.text(-0.04, y_wrong + 0.11, "252 a year", color=t["ink"], fontweight="bold",
            fontsize=BODY + 1, **lbl)
    ax.text(-0.04, y_wrong - 0.16, "equity default", color=t["muted"], **lbl)
    ax.text(-0.04, y_right + 0.11, f"{d['ppy']:,.0f} a year", color=t["ink"], fontweight="bold",
            fontsize=BODY + 1, **lbl)
    ax.text(-0.04, y_right - 0.16, "5m bars, 365 days", color=t["muted"], **lbl)
    ax.set_xlabel("Annualised Sharpe ratio of the same returns", color=t["muted"], labelpad=8)
    f.note(4.33, f"Buy and hold of the close, {d['n']:,} five-minute returns. The two differ by "
                 f"√({d['ppy']:,.0f} / 252) for any\nreturns. Analytic 95% interval (Lo 2002, "
                 "with skew and kurtosis). All numbers from metrics.py.")
    save(f, "sharpe-annualisation", mode)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    o, f, s = ofi_numbers(), funding_numbers(), sharpe_numbers()
    print()
    for mode in THEMES:
        chart_ofi(o, mode)
        chart_funding(f, mode)
        chart_sharpe(s, mode)
    return 0


if __name__ == "__main__":
    sys.exit(main())
