"""Run with:  python -m app   (opens the app in your browser)."""
import os
import threading
import webbrowser

import uvicorn


def main() -> None:
    host = os.environ.get("DSL_HOST", "127.0.0.1")
    port = int(os.environ.get("DSL_PORT", "8765"))
    url = f"http://{host}:{port}"
    if os.environ.get("DSL_NO_BROWSER") != "1":
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print(f"\n  Dual Subs Learner is running at {url}\n  Press Ctrl+C to stop.\n")
    uvicorn.run("app.main:app", host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
