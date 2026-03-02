from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Optional


@dataclass(frozen=True)
class OptionLeg:
    option_type: str  # "CE" or "PE"
    strike: float
    ltp: Optional[float]
    delta: Optional[float]
    gamma: Optional[float]
    theta: Optional[float]
    vega: Optional[float]
    oi: Optional[float]
    vol: Optional[float]


@dataclass(frozen=True)
class OptionChainSnapshot:
    asset: str
    expiry: str
    exchange: str
    atm: Optional[float]
    current_price: Optional[float]
    calls: list[OptionLeg]
    puts: list[OptionLeg]


def _get_attr(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _to_float(value: Any) -> Optional[float]:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _first_float(item: Any, names: list[str]) -> Optional[float]:
    for name in names:
        value = _to_float(_get_attr(item, name))
        if value is not None:
            return value
    return None


def _iter_legs(items: Iterable[Any], option_type: str) -> list[OptionLeg]:
    legs: list[OptionLeg] = []
    for item in items or []:
        strike = _to_float(_get_attr(item, "strike_price"))
        if strike is None:
            continue
        ltp = _to_float(_get_attr(item, "last_traded_price"))
        delta = _to_float(_get_attr(item, "delta"))
        gamma = _to_float(_get_attr(item, "gamma"))
        theta = _to_float(_get_attr(item, "theta"))
        vega = _to_float(_get_attr(item, "vega"))
        oi = _to_float(_get_attr(item, "open_interest"))
        vol = _first_float(
            item,
            [
                "volume",
                "vol",
                "traded_volume",
                "total_traded_volume",
                "last_traded_quantity",
            ],
        )
        legs.append(
            OptionLeg(
                option_type=option_type,
                strike=strike,
                ltp=ltp,
                delta=delta,
                gamma=gamma,
                theta=theta,
                vega=vega,
                oi=oi,
                vol=vol,
            )
        )
    return legs


def parse_option_chain(msg: Any) -> Optional[OptionChainSnapshot]:
    asset = _get_attr(msg, "asset")
    expiry = _get_attr(msg, "expiry")
    exchange = _get_attr(msg, "exchange")

    if not asset or not expiry or not exchange:
        return None

    atm = _to_float(_get_attr(msg, "at_the_money_strike"))
    current_price = _to_float(_get_attr(msg, "current_price"))

    calls = _iter_legs(_get_attr(msg, "ce", []), "CE")
    puts = _iter_legs(_get_attr(msg, "pe", []), "PE")

    return OptionChainSnapshot(
        asset=str(asset),
        expiry=str(expiry),
        exchange=str(exchange),
        atm=atm,
        current_price=current_price,
        calls=calls,
        puts=puts,
    )
