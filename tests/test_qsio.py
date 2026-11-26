"""Known answers for the shared data layer, tools/shared/qsio.py (copied into every skill)."""
import argparse

import pandas as pd
import pytest

import qsio

T0 = pd.Timestamp("2025-05-01 00:00", tz="UTC")


@pytest.mark.parametrize("scale", [1, 1_000, 1_000_000, 1_000_000_000])
def test_epoch_numbers_get_their_unit_from_their_magnitude(tmp_path, scale, capsys):
    # Binance's aggTrades `T` is milliseconds; pd.to_datetime would read it as nanoseconds (1970).
    sec = int(T0.timestamp())
    f = tmp_path / "t.csv"
    pd.DataFrame({"time": [sec * scale, (sec + 300) * scale], "x": [1.0, 2.0]}).to_csv(f, index=False)
    df = qsio.load_table(f)
    assert df["time"].iloc[0] == T0 and df["time"].iloc[1] == T0 + pd.Timedelta("5min")
    assert "epoch" in capsys.readouterr().err


def test_unparseable_or_missing_time_is_an_error_not_a_nat(tmp_path):
    f = tmp_path / "t.csv"
    f.write_text("time,x\n2025-05-01 00:00,1\n,2\n2025-05-01 00:10,3\n")
    with pytest.raises(ValueError, match="1 empty or unparseable value"):
        qsio.load_table(f)


def test_unsorted_and_duplicated_time_are_errors(tmp_path):
    f = tmp_path / "t.csv"
    f.write_text("time,x\n2025-05-01 00:05,1\n2025-05-01 00:00,2\n")
    with pytest.raises(ValueError, match="not sorted"):
        qsio.load_table(f)
    f.write_text("time,x\n2025-05-01 00:00,1\n2025-05-01 00:00,2\n")
    with pytest.raises(ValueError, match="1 duplicated"):
        qsio.load_table(f)


def test_a_parquet_time_index_comes_back_as_the_time_column(tmp_path):
    f = tmp_path / "t.parquet"
    idx = pd.date_range(T0, periods=3, freq="5min", name="time")
    pd.DataFrame({"x": pd.Series([1, 2, 3], dtype="float32").to_numpy()}, index=idx).to_parquet(f)
    df = qsio.load_table(f)
    assert list(df.columns) == ["time", "x"] and df["x"].dtype == "float64"
    assert df["time"].iloc[-1] == T0 + pd.Timedelta("10min")


def test_compressed_csv_and_tsv_load(tmp_path):
    frame = pd.DataFrame({"time": ["2025-05-01 00:00", "2025-05-01 00:05"], "x": [1.0, 2.0]})
    gz = tmp_path / "t.csv.gz"
    frame.to_csv(gz, index=False)
    tsv = tmp_path / "t.tsv"
    frame.to_csv(tsv, index=False, sep="\t")
    for f in (gz, tsv):
        assert qsio.load_table(f)["x"].sum() == 3.0
    other = tmp_path / "t.json"
    other.write_text("{}")
    with pytest.raises(ValueError, match="expected .parquet or .csv"):
        qsio.load_table(other)


def test_periods_per_year():
    assert qsio.periods_per_year("5m") == 105_120
    assert qsio.periods_per_year("1d") == 365 and qsio.periods_per_year("1d", "equity") == 252
    assert qsio.periods_per_year(300) == 105_120
    assert qsio.periods_per_year("1w", "equity") == 52
    with pytest.raises(ValueError, match="unknown interval"):
        qsio.periods_per_year("5min")
    with pytest.raises(ValueError, match="positive"):
        qsio.periods_per_year(0)


def test_add_known_at_is_the_bar_close_for_left_labels():
    df = pd.DataFrame({"time": [T0]})
    assert qsio.add_known_at(df, "5m")["known_at"].iloc[0] == T0 + pd.Timedelta("5min")
    assert qsio.add_known_at(df, "5m", label="right")["known_at"].iloc[0] == T0
    with pytest.raises(ValueError, match="label"):
        qsio.add_known_at(df, "5m", label="center")


def test_input_and_the_aperiodic_source_are_exclusive():
    ap = argparse.ArgumentParser()
    qsio.add_source_args(ap, "ohlcv")
    with pytest.raises(SystemExit, match="not both"):
        qsio.load_from_args(ap.parse_args(["--input", "x.csv", "--source", "aperiodic"]))
    with pytest.raises(SystemExit, match="--input"):
        qsio.load_from_args(ap.parse_args([]))


def test_a_bad_input_file_is_a_message_from_the_cli_not_a_traceback(tmp_path):
    ap = argparse.ArgumentParser()
    qsio.add_source_args(ap)
    with pytest.raises(SystemExit, match="does not exist"):
        qsio.load_from_args(ap.parse_args(["--input", str(tmp_path / "missing.csv")]))


def test_a_long_table_is_checked_per_key(tmp_path):
    f = tmp_path / "long.csv"
    f.write_text("time,asset,ret\n2025-05-01,A,0.1\n2025-05-01,B,0.2\n2025-05-02,A,0.3\n2025-05-02,B,0.4\n")
    with pytest.raises(ValueError, match="duplicated 'time'"):
        qsio.load_table(f)
    assert len(qsio.load_table(f, keys=("asset",))) == 4
    f.write_text("time,asset,ret\n2025-05-01,A,0.1\n2025-05-01,A,0.2\n")
    with pytest.raises(ValueError, match=r"1 duplicated \(time, asset\) rows"):
        qsio.load_table(f, keys=("asset",))
    f.write_text("time,asset,ret\n2025-05-02,A,0.1\n2025-05-01,A,0.2\n")
    with pytest.raises(ValueError, match="within each asset"):
        qsio.load_table(f, keys=("asset",))
