from __future__ import annotations

from datetime import datetime
import math
from queue import Queue
from typing import Any, Optional

from dash import Dash, Input, Output, State, ctx, dash_table, dcc, html

from .models import OptionChainSnapshot, OptionLeg, parse_option_chain
from .strategy import DEFAULT_TARGET_DELTAS, select_pairs


class OptionChainDashboard:
    def __init__(
        self,
        updates: Queue,
        symbols: list[str],
        strategies: Optional[list[str]] = None,
        target_deltas: Optional[list[float]] = None,
        max_levels: int = 10,
        refresh_ms: int = 500,
        host: str = "127.0.0.1",
        port: int = 8050,
    ) -> None:
        self._updates = updates
        self._symbols = symbols
        self._strategies = strategies or ["straddle", "strangle", "iron_butterfly", "iron_condor"]
        self._target_deltas = target_deltas or DEFAULT_TARGET_DELTAS
        self._max_levels = max_levels
        self._refresh_ms = refresh_ms
        self._host = host
        self._port = port

        self._latest: dict[str, OptionChainSnapshot] = {}

        self._strategy_colors = {
            "straddle": "#FF6F00",
            "strangle": "#1E88E5",
        }

        self._build_app()

    def _pair_color(self, idx: int) -> str:
        # Use golden-angle hue steps to minimize near repeats for many pairs.
        hue = int((idx * 137.508) % 360)
        sat = 62 + (idx % 3) * 6
        light = 84 - (idx % 2) * 4
        return f"hsl({hue}, {sat}%, {light}%)"

    def _build_app(self) -> None:
        self._app = Dash(__name__)

        delta_options = [
            {"label": f"{d:.2f}", "value": float(d)} for d in self._target_deltas
        ]
        default_target_delta = 0.0 if any(abs(float(d)) < 1e-9 for d in self._target_deltas) else float(self._target_deltas[0]) if self._target_deltas else 0.0

        self._app.layout = html.Div(
            style={
                "fontFamily": '"IBM Plex Sans", "Segoe UI", "Tahoma", sans-serif',
                "minHeight": "100vh",
                "padding": "18px",
                "background": "linear-gradient(145deg, #f5f7fb 0%, #eef3ff 100%)",
                "color": "#0F172A",
            },
            children=[
                html.Div(
                    style={
                        "maxWidth": "1500px",
                        "margin": "0 auto",
                    },
                    children=[
                        html.Div(
                            style={
                                "padding": "14px 16px",
                                "border": "1px solid #DDE6F3",
                                "borderRadius": "14px",
                                "backgroundColor": "#FFFFFF",
                                "boxShadow": "0 10px 24px rgba(15, 23, 42, 0.06)",
                                "marginBottom": "14px",
                            },
                            children=[
                                html.Div(
                                    "Nubra Options Strategy Monitor",
                                    style={"fontSize": "20px", "fontWeight": "700", "letterSpacing": "0.2px"},
                                ),
                                html.Div(
                                    id="chain-title",
                                    children="Waiting for data...",
                                    style={"marginTop": "4px", "fontSize": "14px", "color": "#334155"},
                                ),
                            ],
                        ),
                        html.Div(
                            style={
                                "padding": "14px",
                                "border": "1px solid #DDE6F3",
                                "borderRadius": "14px",
                                "backgroundColor": "#FFFFFF",
                                "boxShadow": "0 10px 24px rgba(15, 23, 42, 0.06)",
                                "marginBottom": "14px",
                            },
                            children=[
                                html.Div(
                                    style={
                                        "display": "flex",
                                        "flexWrap": "wrap",
                                        "gap": "10px",
                                        "marginBottom": "10px",
                                    },
                                    children=[
                                        html.Div(
                                            style={"minWidth": "230px", "flex": "1 1 230px"},
                                            children=[
                                                html.Div("Asset", style={"fontSize": "12px", "fontWeight": "700", "color": "#475569", "marginBottom": "4px"}),
                                                dcc.Dropdown(
                                                    id="symbol-dropdown",
                                                    options=[{"label": s, "value": s} for s in self._symbols],
                                                    value=self._symbols[0] if self._symbols else None,
                                                    clearable=False,
                                                ),
                                            ],
                                        ),
                                        html.Div(
                                            style={"minWidth": "220px", "flex": "1 1 220px"},
                                            children=[
                                                html.Div("Strategy", style={"fontSize": "12px", "fontWeight": "700", "color": "#475569", "marginBottom": "4px"}),
                                                dcc.Dropdown(
                                                    id="strategy-dropdown",
                                                    options=[{"label": s, "value": s} for s in self._strategies],
                                                    value=self._strategies[0],
                                                    clearable=False,
                                                ),
                                            ],
                                        ),
                                        html.Div(
                                            style={"minWidth": "170px", "flex": "1 1 170px"},
                                            children=[
                                                html.Div("Target Delta", style={"fontSize": "12px", "fontWeight": "700", "color": "#475569", "marginBottom": "4px"}),
                                                dcc.Dropdown(
                                                    id="delta-dropdown",
                                                    options=delta_options,
                                                    value=default_target_delta,
                                                    clearable=False,
                                                ),
                                            ],
                                        ),
                                        html.Div(
                                            style={"minWidth": "190px", "flex": "1 1 190px"},
                                            children=[
                                                html.Div("Strategy #", style={"fontSize": "12px", "fontWeight": "700", "color": "#475569", "marginBottom": "4px"}),
                                                dcc.Input(
                                                    id="track-pair-number",
                                                    type="number",
                                                    min=1,
                                                    step=1,
                                                    placeholder="Optional",
                                                    style={
                                                        "width": "100%",
                                                        "height": "38px",
                                                        "borderRadius": "8px",
                                                        "border": "1px solid #CBD5E1",
                                                        "padding": "0 10px",
                                                        "boxSizing": "border-box",
                                                    },
                                                ),
                                            ],
                                        ),
                                    ],
                                ),
                                html.Div(
                                    style={"display": "flex", "flexWrap": "wrap", "gap": "10px"},
                                    children=[
                                        html.Button(
                                            "Track Current Strategy Legs",
                                            id="track-legs-btn",
                                            n_clicks=0,
                                            style={
                                                "height": "38px",
                                                "padding": "0 14px",
                                                "borderRadius": "8px",
                                                "border": "1px solid #1D4ED8",
                                                "backgroundColor": "#2563EB",
                                                "color": "#FFFFFF",
                                                "fontWeight": "600",
                                                "cursor": "pointer",
                                            },
                                        ),
                                        html.Button(
                                            "Clear Tracked Legs",
                                            id="clear-track-btn",
                                            n_clicks=0,
                                            style={
                                                "height": "38px",
                                                "padding": "0 14px",
                                                "borderRadius": "8px",
                                                "border": "1px solid #CBD5E1",
                                                "backgroundColor": "#F8FAFC",
                                                "color": "#0F172A",
                                                "fontWeight": "600",
                                                "cursor": "pointer",
                                            },
                                        ),
                                    ],
                                ),
                            ],
                        ),
                        html.Div(id="tracked-summary", style={"marginBottom": "14px"}),
                        dcc.Store(id="tracked-legs-store", data={}),
                        html.Div(
                            style={
                                "padding": "10px",
                                "border": "1px solid #DDE6F3",
                                "borderRadius": "14px",
                                "backgroundColor": "#FFFFFF",
                                "boxShadow": "0 10px 24px rgba(15, 23, 42, 0.06)",
                            },
                            children=[
                                dash_table.DataTable(
                                    id="chain-table",
                                    columns=[
                                        {"name": "Call Delta", "id": "call_delta"},
                                        {"name": "Call OI (lakh)", "id": "call_oi"},
                                        {"name": "Call Vol (lakh)", "id": "call_vol"},
                                        {"name": "Call LTP", "id": "call_ltp"},
                                        {"name": "Strike", "id": "strike"},
                                        {"name": "Put LTP", "id": "put_ltp"},
                                        {"name": "Put Vol (lakh)", "id": "put_vol"},
                                        {"name": "Put OI (lakh)", "id": "put_oi"},
                                        {"name": "Put Delta", "id": "put_delta"},
                                    ],
                                    data=[],
                                    sort_action="native",
                                    page_action="none",
                                    style_table={"overflowX": "auto", "maxHeight": "70vh"},
                                    style_header={
                                        "fontWeight": "700",
                                        "fontSize": "12px",
                                        "textTransform": "uppercase",
                                        "letterSpacing": "0.4px",
                                        "backgroundColor": "#EAF0FA",
                                        "border": "1px solid #D6E1F0",
                                        "color": "#0F172A",
                                    },
                                    style_cell={
                                        "textAlign": "center",
                                        "padding": "8px 6px",
                                        "border": "1px solid #E2E8F0",
                                        "fontSize": "13px",
                                        "fontFamily": '"IBM Plex Sans", "Segoe UI", "Tahoma", sans-serif',
                                        "minWidth": "88px",
                                        "width": "88px",
                                        "maxWidth": "140px",
                                    },
                                    style_cell_conditional=[
                                        {"if": {"column_id": "strike"}, "fontWeight": "700", "backgroundColor": "#F8FAFC"},
                                        {"if": {"column_id": "call_ltp"}, "fontWeight": "600"},
                                        {"if": {"column_id": "put_ltp"}, "fontWeight": "600"},
                                    ],
                                ),
                            ],
                        ),
                        dcc.Interval(id="interval", interval=self._refresh_ms, n_intervals=0),
                    ],
                )
            ],
        )

        self._app.callback(
            Output("chain-table", "data"),
            Output("chain-table", "style_data_conditional"),
            Output("chain-title", "children"),
            Input("interval", "n_intervals"),
            Input("symbol-dropdown", "value"),
            Input("strategy-dropdown", "value"),
            Input("delta-dropdown", "value"),
        )(self._update_table)

        self._app.callback(
            Output("tracked-legs-store", "data"),
            Input("track-legs-btn", "n_clicks"),
            Input("clear-track-btn", "n_clicks"),
            State("symbol-dropdown", "value"),
            State("strategy-dropdown", "value"),
            State("delta-dropdown", "value"),
            State("track-pair-number", "value"),
            prevent_initial_call=True,
        )(self._update_tracked_legs)

        self._app.callback(
            Output("tracked-summary", "children"),
            Input("interval", "n_intervals"),
            Input("tracked-legs-store", "data"),
        )(self._render_tracked_summary)

    def _symbol_key(self, snapshot: OptionChainSnapshot) -> str:
        return f"{snapshot.asset}:{snapshot.expiry}"

    def _drain_updates(self) -> None:
        while True:
            try:
                msg = self._updates.get_nowait()
            except Exception:
                break
            snapshot = parse_option_chain(msg)
            if snapshot is None:
                continue
            self._latest[self._symbol_key(snapshot)] = snapshot

    def _format_float(self, value: Optional[float], precision: int = 2) -> str:
        if value is None or math.isnan(value):
            return "-"
        return f"{value:.{precision}f}"

    def _format_ltp(self, value: Optional[float]) -> str:
        if value is None or math.isnan(value):
            return "-"
        return f"{value / 100.0:.2f}"

    def _format_strike(self, value: Optional[float]) -> str:
        if value is None or math.isnan(value):
            return "-"
        return f"{int(value / 100.0)}"

    def _format_lakh(self, value: Optional[float], precision: int = 2) -> str:
        if value is None or math.isnan(value):
            return "-"
        return f"{value / 100000.0:.{precision}f}"

    def _circled_number(self, value: int) -> str:
        # Unicode circled digits are available for 1..20.
        if 1 <= value <= 20:
            return chr(9311 + value)
        return f"({value})"

    def _build_chain(
        self,
        snapshot: OptionChainSnapshot,
    ) -> list[tuple[Optional[OptionLeg], float, Optional[OptionLeg]]]:
        calls = sorted(snapshot.calls, key=lambda x: x.strike)
        puts = sorted(snapshot.puts, key=lambda x: x.strike)

        if not calls and not puts:
            return []

        center = snapshot.atm if snapshot.atm is not None else snapshot.current_price
        if center is None:
            strikes = sorted({leg.strike for leg in calls + puts})
            if not strikes:
                return []
            center = strikes[len(strikes) // 2]

        strikes = sorted({leg.strike for leg in calls + puts})
        if not strikes:
            return []

        nearest_idx = min(range(len(strikes)), key=lambda i: abs(strikes[i] - center))
        # Keep a strict fixed display window around center.
        levels = max(0, int(self._max_levels))
        start = max(0, nearest_idx - levels)
        end = min(len(strikes), nearest_idx + levels + 1)
        selected_strikes = strikes[start:end]

        calls_by_strike = {leg.strike: leg for leg in calls}
        puts_by_strike = {leg.strike: leg for leg in puts}

        chain: list[tuple[Optional[OptionLeg], float, Optional[OptionLeg]]] = []
        for strike in selected_strikes:
            chain.append((puts_by_strike.get(strike), strike, calls_by_strike.get(strike)))
        return chain

    def _pair_groups(
        self,
        strategy: str,
        pairs: list[tuple[OptionLeg, OptionLeg]],
    ) -> list[list[tuple[OptionLeg, OptionLeg]]]:
        if not pairs:
            return []
        if strategy in ("iron_butterfly", "iron_condor"):
            return [pairs]
        return [[pair] for pair in pairs]

    def _visible_snapshot(self, snapshot: OptionChainSnapshot) -> tuple[
        list[tuple[Optional[OptionLeg], float, Optional[OptionLeg]]],
        OptionChainSnapshot,
    ]:
        chain = self._build_chain(snapshot)
        visible_strikes = {strike for _, strike, _ in chain}
        visible_snapshot = OptionChainSnapshot(
            asset=snapshot.asset,
            expiry=snapshot.expiry,
            exchange=snapshot.exchange,
            atm=snapshot.atm,
            current_price=snapshot.current_price,
            calls=[leg for leg in snapshot.calls if leg.strike in visible_strikes],
            puts=[leg for leg in snapshot.puts if leg.strike in visible_strikes],
        )
        return chain, visible_snapshot

    def _compute_strategy_greeks(
        self,
        snapshot: OptionChainSnapshot,
        legs: list[dict[str, Any]],
    ) -> dict[str, Optional[float]]:
        call_map = {leg.strike: leg for leg in snapshot.calls}
        put_map = {leg.strike: leg for leg in snapshot.puts}
        totals: dict[str, float] = {"delta": 0.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0, "ltp": 0.0}
        seen_any = {"delta": False, "gamma": False, "theta": False, "vega": False, "ltp": False}

        for leg_spec in legs:
            side = str(leg_spec.get("side", "SELL")).upper()
            position = 1.0 if side == "BUY" else -1.0
            option_type = str(leg_spec.get("option_type"))
            strike = float(leg_spec.get("strike"))
            live_leg = call_map.get(strike) if option_type == "CE" else put_map.get(strike)
            if live_leg is None:
                continue

            if live_leg.delta is not None:
                signed_delta = abs(live_leg.delta) if option_type == "CE" else -abs(live_leg.delta)
                totals["delta"] += position * signed_delta
                seen_any["delta"] = True
            if live_leg.gamma is not None:
                totals["gamma"] += position * float(live_leg.gamma)
                seen_any["gamma"] = True
            if live_leg.theta is not None:
                totals["theta"] += position * float(live_leg.theta)
                seen_any["theta"] = True
            if live_leg.vega is not None:
                totals["vega"] += position * float(live_leg.vega)
                seen_any["vega"] = True
            if live_leg.ltp is not None:
                totals["ltp"] += position * float(live_leg.ltp)
                seen_any["ltp"] = True

        return {
            key: totals[key] if seen_any[key] else None
            for key in ("delta", "gamma", "theta", "vega", "ltp")
        }

    def _metric_text(self, value: Optional[float]) -> str:
        if value is None or math.isnan(value):
            return "-"
        return f"{value:.4f}"

    def _ltp_metric_text(self, value: Optional[float]) -> str:
        if value is None or math.isnan(value):
            return "-"
        return f"{value / 100.0:.2f}"

    def _update_tracked_legs(self, _track_clicks, _clear_clicks, symbol, strategy, target_delta, pair_number):
        trigger = ctx.triggered_id
        if trigger == "clear-track-btn":
            return {}
        if trigger != "track-legs-btn":
            return {}

        self._drain_updates()
        snapshot = self._latest.get(symbol) if symbol else None
        if snapshot is None:
            return {}

        chain, visible_snapshot = self._visible_snapshot(snapshot)
        if not chain:
            return {}

        pairs = select_pairs(visible_snapshot, strategy, float(target_delta), tolerance=0.05)
        if not pairs:
            return {}
        groups = self._pair_groups(strategy, pairs)
        if not groups:
            return {}

        selected_pair_number: Optional[int] = None
        if pair_number is not None:
            try:
                selected_pair_number = int(pair_number)
            except (TypeError, ValueError):
                selected_pair_number = None
            if selected_pair_number is not None and selected_pair_number <= 0:
                selected_pair_number = None

        if selected_pair_number is not None:
            if selected_pair_number > len(groups):
                return {
                    "error": f"Strategy number {selected_pair_number} not found. Available: 1 to {len(groups)}.",
                }
            groups = [groups[selected_pair_number - 1]]

        legs: list[dict[str, float | str]] = []
        seen: set[tuple[str, float]] = set()
        for group in groups:
            for group_idx, (call_leg, put_leg) in enumerate(group):
                if strategy in ("iron_butterfly", "iron_condor"):
                    side = "SELL" if group_idx == 0 else "BUY"
                else:
                    side = "SELL"
                call_key = ("CE", call_leg.strike)
                put_key = ("PE", put_leg.strike)
                if call_key not in seen:
                    legs.append({"side": side, "option_type": "CE", "strike": float(call_leg.strike)})
                    seen.add(call_key)
                if put_key not in seen:
                    legs.append({"side": side, "option_type": "PE", "strike": float(put_leg.strike)})
                    seen.add(put_key)

        baseline = self._compute_strategy_greeks(snapshot, legs)
        return {
            "symbol": symbol,
            "strategy": strategy,
            "target_delta": float(target_delta),
            "selected_at": datetime.now().isoformat(timespec="seconds"),
            "legs": legs,
            "baseline": baseline,
            "pair_number": selected_pair_number,
        }

    def _render_tracked_summary(self, _tick, tracked):
        if tracked and tracked.get("error"):
            return html.Div(
                str(tracked.get("error")),
                style={
                    "color": "#991B1B",
                    "backgroundColor": "#FEF2F2",
                    "border": "1px solid #FECACA",
                    "padding": "10px 12px",
                    "borderRadius": "10px",
                },
            )
        if not tracked or not tracked.get("legs"):
            return html.Div(
                "No tracked strategy selected.",
                style={
                    "padding": "10px 12px",
                    "border": "1px dashed #CBD5E1",
                    "borderRadius": "10px",
                    "backgroundColor": "#F8FAFC",
                    "color": "#334155",
                },
            )

        symbol = tracked.get("symbol")
        self._drain_updates()
        snapshot = self._latest.get(symbol) if symbol else None
        if snapshot is None:
            return html.Div(f"Tracking {symbol}. Waiting for live updates...")

        current = self._compute_strategy_greeks(snapshot, tracked["legs"])
        baseline = tracked.get("baseline", {})
        legs_text_parts: list[str] = []
        for leg in tracked.get("legs", []):
            side = str(leg.get("side", "SELL")).upper()
            option_type = str(leg.get("option_type", ""))
            strike = float(leg.get("strike", 0.0))
            legs_text_parts.append(f"{side} {option_type} {self._format_strike(strike)}")
        legs_text = ", ".join(legs_text_parts) if legs_text_parts else "-"
        return html.Div(
            style={
                "padding": "12px 14px",
                "backgroundColor": "#FFFFFF",
                "border": "1px solid #DDE6F3",
                "borderRadius": "12px",
                "boxShadow": "0 8px 20px rgba(15, 23, 42, 0.05)",
            },
            children=[
                html.Div(
                    f"Tracking: {tracked.get('symbol')} | {tracked.get('strategy')}"
                    ,style={"fontWeight": "700"}
                ),
                html.Div(
                    f"Underlying LTP: {self._format_ltp(snapshot.current_price)}",
                    style={"marginTop": "4px", "color": "#1E293B"},
                ),
                html.Div(
                    f"Legs selected: {legs_text}",
                    style={"marginTop": "4px", "color": "#334155"},
                ),
                html.Div(
                    style={"marginTop": "8px", "display": "flex", "flexWrap": "wrap", "gap": "10px"},
                    children=[
                        html.Span(
                            f"Delta {self._metric_text(current.get('delta'))} (Δ {self._metric_text((current.get('delta') or 0.0) - (baseline.get('delta') or 0.0))})",
                            style={"padding": "4px 8px", "borderRadius": "8px", "backgroundColor": "#EFF6FF"},
                        ),
                        html.Span(
                            f"Gamma {self._metric_text(current.get('gamma'))} (Δ {self._metric_text((current.get('gamma') or 0.0) - (baseline.get('gamma') or 0.0))})",
                            style={"padding": "4px 8px", "borderRadius": "8px", "backgroundColor": "#ECFDF5"},
                        ),
                        html.Span(
                            f"Theta {self._metric_text(current.get('theta'))} (Δ {self._metric_text((current.get('theta') or 0.0) - (baseline.get('theta') or 0.0))})",
                            style={"padding": "4px 8px", "borderRadius": "8px", "backgroundColor": "#FFF7ED"},
                        ),
                        html.Span(
                            f"Vega {self._metric_text(current.get('vega'))} (Δ {self._metric_text((current.get('vega') or 0.0) - (baseline.get('vega') or 0.0))})",
                            style={"padding": "4px 8px", "borderRadius": "8px", "backgroundColor": "#FAF5FF"},
                        ),
                        html.Span(
                            f" LTP {self._ltp_metric_text(current.get('ltp'))} (Δ {self._ltp_metric_text((current.get('ltp') or 0.0) - (baseline.get('ltp') or 0.0))})",
                            style={"padding": "4px 8px", "borderRadius": "8px", "backgroundColor": "#F1F5F9"},
                        ),
                    ],
                ),
            ],
        )

    def _update_table(self, _tick, symbol, strategy, target_delta):
        self._drain_updates()

        snapshot = self._latest.get(symbol) if symbol else None
        if snapshot is None:
            return [], [], "Waiting for data..."

        chain = self._build_chain(snapshot)
        if not chain:
            return [], [], "No option chain data."

        visible_strikes = {strike for _, strike, _ in chain}
        visible_snapshot = OptionChainSnapshot(
            asset=snapshot.asset,
            expiry=snapshot.expiry,
            exchange=snapshot.exchange,
            atm=snapshot.atm,
            current_price=snapshot.current_price,
            calls=[leg for leg in snapshot.calls if leg.strike in visible_strikes],
            puts=[leg for leg in snapshot.puts if leg.strike in visible_strikes],
        )
        pairs = select_pairs(visible_snapshot, strategy, float(target_delta), tolerance=0.05)
        groups = self._pair_groups(strategy, pairs)

        rows = []
        styles = [
            {"if": {"row_index": "odd"}, "backgroundColor": "#FBFDFF"},
            {"if": {"state": "active"}, "backgroundColor": "#E8F1FF", "border": "1px solid #BFDBFE"},
            {"if": {"column_id": "strike"}, "backgroundColor": "#F8FAFC", "fontWeight": "700"},
        ]
        call_pair_number_by_strike: dict[float, int] = {}
        put_pair_number_by_strike: dict[float, int] = {}
        for idx, group in enumerate(groups):
            pair_no = idx + 1
            for call_leg, put_leg in group:
                call_pair_number_by_strike[call_leg.strike] = pair_no
                put_pair_number_by_strike[put_leg.strike] = pair_no

        row_by_strike: dict[float, int] = {}
        has_call_by_strike: dict[float, bool] = {}
        has_put_by_strike: dict[float, bool] = {}
        for idx, (put_leg, strike, call_leg) in enumerate(chain):
            row_by_strike[strike] = idx
            has_call_by_strike[strike] = call_leg is not None
            has_put_by_strike[strike] = put_leg is not None
            call_ltp = self._format_ltp(call_leg.ltp if call_leg else None)
            put_ltp = self._format_ltp(put_leg.ltp if put_leg else None)
            if call_leg and call_leg.strike in call_pair_number_by_strike and call_ltp != "-":
                call_ltp = f"{call_ltp} {self._circled_number(call_pair_number_by_strike[call_leg.strike])}"
            if put_leg and put_leg.strike in put_pair_number_by_strike and put_ltp != "-":
                put_ltp = f"{self._circled_number(put_pair_number_by_strike[put_leg.strike])} {put_ltp}"
            rows.append(
                {
                    "call_oi": self._format_lakh(call_leg.oi if call_leg else None, 2),
                    "call_vol": self._format_lakh(call_leg.vol if call_leg else None, 2),
                    "call_delta": self._format_float(call_leg.delta if call_leg else None, 3),
                    "call_ltp": call_ltp,
                    "strike": self._format_strike(strike),
                    "put_ltp": put_ltp,
                    "put_delta": self._format_float(put_leg.delta if put_leg else None, 3),
                    "put_vol": self._format_lakh(put_leg.vol if put_leg else None, 2),
                    "put_oi": self._format_lakh(put_leg.oi if put_leg else None, 2),
                }
            )

        for idx, group in enumerate(groups):
            highlight = self._pair_color(idx)
            for call_leg, put_leg in group:
                call_strike = call_leg.strike
                put_strike = put_leg.strike
                if call_strike not in row_by_strike or put_strike not in row_by_strike:
                    continue
                if not has_call_by_strike.get(call_strike) or not has_put_by_strike.get(put_strike):
                    continue

                call_row = row_by_strike[call_strike]
                put_row = row_by_strike[put_strike]
                for col_id in ("call_oi", "call_vol", "call_delta", "call_ltp"):
                    styles.append(
                        {
                            "if": {"row_index": call_row, "column_id": col_id},
                            "backgroundColor": highlight,
                            "color": "#111111",
                        }
                    )
                for col_id in ("put_ltp", "put_delta", "put_vol", "put_oi"):
                    styles.append(
                        {
                            "if": {"row_index": put_row, "column_id": col_id},
                            "backgroundColor": highlight,
                            "color": "#111111",
                        }
                    )

        title = f"{symbol} | {strategy} | Target {float(target_delta):.2f}"
        return rows, styles, title

    def run(self) -> None:
        self._app.run(debug=False, host=self._host, port=self._port)
