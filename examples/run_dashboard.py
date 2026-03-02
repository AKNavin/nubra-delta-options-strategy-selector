from queue import Queue

from nubra_python_sdk.ticker import websocketdata
from nubra_python_sdk.start_sdk import InitNubraSdk, NubraEnv

from nubra_optionschain import OptionChainDashboard
from nubra_optionschain.strategy import DEFAULT_TARGET_DELTAS


def main() -> None:
    # Initialize the Nubra SDK client
    nubra = InitNubraSdk(NubraEnv.PROD,env_creds=True)

    # Static list of instruments (also used in the dashboard dropdown)
    symbols = [
        "NIFTY:20260310",
        "RELIANCE:20260330",
    ]

    updates: Queue = Queue()

    def on_option_data(msg):
        updates.put(msg)

    def on_connect(msg):
        print("[status]", msg)

    def on_close(reason):
        print(f"Closed: {reason}")

    def on_error(err):
        print(f"Error: {err}")

    socket = websocketdata.NubraDataSocket(
        client=nubra,
        on_option_data=on_option_data,
        on_connect=on_connect,
        on_close=on_close,
        on_error=on_error,
    )

    socket.connect()
    socket.subscribe(symbols, data_type="option", exchange="NSE")

    # Run websocket in background so the UI remains responsive.
    import threading

    threading.Thread(target=socket.keep_running, daemon=True).start()

    # Start the dashboard (matplotlib UI)
    OptionChainDashboard(
        updates=updates,
        symbols=symbols,
        strategies=["straddle", "strangle", "iron_butterfly", "iron_condor"],
        target_deltas=DEFAULT_TARGET_DELTAS,
        max_levels=10,
    ).run()


if __name__ == "__main__":
    main()
