"""Run with:  python -m app

Opens the app in its own window (Chrome / Chromium / Edge / Brave "app mode") when one of those
browsers is installed, otherwise in your normal browser. Set DSL_NO_BROWSER=1 to open nothing.
"""
import os
import shutil
import subprocess
import sys
import threading
import webbrowser

import uvicorn

APP_BROWSERS = [
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "brave-browser",
    "chrome", "msedge",
]
MAC_APPS = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
]
WIN_APPS = [
    r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
    r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
]


def find_app_browser():
    for name in APP_BROWSERS:
        path = shutil.which(name)
        if path:
            return path
    candidates = MAC_APPS if sys.platform == "darwin" else WIN_APPS if os.name == "nt" else []
    for c in candidates:
        path = os.path.expandvars(c)
        if os.path.exists(path):
            return path
    return None


def open_window(url: str) -> None:
    browser = None if os.environ.get("DSL_PLAIN_BROWSER") == "1" else find_app_browser()
    if browser:
        try:
            subprocess.Popen(
                [browser, f"--app={url}", "--window-size=1400,900"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            return
        except OSError:
            pass
    webbrowser.open(url)


def main() -> None:
    host = os.environ.get("DSL_HOST", "127.0.0.1")
    port = int(os.environ.get("DSL_PORT", "8765"))
    url = f"http://{host}:{port}"
    if os.environ.get("DSL_NO_BROWSER") != "1":
        threading.Timer(1.5, open_window, args=(url,)).start()
    print(f"\n  Dual Subs Learner is running at {url}\n  Press Ctrl+C to stop.\n")
    uvicorn.run("app.main:app", host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
