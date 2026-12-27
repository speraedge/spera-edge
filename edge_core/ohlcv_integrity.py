"""Conservative OHLCV quality gate. No price repair or ranking modification."""
import pandas as pd
import numpy as np

VERIFIED_SPECIAL_SESSIONS = {
    '2026-02-01': 'https://nsearchives.nseindia.com/content/circulars/CMTR72349.pdf',
    '2026-11-08': 'NSE 2026 Muhurat Trading special session',
}

# NSE Capital Market (Equities) holidays for 2026, from circular
# NSE/CMTR/71775 (12-Dec-2025). The 15-Jan Maharashtra election closure is
# additionally listed on NSE's official exchange-communication holiday page.
NSE_EQUITY_HOLIDAYS = {
    '2026-01-15', '2026-01-26', '2026-03-03', '2026-03-26',
    '2026-03-31', '2026-04-03', '2026-04-14', '2026-05-01',
    '2026-05-28', '2026-06-26', '2026-09-14', '2026-10-02',
    '2026-10-20', '2026-11-10', '2026-11-24', '2026-12-25',
    # 2027 NSE Capital Market holidays: circular NSE/CMTR/78111 (22-Dec-2026).
    '2027-01-26', '2027-03-10', '2027-03-22', '2027-03-26',
    '2027-04-14', '2027-04-15', '2027-04-19', '2027-05-17',
    '2027-06-16', '2027-10-29',
}
NSE_HOLIDAY_SOURCE = (
    'https://nsearchives.nseindia.com/content/circulars/CMTR71775.pdf'
)
NSE_HOLIDAY_SOURCE_2027 = (
    'https://nsearchives.nseindia.com/content/circulars/CMTR78111.pdf'
)


def snapshot_is_fresh(last_session, now):
    """Require the latest completed NSE session, skipping official holidays."""
    current = pd.Timestamp(now)
    if current.tzinfo is None or pd.isna(current):
        raise ValueError('Timezone-aware current time required')
    current = current.tz_convert('Asia/Kolkata')
    expected = current.normalize().tz_localize(None)
    if current.hour < 16:
        expected -= pd.Timedelta(days=1)
    while (
        expected.dayofweek >= 5
        and str(expected.date()) not in VERIFIED_SPECIAL_SESSIONS
    ) or str(expected.date()) in NSE_EQUITY_HOLIDAYS:
        expected -= pd.Timedelta(days=1)
    return pd.Timestamp(last_session).date() == expected.date()


def audit_ohlcv(close, high, low, volume, *, expected_last_session=None):
    """Fail closed on invalid observed candles and mismatched time series.

    Missing values are reported separately because listing dates and suspended
    securities can produce genuine gaps. The caller decides coverage policy.
    """
    frames = {"close": close, "high": high, "low": low, "volume": volume}
    if any(not isinstance(df, pd.DataFrame) or df.empty for df in frames.values()):
        raise ValueError("All four OHLCV frames must be nonempty DataFrames")
    reference = close
    if reference.index.has_duplicates or reference.columns.has_duplicates:
        raise ValueError("Duplicate OHLCV dates or symbols")
    if not reference.index.is_monotonic_increasing:
        raise ValueError("OHLCV sessions must be chronological")
    sessions = pd.to_datetime(reference.index, errors="coerce")
    if sessions.isna().any() or sessions.has_duplicates:
        raise ValueError("Invalid or duplicate session dates")
    special = [str(session.date()) for session in sessions if session.dayofweek >= 5]
    unverified = [session for session in special if session not in VERIFIED_SPECIAL_SESSIONS]
    if unverified:
        raise ValueError("Unverified weekend trading session(s) in daily OHLCV: " + ", ".join(unverified))
    if expected_last_session is not None:
        expected = pd.Timestamp(expected_last_session).date()
        if sessions[-1].date() != expected:
            raise ValueError("Last OHLCV session differs from metadata")
    for name, frame in frames.items():
        if not frame.index.equals(reference.index) or not frame.columns.equals(reference.columns):
            raise ValueError("Misaligned OHLCV: " + name)
        if any(not isinstance(symbol, str) or not symbol.strip() for symbol in frame.columns):
            raise ValueError("Invalid OHLCV symbol")
    numbers = {name: frame.apply(pd.to_numeric, errors="coerce") for name, frame in frames.items()}
    for name, frame in frames.items():
        bad = frame.notna() & numbers[name].isna()
        if bad.to_numpy().any():
            raise ValueError("Non-numeric observed OHLCV: " + name)
    for name, frame in numbers.items():
        if frame.notna().to_numpy().any() and not np.isfinite(frame.to_numpy(dtype=float)[frame.notna().to_numpy()]).all():
            raise ValueError("Non-finite observed OHLCV: " + name)
    observed = numbers["close"].notna() & numbers["high"].notna() & numbers["low"].notna() & numbers["volume"].notna()
    partial = sum(frame.notna() for frame in numbers.values())
    if ((partial > 0) & (partial < 4)).to_numpy().any():
        raise ValueError("Partially populated OHLCV candle")
    c, h, l, v = (numbers[name] for name in ("close", "high", "low", "volume"))
    invalid = observed & ((c <= 0) | (h <= 0) | (l <= 0) | (v < 0) |
                          (h < l) | (h < c) | (l > c))
    if invalid.to_numpy().any():
        raise ValueError("Invalid price, volume or candle high/low bounds")
    return {"sessions": len(reference), "symbols": len(reference.columns),
            "verified_special_sessions": special,
            "observed_candles": int(observed.to_numpy().sum()),
            "missing_candles": int((~observed).to_numpy().sum()),
            "first_session": str(sessions[0].date()),
            "last_session": str(sessions[-1].date()),
            "certified": False,
            "limitations": ["No independent corporate-action adjustment verification",
                            "No historical point-in-time membership verification",
                            "Missing candle coverage needs independent policy"]}
