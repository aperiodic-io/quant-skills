#!/usr/bin/env python3
"""Render the three README highlight charts, each in a light and a dark version.

    python docs/media/make_highlights.py

  backtest-equity       backtest-audit: the naive backtest's equity against the recomputed one
  ofi-same-vs-next      order-flow-imbalance: flow explains its own bar, not the next one
  sharpe-annualisation  performance-metrics: 252 vs 105,120 periods a year, with the 95% interval

Every number on a chart is computed here, from Aperiodic's free sample (Binance BTC-USDT
perpetual, 5m bars, May 2025, no key) loaded through the skills' own qsio.py, by the skills' own
functions (audit_backtest.py and recompute_pnl.py, ofi.py, metrics.py), and printed to stdout.
qsio caches the sample under QUANT_SKILLS_CACHE (default ~/.cache/quant-skills) and downloads it
when absent.

Fonts: the published PNGs use Mona Sans Expanded and JetBrains Mono (both SIL Open Font
License), from these releases:
  https://github.com/github/mona-sans/releases/download/v2.0/MonaSans.zip
      MonaSans/ttf/MonaSansExpanded-Regular.ttf and MonaSansExpanded-Bold.ttf
  https://github.com/JetBrains/JetBrainsMono/releases/download/v2.304/JetBrainsMono-2.304.zip
      fonts/ttf/JetBrainsMono-Regular.ttf
Set QS_FONT_DIR to a folder holding those three files (MonaSans-Regular.ttf, MonaSans-Bold.ttf
and JetBrainsMono.ttf are read too; QS_MONO_FONT may name the mono file on its own). They are not
shipped with this repository; without them the charts fall back to DejaVu Sans, with the same
numbers.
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
from matplotlib.ticker import FixedLocator, FuncFormatter, MaxNLocator, NullLocator  # noqa: E402
from PIL import Image  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
SCRIPTS = [ROOT / "plugins/quant-microstructure/skills/order-flow-imbalance/scripts",
           ROOT / "plugins/quant-foundations/skills/backtest-audit/scripts",
           ROOT / "plugins/quant-foundations/skills/performance-metrics/scripts"]
for p in SCRIPTS:  # every copy of qsio.py is identical (tools/check.py fails if one drifts)
    sys.path.insert(0, str(p))

import audit_backtest as ab  # noqa: E402
import metrics  # noqa: E402
import ofi  # noqa: E402
import qsio  # noqa: E402
import recompute_pnl as rp  # noqa: E402

SAMPLE = "btc-5m"
DATA_LINE = "Binance BTC-USDT perpetual, 5m bars, May 2025, Aperiodic free sample"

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
    for stem in ("MonaSansExpanded", "MonaSans"):
        regular, bold = font_dir / f"{stem}-Regular.ttf", font_dir / f"{stem}-Bold.ttf"
        if regular.exists() and bold.exists():
            break
    if regular.exists() and bold.exists():
        font_manager.fontManager.addfont(str(regular))
        font_manager.fontManager.addfont(str(bold))
        sans = [font_manager.FontProperties(fname=str(regular)).get_name(), "DejaVu Sans"]
    mono_file = Path(os.environ.get("QS_MONO_FONT", font_dir / "JetBrainsMono.ttf"))
    if not mono_file.exists() and (font_dir / "JetBrainsMono-Regular.ttf").exists():
        mono_file = font_dir / "JetBrainsMono-Regular.ttf"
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


# --------------------------------------------------------------------------- 1. backtest
def backtest_numbers() -> dict:
    """The skill's own `audit_backtest.py --demo` inputs and recomputation: the naive backtest's
    per-bar PnL, and rp.ledger with next-open fills, with and without the demo's costs."""
    bars, target, funding, user, _ = ab.demo_inputs()
    cap = 100_000.0
    hs = bars["spread_bps_avg"].to_numpy(float) / 2  # the demo's half spread per bar
    common = dict(interval="5m", execution="next-open", sizing="compound", capital=cap,
                  funding=funding)
    zero = rp.ledger(bars, target, fee_bps=0.0, half_spread_bps=0.0, **common)
    real = rp.ledger(bars, target, fee_bps=5.0, half_spread_bps=hs, **common)
    # Each bar's PnL is booked at the bar's close: equity is known at time + 5m.
    t = pd.to_datetime(bars["time"], utc=True) + pd.Timedelta("5min")
    paths = {}
    for key, net in (("naive", user["net"].to_numpy(float)), ("zero", zero["net_pnl"].to_numpy(float)),
                     ("real", real["net_pnl"].to_numpy(float))):
        eq = cap + np.cumsum(net)
        paths[key] = pd.Series(np.concatenate([[cap], eq]), index=[t.iloc[0] - pd.Timedelta("5min"), *t])
    tot = {k: float(v.iloc[-1] / cap - 1) for k, v in paths.items()}
    print("\n[backtest-equity] audit_backtest.demo_inputs + recompute_pnl.ledger (compound sizing, "
          "capital 100,000)")
    print(f"  naive backtest (each trade earns its signal bar's return, no costs): {tot['naive']:+.2%}")
    print(f"  next-open fills, no fees or spread, funding booked: {tot['zero']:+.2%}")
    print(f"  next-open fills, 5 bp fee, half the bar's average spread, funding: {tot['real']:+.2%}")
    return {"paths": paths, "tot": tot, "cap": cap}


def pct(x: float) -> str:
    return minus(f"{x * 100:+,.0f}%")


def money(v: float, _pos=None) -> str:
    return f"${v / 1e6:g}M" if v >= 1e6 else f"${v / 1e3:g}k"


def chart_backtest(d: dict, mode: str) -> None:
    t = THEMES[mode]
    tot = d["tot"]
    f = Frame(5.45, t)
    # The next-bar fill alone takes it to about zero; the costs of ~4,100 fills take the rest.
    f.header(f"The backtest shows {pct(tot['naive'])}. Filled at the next bar, {pct(tot['zero'])}; "
             f"with costs, {pct(tot['real'])}")
    ax = f.axes(1.05, 1.35, 5.45, 2.75)
    ax.set_yscale("log")
    ax.set_ylim(9_000, 2_200_000)
    ax.yaxis.set_major_locator(FixedLocator([10_000, 30_000, 100_000, 300_000, 1_000_000]))
    ax.yaxis.set_minor_locator(NullLocator())
    ax.yaxis.set_major_formatter(FuncFormatter(money))
    ax.grid(axis="y", color=t["rule"], linewidth=0.8)
    ax.set_axisbelow(True)
    p = d["paths"]
    start, end = p["naive"].index[0], p["naive"].index[-1]
    ax.set_xlim(start, end)
    ticks = [pd.Timestamp(f"2025-05-{day:02d}", tz="UTC") for day in (1, 8, 15, 22, 29)]
    ax.set_xticks(ticks)
    ax.set_xticklabels([f"{x.day} May" for x in ticks])
    ax.axhline(d["cap"], color=t["muted"], linewidth=1.0, linestyle=(0, (2, 3)), zorder=1)
    lines = [("naive", t["ink"], 1.6, "What the backtest shows"),
             ("zero", t["muted"], 1.6, "Filled at the next open"),
             ("real", t["signal"], 2.4, "Plus fees and the spread")]
    for key, colour, width, _ in lines:
        ax.plot(p[key].index, p[key].values, color=colour, linewidth=width, zorder=3,
                solid_joinstyle="round")
    # direct labels at the right end, in the figure's margin
    for key, colour, _, label in lines:
        y_end = p[key].values[-1]
        ax.annotate(label, xy=(end, y_end), xytext=(12, 7), textcoords="offset points",
                    ha="left", va="bottom", color=colour if key != "zero" else t["muted"],
                    fontsize=BODY, annotation_clip=False)
        ax.annotate(pct(tot[key]), xy=(end, y_end), xytext=(12, -5), textcoords="offset points",
                    ha="left", va="top", color=colour, fontsize=BODY + 2, fontfamily=MONO,
                    fontweight="bold", annotation_clip=False)
    ax.set_ylabel("Equity, start $100k", color=t["muted"], labelpad=8)
    f.note(4.62, "Long for one bar after a bar with net taker buying. The backtest books each trade "
                 "at the return\nof the bar its signal came from. backtest-audit fills it at the next "
                 "open and books\nthe settled funding, then adds a 5 bp fee and half the bar's "
                 "average spread.")
    save(f, "backtest-equity", mode)


# --------------------------------------------------------------------------- 2. order flow
N_GROUPS = 20


def ofi_numbers() -> dict:
    """The skill's own `ofi.py bars --source aperiodic --sample btc-5m --horizons 1` path."""
    flow = qsio.fetch_aperiodic("flow", sample=SAMPLE)
    ohlcv = qsio.fetch_aperiodic("ohlcv", sample=SAMPLE)
    df = flow.merge(ohlcv[["time", "close", "volume", "volume_notional"]], on="time", how="inner")
    interval = qsio.FREE_SAMPLES[SAMPLE]["interval"]
    bars = ofi.bar_bars(df, "close", interval, pd.Timedelta("0s"), [1])
    bars = ofi.add_flow_features(bars, "taker_buy_volume", "taker_sell_volume", 60)
    res = ofi.analyse(bars, "imbalance", [1], drop_empty=False)
    same, nxt = res["contemporaneous"], res["predictive"]["1"]
    # The chart draws group averages: the bars sorted by imbalance into equal-count groups. R2 is
    # ofi.py's, over every bar.
    d = bars[["imbalance", "ret", "fwd_1"]].replace([np.inf, -np.inf], np.nan).dropna()
    g = pd.qcut(d["imbalance"].rank(method="first"), N_GROUPS, labels=False)
    grp = d.groupby(g).agg(x=("imbalance", "mean"), same=("ret", "mean"), nxt=("fwd_1", "mean"),
                           n=("imbalance", "size"))
    grp[["same", "nxt"]] *= 1e4
    print("\n[ofi-same-vs-next] ofi.bar_bars + ofi.add_flow_features + ofi.analyse, feature "
          "'imbalance' = (taker_buy - taker_sell) / (taker_buy + taker_sell), latency 0")
    print(f"  same bar: R2 {same['r2']:.4f} (raw {same['r2']:.6g}), n {same['n']:,}; next bar: R2 "
          f"{nxt['r2']:.4f} (raw {nxt['r2']:.6g}), n {nxt['n']:,}")
    print(f"  {N_GROUPS} groups of {grp['n'].min()} to {grp['n'].max()} bars ({len(d):,} bars); "
          f"group averages, bp: same bar {grp['same'].min():.1f} to {grp['same'].max():.1f}, "
          f"next bar {grp['nxt'].min():.1f} to {grp['nxt'].max():.1f}")
    return {"grp": grp, "same": same, "nxt": nxt, "n": len(d)}


def chart_ofi(d: dict, mode: str) -> None:
    t = THEMES[mode]
    grp = d["grp"]
    f = Frame(5.6, t)
    f.header("Order flow explains the bar it is measured in, not the next one")
    ax = f.axes(1.05, 1.35, 5.45, 2.75)
    ax.axhline(0, color=t["rule"], linewidth=1.0, zorder=1)
    ax.axvline(0, color=t["rule"], linewidth=1.0, zorder=1)
    ax.plot(grp["x"], grp["nxt"], color=t["muted"], linewidth=1.8, marker="o", markersize=5,
            zorder=3)
    ax.plot(grp["x"], grp["same"], color=t["signal"], linewidth=2.4, marker="o", markersize=6,
            zorder=4)
    lim = math.ceil(max(abs(grp["same"]).max(), abs(grp["nxt"]).max()) / 5) * 5
    ax.set_ylim(-lim, lim)
    ax.yaxis.set_major_locator(MaxNLocator(5, symmetric=True))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: minus(f"{v:g}")))
    ax.set_xlim(-0.6, 0.6)
    ax.set_xticks([-0.5, -0.25, 0, 0.25, 0.5])
    ax.set_xticklabels([minus(f"{v:g}") for v in (-0.5, -0.25, 0, 0.25, 0.5)])
    ax.set_xlabel("Taker imbalance in the bar: (buy − sell) / (buy + sell)", color=t["muted"],
                  labelpad=8)
    ax.set_ylabel("Average log return, bp", color=t["muted"], labelpad=8)
    last = grp.iloc[-1]
    for key, colour, label, r2 in (("same", t["signal"], "The same bar's return", d["same"]["r2"]),
                                   ("nxt", t["muted"], "The next bar's return", d["nxt"]["r2"])):
        y = last[key]
        ax.annotate(label, xy=(1, y), xycoords=("axes fraction", "data"), xytext=(12, 7),
                    textcoords="offset points", ha="left", va="bottom",
                    color=t["ink"] if key == "same" else t["muted"], fontsize=BODY,
                    annotation_clip=False)
        ax.annotate(f"R² {r2:.4f}", xy=(1, y), xycoords=("axes fraction", "data"),
                    xytext=(12, -5), textcoords="offset points", ha="left", va="top",
                    color=colour, fontsize=BODY + 2, fontfamily=MONO, fontweight="bold",
                    annotation_clip=False)
    per = int(round(d["n"] / N_GROUPS))
    f.note(4.92, f"Five-minute bars sorted by imbalance into {N_GROUPS} groups of about {per}; each dot "
                 f"is a group's average\nreturn. R² is ofi.py's, over all {d['same']['n']:,} bars. "
                 "The same-bar fit is price impact, not a forecast.")
    save(f, "ofi-same-vs-next", mode)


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
    b, o, s = backtest_numbers(), ofi_numbers(), sharpe_numbers()
    print()
    for mode in THEMES:
        chart_backtest(b, mode)
        chart_ofi(o, mode)
        chart_sharpe(s, mode)
    return 0


if __name__ == "__main__":
    sys.exit(main())
