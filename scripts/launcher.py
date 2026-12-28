"""Foreground supervisor for the macOS launchers. Never signal an unknown PID."""

import argparse
import fcntl
import http.client
import json
import signal
import subprocess
import sys
import time
from pathlib import Path

HOST = "127.0.0.1"
PORT = 8765
URL = f"http://{HOST}:{PORT}/"
LOCK = Path(".tools/fold.lock")
STOP = Path(".tools/fold.stop")


def available() -> bool:
    # Direct to loopback, ignoring system proxies and redirects.
    client = http.client.HTTPConnection(HOST, PORT, timeout=1)
    try:
        client.request("GET", "/api/status")
        response = client.getresponse()
        return response.status == 200 and json.loads(response.read(8192)).get("app") == "fold"
    except (OSError, http.client.HTTPException, ValueError, AttributeError):
        return False
    finally:
        client.close()


def show() -> None:
    print(f"Fold is available at {URL}", flush=True)
    subprocess.run(["/usr/bin/open", URL], check=False)


def start(browser: bool) -> int:
    print(f"Starting Fold at {URL}\nKeep this window open. Press Control-C to stop.", flush=True)
    # Translate terminal closure and SIGTERM into the same cleanup as Control-C.
    signal.signal(signal.SIGHUP, signal.default_int_handler)
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    server = subprocess.Popen([sys.executable, "-m", "assistant"], start_new_session=True)
    try:
        while server.poll() is None and not STOP.exists():
            if browser and available():
                show()
                browser = False
            time.sleep(0.25 if browser else 1)
        if server.returncode is not None:
            return server.returncode
    except KeyboardInterrupt:
        pass
    finally:
        if server.poll() is None:
            # Keep the lock until this specific child exits, even on a second
            # Control-C. Its model workers watch their stdin for parent death.
            for sig in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):
                signal.signal(sig, signal.SIG_IGN)
            server.terminate()
            try:
                server.wait(timeout=15)
            except subprocess.TimeoutExpired:
                print("Fold did not exit in time. Stopping the local server.", flush=True)
                server.kill()
                server.wait()
        STOP.unlink(missing_ok=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["start", "stop"])
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    LOCK.parent.mkdir(exist_ok=True)
    with LOCK.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if args.action == "stop":
                STOP.touch()
                # The launcher releases the lock after its own child exits.
                fcntl.flock(lock, fcntl.LOCK_EX)
                print("Fold stopped.")
            else:
                print(f"Fold is already starting or running at {URL}")
                if not args.no_browser and available():
                    show()
            return 0
        if args.action == "stop":
            print("No Fold launcher is running.")
            return 0
        STOP.unlink(missing_ok=True)
        if available():
            print(f"Fold is already running outside the launcher at {URL}")
            if not args.no_browser:
                show()
            return 0
        if STOP.exists():
            return 0
        return start(not args.no_browser)


if __name__ == "__main__":
    sys.exit(main())
