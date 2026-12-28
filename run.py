#!/usr/bin/env python3
"""
Launcher for Harness Accounting (Offline Bookkeeping & Financial Reporting Suite).
Starts the local server on http://127.0.0.1:8765 and optionally opens the default browser.
"""

import os
import sys
import time
import threading
import webbrowser
from backend.server import run_server


def main() -> None:
    port = int(os.environ.get("PORT", "8765"))
    no_browser = "--no-browser" in sys.argv
    url = f"http://127.0.0.1:{port}"

    if not no_browser:
        def _open():
            time.sleep(0.8)
            try:
                webbrowser.open(url)
            except Exception:
                pass
        threading.Thread(target=_open, daemon=True).start()

    run_server(host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
