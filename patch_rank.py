#!/usr/bin/env python3
"""Two changes only.
1) Quiet fade does not enter when the index is 3/3 the other way.
2) Pullback looks at the closest coin to the 1h average first.
Entry rules, risk, and the quiet band are unchanged.
"""
import os
import shutil
import py_compile

TARGET = "main.py"
BACKUP = "main.py.bak_rank"

RANK = '''
_pullback_rank_cache = {"ts": None, "key": "", "rows": []}


def _pullback_chase_skip(agreed: str, chg: float) -> bool:
    if agreed == "BUY" and (chg >= 18.0 or chg <= -8.0):
        return True
    if agreed == "SELL" and (chg <= -18.0 or chg >= 8.0):
        return True
    return False


async def rank_pullback_rows(liquid, agreed: str):
    """Same liquid list. Drop the extended names, then the closest to the 1h average goes first."""
    global _pullback_rank_cache
    ts = _pullback_rank_cache.get("ts")
    fresh = (
        ts is not None
        and _pullback_rank_cache.get("key") == agreed
        and (now_utc() - ts).total_seconds() < 180
        and _pullback_rank_cache.get("rows")
    )
    if fresh:
        rows = list(_pullback_rank_cache["rows"])
    else:
        ranked = []
        for qv, sym, chg in liquid:
            if _pullback_chase_skip(agreed, float(chg)):
                continue
            try:
                k1 = await get_futures_klines_cached(symbol=sym, interval="1h", limit=40, closed_only=True)
            except Exception:
                continue
            if not k1 or len(k1) < 22:
                continue
            c1 = np.array([float(x[4]) for x in k1], dtype=float)
            ema1 = float(talib.EMA(c1, 21)[-1])
            px = float(c1[-1])
            if px <= 0 or ema1 <= 0:
                continue
            if agreed == "BUY" and px <= ema1:
                continue
            if agreed == "SELL" and px >= ema1:
                continue
            ranked.append((abs(px - ema1) / px, qv, sym, chg))
        ranked.sort(key=lambda item: item[0])
        rows = [(qv, sym, chg) for _, qv, sym, chg in ranked]
        _pullback_rank_cache = {"ts": now_utc(), "key": agreed, "rows": list(rows)}
        near = rows[0][1] if rows else "-"
        logger.info(f"📡 Pullback rank | side={agreed} kept={len(rows)} closest={near}")
    armed_names = list(_body_arm.keys())
    if not armed_names:
        return rows
    front, rest, seen = [], [], set()
    for row in rows:
        if row[1] in armed_names:
            front.append(row)
            seen.add(row[1])
        else:
            rest.append(row)
    for name in armed_names:
        if name not in seen:
            info = _body_arm.get(name) or {}
            front.append((0.0, name, float(info.get("chg") or 0.0)))
    return front + rest


'''

FADE_OLD = '''                if signal.get("quiet_fade") and not ok_idx:
                    strategy.logger.info(f"📉 Quiet fade index {symbol} | {why_idx}")
                    why_idx = f"fade {why_idx}"
'''

FADE_NEW = '''                if signal.get("quiet_fade") and not ok_idx:
                    _fd = str((idx_now or {}).get("direction") or "").upper()
                    _fa = int((idx_now or {}).get("agree") or 0)
                    _fs = str(signal.get("side") or "").upper()
                    if _fa >= 3 and (
                        (_fs == "SELL" and _fd == "BULL") or (_fs == "BUY" and _fd == "BEAR")
                    ):
                        strategy.logger.info(f"🚫 FADE BLOCK {symbol} | index {_fd} {_fa}/3 vs {_fs}")
                        release_pending_claim(symbol, claimed)
                        return False
                    strategy.logger.info(f"📉 Quiet fade index {symbol} | {why_idx}")
                    why_idx = f"fade {why_idx}"
'''

ROWS_OLD = '''        checked = 0
        scan_rows = list(liquid)
        armed_names = list(_body_arm.keys())
        if armed_names:
            front, rest, seen = [], [], set()
            for row in scan_rows:
                if row[1] in armed_names:
                    front.append(row)
                    seen.add(row[1])
                else:
                    rest.append(row)
            for name in armed_names:
                if name not in seen:
                    info = _body_arm.get(name) or {}
                    front.append((0.0, name, float(info.get("chg") or 0.0)))
            scan_rows = front + rest
        for _, sym, chg in scan_rows:
'''

ROWS_NEW = '''        checked = 0
        scan_rows = await rank_pullback_rows(liquid, agreed)
        for _, sym, chg in scan_rows:
'''


def fail(msg):
    shutil.copy2(BACKUP, TARGET)
    print(msg)
    print(f"restored from {BACKUP} — bot file was not changed")


def put(text, old, new, label):
    n = text.count(old)
    if n != 1:
        raise RuntimeError(f"{label} count={n}")
    return text.replace(old, new, 1)


def main():
    if not os.path.exists(TARGET):
        print(f"STOPPED missing {TARGET}")
        return
    shutil.copy2(TARGET, BACKUP)
    text = open(TARGET, encoding="utf-8").read().replace("\r\n", "\n").replace("\r", "\n")
    if "def rank_pullback_rows" in text or "FADE BLOCK" in text:
        fail("STOPPED rank patch is already in this file")
        return
    try:
        text = put(text, "async def select_momentum_signals()", RANK + "async def select_momentum_signals()", "fn")
        text = put(text, ROWS_OLD, ROWS_NEW, "rows")
        text = put(text, FADE_OLD, FADE_NEW, "fade")
    except RuntimeError as e:
        fail(f"STOPPED {e}")
        return
    open(TARGET, "w", encoding="utf-8").write(text)
    try:
        py_compile.compile(TARGET, doraise=True)
    except Exception as e:
        fail(f"STOPPED compile: {e}")
        return
    print("DONE pieces=3")
    print(f"backup={BACKUP}")


if __name__ == "__main__":
    main()
