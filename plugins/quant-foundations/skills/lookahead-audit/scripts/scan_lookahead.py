#!/usr/bin/env python3
"""Static scan for look-ahead patterns in Python files and notebooks. Offline; reads code only.

    python3 scan_lookahead.py research/            # every .py and .ipynb below it
    python3 scan_lookahead.py features.py backtest.ipynb --json findings.json

Each finding has file, line, rule, severity and the fix. Severity `leak`: the pattern uses future
data whenever it feeds a feature, a signal or a fill. `check`: often a leak, depends on context;
read the line. `label`: a target built from the future, which is fine as long as it never enters
the features. Exit code 1 when any `leak` or `check` is found. A clean scan does not prove the code
is clean: run truncation_test.py on the feature functions too.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

LABEL_NAME = re.compile(r"(fwd|forward|future|target|label|^y$|^y_|_y$|next)", re.I)
POSITION = r"(signal|signals|position|positions|pos|weight|weights|holding|holdings)"
NEXT_RET = re.compile(r"fwd|forward|next|future|shift\(\s*-", re.I)

# Call arguments, allowing two levels of nested parentheses: merge_asof(a.sort_values("time"), ...)
# must not stop at the first ")". [^()] crosses newlines, so a call split across lines matches.
ARGS = r"(?:[^()]|\((?:[^()]|\([^()]*\))*\))*"
# A series expression: x, df.x, df["x"], df.loc[:, "x"]
SER = r"(?<![\w.\]])([A-Za-z_][\w\.]*(?:\[[^\]\n]+\])?)"
FULL_STAT = r"(?:mean|median|std|var|max|min|quantile)\(|iloc\[\s*-1\s*\]|values\[\s*-1\s*\]"
_FULL_FIX = ("centring or scaling a series by its own whole-sample mean, std, max, quantile or last value "
             "uses the future. Use rolling or expanding statistics.")

# (rule, severity, regex, fix). Regexes run over the whole file with comments blanked.
RULES = [
    ("negative-shift", "leak",
     r"\.(?:shift|diff|pct_change)\(\s*(?:periods\s*=\s*)?-\s*[\w(]"
     r"|\broll\(\s*[^,()]+(?:\([^()]*\))?\s*,\s*(?:shift\s*=\s*)?-\s*[\w(]",
     "shift(-k), diff(-k), pct_change(-k) and np.roll(x, -k) pull a later row into row t. Only "
     "labels may do this; features use shift(k >= 0)."),
    ("centred-window", "leak", r"center\s*=\s*True",
     "a centred window averages rows after t. Use a trailing window (center=False)."),
    ("centred-filter", "leak",
     r"\bconvolve\(" + ARGS + r"\bmode\s*=\s*['\"]same['\"]"
     r"|(?<![\w.])(?:\w+\.)*(?:sos)?filtfilt\(|\bsavgol_filter\(|\bgaussian_filter1d\(|\buniform_filter1d\(",
     "a centred or two-pass filter (convolve mode='same', filtfilt, savgol, gaussian/uniform_filter1d) "
     "uses rows after t. Use a causal filter: a trailing rolling mean, ewm, or lfilter."),
    ("backward-fill", "leak",
     r"\.(?:bfill|backfill)\(|method\s*=\s*['\"](?:bfill|backfill|nearest)['\"]"
     r"|limit_direction\s*=\s*['\"](?:backward|both)['\"]",
     "backward (or nearest) fill copies a later value into a gap. Use ffill, or leave the gap missing."),
    ("interpolation", "leak", r"\.interpolate\(",
     "interpolation uses the next known value. Forward-fill, or leave the gap missing."),
    ("full-sample-zscore", "leak",
     r"\(\s*([A-Za-z_][\w\.]*(?:\[[^\]]+\])?)\s*-\s*\1\s*\.mean\(\s*\)\s*\)\s*/\s*\1\s*\.std\(",
     "mean and std over the whole sample include the future. Use rolling or expanding stats, shifted."),
    ("full-sample-zscore", "leak", r"(?<![\w.])(?:stats\.)?zscore\(",
     "scipy zscore uses the whole sample. Use a trailing window."),
    ("full-sample-minmax", "leak",
     r"\(\s*([A-Za-z_][\w\.]*(?:\[[^\]]+\])?)\s*-\s*\1\s*\.min\(\s*\)\s*\)\s*/\s*\(\s*\1\s*\.max\(",
     "min and max over the whole sample include the future. Use rolling or expanding min and max."),
    # x - x.mean() alone is common in statistics code (check); dividing by a whole-sample std, max,
    # quantile or last value, or centring on a line that also divides by a std, is a leak.
    ("full-sample-stat", "check",
     SER + r"\s*(?:-\s*|\.sub\(\s*)(?:\1\s*\.(?:abs\(\s*\)\s*\.)?(?:" + FULL_STAT + r")"
     r"|np\.(?:nan)?(?:mean|median|max|min)\(\s*\1\s*\))", _FULL_FIX),
    ("full-sample-stat", "leak",
     SER + r"\s*(?:/\s*|\.(?:div|truediv)\(\s*)(?:\1\s*\.(?:abs\(\s*\)\s*\.)?(?:" + FULL_STAT + r")"
     r"|np\.(?:nan)?(?:std|max|min)\(\s*\1\s*\))", _FULL_FIX),
    ("full-sample-impute", "leak", r"\.fillna\(\s*[\w\.\[\]'\"]*\.(?:mean|median)\(\s*\)\s*\)",
     "filling with the sample mean or median uses the future. Use an expanding statistic or ffill."),
    ("full-sample-bins", "leak", r"\bqcut\(",
     "quantile bins from the whole sample include the future. Bin with expanding quantiles."),
    ("full-sample-bins", "check",
     r"(?<![\w.])(?:pd\.)?cut\(\s*[^(),]+(?:\([^()]*\))?\s*,\s*(?:bins\s*=\s*)?\d+\s*[,)]",
     "pd.cut with a number of bins takes their edges from the whole sample's min and max. Pass fixed "
     "edges, or bin with expanding quantiles."),
    ("full-sample-rank", "check", r"\.rank\(",
     "a rank over the whole column compares each row with later rows. Use rolling(w).rank() or "
     "expanding().rank(), unless this ranks a cross-section at one time."),
    ("scaler-on-all-data", "leak",
     r"\b(?:StandardScaler|MinMaxScaler|RobustScaler|QuantileTransformer|PowerTransformer|PCA)\([^)]*\)\s*\.fit(?:_transform)?\((?![^)]*train)",
     "a scaler or PCA fitted on all rows sees the test period. Fit on the training window only."),
    ("right-labelled-resample", "check", r"resample\(" + ARGS + r"(?:label|closed)\s*=\s*['\"]right['\"]",
     "right labels stamp a bucket at its close. On left-labelled bars every later join is one bar early."),
    ("pandas-right-default", "check", r"resample\(\s*['\"](?:W|W-\w+|ME|M|BME|QE|Q|YE|Y|A)['\"]",
     "pandas labels weekly, monthly and yearly buckets on the right by default. Pass label/closed or shift."),
    ("forward-asof-join", "leak", r"merge_asof\(" + ARGS + r"direction\s*=\s*['\"](?:forward|nearest)['\"]",
     "a forward or nearest as-of join attaches a later row. Use direction='backward' on known-at times."),
    ("join-on-bar-open", "check",
     r"merge(?:_asof)?\((?!" + ARGS + r"known_at)" + ARGS +
     r"\b(?:left_on|right_on|on)\s*=\s*\[?(?:\s*['\"][^'\"]*['\"]\s*,)*\s*"
     r"['\"](?:time|ts|timestamp|open_time|date|datetime)['\"]",
     "joining on bar open times: a bar is known only at time + interval. Join on known_at."),
    ("shuffled-split", "leak", r"train_test_split\((?!" + ARGS + r"shuffle\s*=\s*False)" + ARGS + r"\)",
     "a shuffled split puts future rows in training. Split by time (shuffle=False), with a gap."),
    ("shuffled-kfold", "leak", r"KFold\(" + ARGS + r"shuffle\s*=\s*True",
     "shuffled k-fold leaks overlapping labels. Use purged, embargoed time-series folds."),
]
# a .rank() on a rolling/expanding window, a groupby or across columns is not a full-column rank
_RANK_OK = re.compile(r"(?:rolling|expanding|ewm|groupby)\(|axis\s*=\s*(?:1|['\"]columns['\"])")


def blank_comments(code: str) -> str:
    """Replace # comments with spaces, keeping offsets (strings containing # are rare in this code)."""
    return re.sub(r"#[^\n]*", lambda m: " " * len(m.group(0)), code)


def same_bar_findings(code: str) -> list[tuple[int, str]]:
    """position * return on the same row, with no shift and no forward return on the line."""
    out = []
    for i, line in enumerate(code.splitlines(), 1):
        if "*" not in line or not re.search(r"ret", line, re.I) or not re.search(POSITION, line, re.I):
            continue
        if "shift(" in line or NEXT_RET.search(line):
            continue
        for a, b in re.findall(r"([\w\.\[\]'\"]+)\s*\*\s*([\w\.\[\]'\"]+)", line):
            if (re.search(POSITION, a, re.I) and re.search("ret", b, re.I)) or \
                    (re.search("ret", a, re.I) and re.search(POSITION, b, re.I)):
                out.append((i, line.strip()))
                break
    return out


def assigned_name(line: str) -> str:
    # df["fwd_1"] = ..., out[f"fwd_{h}"] = ..., y = ... (the key of an f-string or plain subscript)
    m = re.match(r"\s*([\w.]+(?:\[[frbFRB]?['\"][^'\"]*['\"]\])?)\s*=(?!=)", line)
    if not m:
        return ""
    name = m.group(1)
    q = re.search(r"\[[frbFRB]?['\"]([^'\"]+)['\"]\]", name)
    return q.group(1) if q else name.split(".")[-1]


def scan_code(code: str, file: str) -> list[dict]:
    code = blank_comments(code)
    lines = code.splitlines()
    found = []
    for rule, sev, rx, fix in RULES:
        for m in re.finditer(rx, code):
            ln = code.count("\n", 0, m.start()) + 1
            text = lines[ln - 1].strip() if ln <= len(lines) else ""
            s = sev
            fix_ = fix
            if rule == "negative-shift" and LABEL_NAME.search(assigned_name(lines[ln - 1])):
                s, fix_ = "label", "a target built from the future: fine as a label, never as a feature."
            elif rule == "full-sample-rank" and _RANK_OK.search(text):
                continue
            elif rule == "full-sample-stat":
                if re.search(r"\bstd\(", text):
                    s = "leak"  # a z-score written another way
                if "groupby(" in text:
                    s = "check"  # per asset it leaks; per timestamp (a cross-section) it does not
            found.append({"file": file, "line": ln, "rule": rule, "severity": s, "code": text, "fix": fix_})
    for ln, text in same_bar_findings(code):
        found.append({"file": file, "line": ln, "rule": "same-bar-execution", "severity": "leak", "code": text,
                      "fix": "the position decided on bar t earns bar t's return. Use position.shift(1) * return."})
    # a z-score or min-max line also matches the generic full-sample-stat rule: report it once
    specific = {(f["file"], f["line"]) for f in found if f["rule"] in ("full-sample-zscore", "full-sample-minmax")}
    found = [f for f in found if not (f["rule"] == "full-sample-stat" and (f["file"], f["line"]) in specific)]
    uniq = {(f["file"], f["line"], f["rule"]): f for f in found}
    return sorted(uniq.values(), key=lambda f: (f["file"], f["line"]))


def read_code(path: Path) -> str:
    if path.suffix == ".ipynb":
        nb = json.loads(path.read_text(encoding="utf-8"))
        cells = [("".join(c["source"]) if isinstance(c["source"], list) else c["source"])
                 for c in nb.get("cells", []) if c.get("cell_type") == "code"]
        return "\n".join(cells)
    return path.read_text(encoding="utf-8", errors="replace")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Static scan for look-ahead patterns.")
    p.add_argument("paths", nargs="+", help=".py or .ipynb files, or folders")
    p.add_argument("--json", help="write findings as JSON here")
    a = p.parse_args(argv)
    files = []
    for s in a.paths:
        q = Path(s)
        if not q.exists():
            raise SystemExit(f"{q} does not exist")
        files += sorted(x for x in q.rglob("*") if x.suffix in (".py", ".ipynb")) if q.is_dir() else [q]
    findings = [f for x in files for f in scan_code(read_code(x), str(x))]
    print(f"## Look-ahead scan: {len(files)} files\n")
    if findings:
        print("| where | rule | severity | code | fix |\n|---|---|---|---|---|")
        for f in findings:
            print(f"| {f['file']}:{f['line']} | {f['rule']} | {f['severity']} | `{f['code'][:70]}` | {f['fix']} |")
    n = sum(f["severity"] in ("leak", "check") for f in findings)
    print(f"\n{n} findings to fix or justify ({sum(f['severity'] == 'leak' for f in findings)} leak, "
          f"{sum(f['severity'] == 'check' for f in findings)} check); "
          f"{sum(f['severity'] == 'label' for f in findings)} labels built from the future (fine as targets).")
    if a.json:
        Path(a.json).write_text(json.dumps(findings, indent=2))
    return 1 if n else 0


if __name__ == "__main__":
    sys.exit(main())
