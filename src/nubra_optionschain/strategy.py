from __future__ import annotations

from typing import Iterable, Optional

import numpy as np

from .models import OptionChainSnapshot, OptionLeg

DEFAULT_TARGET_DELTAS = [
    -1.0,
    -0.8,
    -0.6,
    -0.4,
    -0.2,
    0.0,
    0.2,
    0.4,
    0.6,
    0.8,
    1.0,
]


def _best_pair(pairs: Iterable[tuple[float, OptionLeg, OptionLeg]]) -> Optional[tuple[OptionLeg, OptionLeg]]:
    best = None
    best_diff = None
    for diff, call, put in pairs:
        if best_diff is None or diff < best_diff:
            best_diff = diff
            best = (call, put)
    return best


def _center(snapshot: OptionChainSnapshot) -> Optional[float]:
    center = snapshot.atm if snapshot.atm is not None else snapshot.current_price
    if center is not None:
        return center
    strikes = sorted({leg.strike for leg in snapshot.calls + snapshot.puts})
    if not strikes:
        return None
    return strikes[len(strikes) // 2]


def select_straddle(snapshot: OptionChainSnapshot, _target_delta: float) -> Optional[tuple[OptionLeg, OptionLeg]]:
    center = _center(snapshot)
    if center is None:
        return None

    calls_by_strike = {leg.strike: leg for leg in snapshot.calls if leg.delta is not None}
    puts_by_strike = {leg.strike: leg for leg in snapshot.puts if leg.delta is not None}

    if not calls_by_strike or not puts_by_strike:
        return None

    strikes = sorted(set(calls_by_strike.keys()) & set(puts_by_strike.keys()))
    if not strikes:
        return None

    nearest = min(strikes, key=lambda s: abs(s - center))
    return calls_by_strike[nearest], puts_by_strike[nearest]


def select_strangle(snapshot: OptionChainSnapshot, target_delta: float) -> Optional[tuple[OptionLeg, OptionLeg]]:
    center = _center(snapshot)
    if center is None:
        return None

    calls = [leg for leg in snapshot.calls if leg.delta is not None and leg.strike > center]
    puts = [leg for leg in snapshot.puts if leg.delta is not None and leg.strike < center]

    if not calls or not puts:
        return None

    # Normalize to expected signs: calls positive, puts negative.
    call_deltas = np.abs(np.array([c.delta for c in calls], dtype=float))
    put_deltas = -np.abs(np.array([p.delta for p in puts], dtype=float))
    # net_delta = -(+call_delta) - (-put_delta)
    totals = -call_deltas[:, None] - put_deltas[None, :]
    diffs = np.abs(totals - target_delta)
    idx = np.unravel_index(np.argmin(diffs), diffs.shape)
    return calls[int(idx[0])], puts[int(idx[1])]


def select_iron_butterfly(snapshot: OptionChainSnapshot, target_delta: float) -> list[tuple[OptionLeg, OptionLeg]]:
    # Short ATM straddle + long OTM call/put wings.
    atm_pair = select_straddle(snapshot, 0.0)
    if not atm_pair:
        return []
    atm_call, atm_put = atm_pair
    atm_strike = atm_call.strike

    otm_calls = [leg for leg in snapshot.calls if leg.delta is not None and leg.strike > atm_strike]
    otm_puts = [leg for leg in snapshot.puts if leg.delta is not None and leg.strike < atm_strike]
    if not otm_calls or not otm_puts:
        return []

    # Normalize to expected signed deltas: CE positive, PE negative.
    atm_call_delta = abs(float(atm_call.delta)) if atm_call.delta is not None else 0.0
    atm_put_delta = -abs(float(atm_put.delta)) if atm_put.delta is not None else 0.0
    call_deltas = np.abs(np.array([c.delta for c in otm_calls], dtype=float))
    put_deltas = -np.abs(np.array([p.delta for p in otm_puts], dtype=float))

    # Strategy delta:
    # short ATM call + short ATM put + long OTM call + long OTM put
    totals = (-atm_call_delta - atm_put_delta) + (call_deltas[:, None] + put_deltas[None, :])
    diffs = np.abs(totals - target_delta)
    idx = np.unravel_index(np.argmin(diffs), diffs.shape)
    otm_call = otm_calls[int(idx[0])]
    otm_put = otm_puts[int(idx[1])]
    return [(atm_call, atm_put), (otm_call, otm_put)]


def select_iron_condor(snapshot: OptionChainSnapshot, target_delta: float) -> list[tuple[OptionLeg, OptionLeg]]:
    # Short OTM strangle + long further OTM wings.
    center = _center(snapshot)
    if center is None:
        return []

    short_calls = sorted(
        [leg for leg in snapshot.calls if leg.delta is not None and leg.strike > center],
        key=lambda leg: leg.strike,
    )
    short_puts = sorted(
        [leg for leg in snapshot.puts if leg.delta is not None and leg.strike < center],
        key=lambda leg: leg.strike,
        reverse=True,
    )
    if not short_calls or not short_puts:
        return []

    best_combo: Optional[tuple[float, OptionLeg, OptionLeg, OptionLeg, OptionLeg]] = None
    for short_call in short_calls:
        long_calls = [leg for leg in snapshot.calls if leg.delta is not None and leg.strike > short_call.strike]
        if not long_calls:
            continue
        short_call_delta = abs(float(short_call.delta))
        long_call_deltas = np.abs(np.array([leg.delta for leg in long_calls], dtype=float))

        for short_put in short_puts:
            long_puts = [leg for leg in snapshot.puts if leg.delta is not None and leg.strike < short_put.strike]
            if not long_puts:
                continue
            short_put_delta = -abs(float(short_put.delta))
            long_put_deltas = -np.abs(np.array([leg.delta for leg in long_puts], dtype=float))

            # short OTM CE + short OTM PE + long further OTM CE + long further OTM PE
            totals = (-short_call_delta - short_put_delta) + (
                long_call_deltas[:, None] + long_put_deltas[None, :]
            )
            diffs = np.abs(totals - target_delta)
            idx = np.unravel_index(np.argmin(diffs), diffs.shape)
            diff = float(diffs[idx])
            long_call = long_calls[int(idx[0])]
            long_put = long_puts[int(idx[1])]
            if best_combo is None or diff < best_combo[0]:
                best_combo = (diff, short_call, short_put, long_call, long_put)

    if best_combo is None:
        return []

    _, short_call, short_put, long_call, long_put = best_combo
    return [(short_call, short_put), (long_call, long_put)]


def select_pairs(
    snapshot: OptionChainSnapshot,
    strategy: str,
    target_delta: float,
    tolerance: float = 0.05,
) -> list[tuple[OptionLeg, OptionLeg]]:
    if strategy == "straddle":
        pair = select_straddle(snapshot, target_delta)
        return [pair] if pair else []
    if strategy == "iron_butterfly":
        return select_iron_butterfly(snapshot, target_delta)
    if strategy == "iron_condor":
        return select_iron_condor(snapshot, target_delta)

    if strategy != "strangle":
        return []

    # Strangle: OTM call + OTM put. If target is 0, return all pairs within tolerance.
    center = _center(snapshot)
    if center is None:
        return []

    # Include ATM and move outward OTM on each side.
    calls = sorted(
        [leg for leg in snapshot.calls if leg.delta is not None and leg.strike >= center],
        key=lambda leg: leg.strike,
    )
    puts = sorted(
        [leg for leg in snapshot.puts if leg.delta is not None and leg.strike <= center],
        key=lambda leg: leg.strike,
        reverse=True,
    )

    if not calls or not puts:
        return []

    # Greedy pairing rule:
    # 1) Iterate calls ATM -> OTM.
    # 2) For each call, scan puts ATM -> OTM and pick the first matching put.
    # 3) Once paired, neither leg is reused.
    used_put_indices: set[int] = set()
    pairs: list[tuple[OptionLeg, OptionLeg]] = []
    for call in calls:
        call_delta = abs(float(call.delta))
        for j, put in enumerate(puts):
            if j in used_put_indices:
                continue
            put_delta = -abs(float(put.delta))
            net_delta = -call_delta - put_delta
            if abs(net_delta - target_delta) <= tolerance:
                pairs.append((call, put))
                used_put_indices.add(j)
                break
    return pairs


def select_legs(
    snapshot: OptionChainSnapshot,
    strategy: str,
    target_delta: float,
) -> Optional[tuple[OptionLeg, OptionLeg]]:
    if strategy == "straddle":
        return select_straddle(snapshot, target_delta)
    if strategy == "strangle":
        return select_strangle(snapshot, target_delta)
    if strategy == "iron_butterfly":
        pair = select_iron_butterfly(snapshot, target_delta)
        return pair[0] if pair else None
    if strategy == "iron_condor":
        pair = select_iron_condor(snapshot, target_delta)
        return pair[0] if pair else None
    return None
