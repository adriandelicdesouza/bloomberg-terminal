import datetime as dt
import lzma

import numpy as np
from forex.fxdata import dukascopy as dk
from forex.fxdata import store


def test_zero_volume_padding_is_dropped(tmp_path, monkeypatch):
    monkeypatch.setattr(dk, "RAW", tmp_path / "raw")
    monkeypatch.setattr(store, "M15", tmp_path / "m15")
    d = dt.date(2026, 11, 1)
    rec = np.zeros(1440, dtype=dk.DTYPE)
    rec["t"] = np.arange(1440) * 60
    rec["o"] = rec["c"] = rec["l"] = rec["h"] = 108000
    live = slice(22 * 60, 24 * 60)  # market opens 22:00 UTC
    rec["v"][live] = 10.0
    rec["h"][live] = 108010
    p = dk.raw_path(d)
    p.parent.mkdir(parents=True)
    p.write_bytes(lzma.compress(rec.tobytes()))
    info = store.build_month(2026, 11)
    df = store.load_m15()
    assert info["m15_bars"] == len(df) == 8  # only 22:00-24:00
    assert df.index.min().hour == 22 and (df["volume"] > 0).all()
