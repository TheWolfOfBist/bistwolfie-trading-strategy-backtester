"""Compact, lossless binary format for 1-minute bars, so the browser can download 12 years of EURUSD.

Prices are stored on a grid of 1/10 pip (EURUSD 0.00001, gold $0.01, Nasdaq 0.1 point) as small integer differences:
  dt      minutes since the previous bar          (first = 0, start time in header)
  gap     open  - previous close
  body    close - open
  up      high  - max(open, close)
  dn      min(open, close) - low
Each column is int16/uint16 when it fits, otherwise int32. The file is gzip-compressed.
"""
from __future__ import annotations

import gzip
import json
import struct

import numpy as np
import pandas as pd

MAGIC = b"OHLCM1v1"
SCALE = 100_000


def encode(m1: pd.DataFrame, scale: int = SCALE, max_err: float | None = None) -> bytes:
    """`scale` = grid steps per price unit. Prices off the grid are rounded if within `max_err` (default: exact)."""
    p = {k: np.rint(m1[k].to_numpy(float) * scale).astype(np.int64) for k in ("open", "high", "low", "close")}
    err = max(np.abs(p[k] / scale - m1[k].to_numpy(float)).max() for k in p)
    if err > (max_err if max_err is not None else 0.01 / scale):
        raise ValueError(f"prices are not on a 1/{scale} grid (max error {err:g})")
    o, h, l, c = p["open"], p["high"], p["low"], p["close"]
    minutes = (m1.index.tz_convert("UTC").as_unit("ns").asi8 // 60_000_000_000).astype(np.int64)
    cols = {
        "dt": np.diff(minutes, prepend=minutes[0]),
        "gap": o - np.concatenate([[o[0]], c[:-1]]),
        "body": c - o,
        "up": h - np.maximum(o, c),
        "dn": np.minimum(o, c) - l,
    }
    header = {"n": len(m1), "t0": int(minutes[0]), "base": int(o[0]), "scale": int(scale), "cols": []}
    blobs = []
    for name, arr in cols.items():
        lo, hi = arr.min(), arr.max()
        if lo >= 0 and hi <= 65535:
            dtype = "<u2"
        elif lo >= -32768 and hi <= 32767:
            dtype = "<i2"
        else:
            dtype = "<i4"
        header["cols"].append([name, dtype])
        blobs.append(arr.astype(dtype).tobytes())
    hj = json.dumps(header).encode()
    return gzip.compress(MAGIC + struct.pack("<I", len(hj)) + hj + b"".join(blobs), compresslevel=9)


def decode(buf: bytes, tz="America/New_York") -> pd.DataFrame:
    if buf[:2] == b"\x1f\x8b":
        buf = gzip.decompress(buf)
    if buf[:8] != MAGIC:
        raise ValueError("not an OHLC M1 file")
    (hlen,) = struct.unpack("<I", buf[8:12])
    header = json.loads(buf[12:12 + hlen])
    n, pos, cols = header["n"], 12 + hlen, {}
    for name, dtype in header["cols"]:
        dt = np.dtype(dtype)
        cols[name] = np.frombuffer(buf, dtype=dt, count=n, offset=pos).astype(np.int64)
        pos += n * dt.itemsize
    c = header["base"] + np.cumsum(cols["gap"] + cols["body"])
    o = c - cols["body"]
    h = np.maximum(o, c) + cols["up"]
    l = np.minimum(o, c) - cols["dn"]
    minutes = header["t0"] + np.cumsum(cols["dt"])
    SCALE_ = header.get("scale", SCALE)
    idx = pd.to_datetime(minutes * 60, unit="s", utc=True).tz_convert(tz)
    return pd.DataFrame({"open": o / SCALE_, "high": h / SCALE_, "low": l / SCALE_, "close": c / SCALE_}, index=idx)
