import http.client
import json
import os
import socket
import sys
import time
import webbrowser
from pathlib import Path
from threading import Thread

import uvicorn

from mixdown import youtube
from mixdown.config import ADDRESS, HOST, PORT, WEB_PORT, Settings, data_folder
from mixdown.lifetime import wait_until_unused
from mixdown.main import create_app
from mixdown.programs import find_program
from mixdown.updates import Updater

CHECK_SECONDS = 3
SHUTDOWN_SECONDS = 2
STOP = "--stop"
LOG_NAME = "mixdown.log"
LOG_BYTES = 1024 * 1024
UPDATES_FOLDER = "updates"
ERROR_ICON = 0x10


def keep_a_log():
    """From the Start menu there is no terminal, so messages go to a log file."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    folder = data_folder()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / LOG_NAME
    if path.exists() and path.stat().st_size > LOG_BYTES:
        path.unlink()
    sys.stdout = sys.stderr = open(path, "a", buffering=1, encoding="utf-8", errors="replace")


def leave_start_folder():
    """Windows looks for programs in the current folder first, so don't stay in one we didn't choose."""
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
    os.chdir(Path(sys.executable).parent)


def has_terminal():
    return sys.__stderr__ is not None and sys.__stderr__.isatty()


def show_problem(message):
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "Mixdown", ERROR_ICON)
        return
    try:
        import tkinter
        from tkinter import messagebox

        window = tkinter.Tk()
        window.withdraw()
        messagebox.showerror("Mixdown", message)
        window.destroy()
    except Exception:  # no desktop to show it on
        pass


def give_up(message):
    print(message)
    if not has_terminal():
        show_problem(message)
    sys.exit(message)


def _ask(method, path, headers):
    connection = http.client.HTTPConnection(HOST, PORT, timeout=CHECK_SECONDS)
    try:
        connection.request(method, path, headers=headers)
        return connection.getresponse().read()
    finally:
        connection.close()


def running_address():
    try:
        answer = json.loads(_ask("GET", "/api/config", {"Host": f"{HOST}:{PORT}"}))
    except (OSError, ValueError, http.client.HTTPException):
        return ""
    if not isinstance(answer, dict) or "save_folder" not in answer:
        return ""
    return answer.get("address") or ADDRESS


def stop_running(wait_seconds=10):
    """The setup scripts use this before they change files."""
    if not running_address():
        return
    try:
        _ask("POST", "/api/quit", {"Host": f"{HOST}:{PORT}", "Origin": ADDRESS, "Content-Length": "0"})
    except (OSError, http.client.HTTPException):
        pass
    for _ in range(wait_seconds * 4):
        if not running_address():
            return
        time.sleep(0.25)


def _listen(family, host, port):
    listener = socket.socket(family, socket.SOCK_STREAM)
    try:
        if sys.platform == "win32":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)  # nobody else may share the port
        else:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if family == socket.AF_INET6:
            listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        listener.bind((host, port))
        listener.listen()  # so the page can be opened before the server is up
    except OSError:
        listener.close()
        raise
    return listener


def _someone_answers(port):
    try:
        socket.create_connection((HOST, port), timeout=0.1).close()
    except OSError:
        return False
    return True


def claim_ports():
    """Port 8000 is required. Port 80 drops the number from the address, and browsers try ::1 first for a local name."""
    listeners = [_listen(socket.AF_INET, HOST, PORT)]
    wanted = [(socket.AF_INET6, "::1", PORT)]
    if not _someone_answers(WEB_PORT):
        wanted += [(socket.AF_INET, HOST, WEB_PORT), (socket.AF_INET6, "::1", WEB_PORT)]
    for family, host, port in wanted:
        try:
            listeners.append(_listen(family, host, port))
        except OSError:
            pass
    return listeners


def open_page(address):
    Thread(target=webbrowser.open, args=[address]).start()


def start_updates(settings, app, env=os.environ):
    if settings.demo or env.get("MIXDOWN_UPDATES") == "off":
        return None
    updater = Updater(data_folder(env) / UPDATES_FOLDER)
    updater.use_newest()
    youtube.recover = updater.go_back
    app.state.runner.on_failure = updater.check_soon
    Thread(target=updater.keep_current, args=[app.state.runner.retry_all_failed], daemon=True).start()
    return updater


def serve(app, listeners):
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", timeout_graceful_shutdown=SHUTDOWN_SECONDS))

    def stop():
        server.should_exit = True

    def stop_when_unused():
        wait_until_unused(app.state.in_use)
        print("Stopping: no page is open")
        stop()

    app.state.stop = stop
    Thread(target=stop_when_unused, daemon=True).start()
    server.run(sockets=listeners)


def main():
    keep_a_log()
    leave_start_folder()
    if STOP in sys.argv:
        return stop_running()
    if find_program("ffmpeg") is None:
        give_up("Mixdown needs ffmpeg. Run the setup script again to install it.")
    try:
        listeners = claim_ports()
    except OSError:
        # only now: on Windows this takes 2 seconds when nothing is running
        running = running_address()
        if not running:
            give_up(f"Another program is using port {PORT}, so Mixdown can't start. Close it and try again.")
        print("Mixdown is already running. Opening its page.")
        webbrowser.open(running)
        return
    ports = sorted({listener.getsockname()[1] for listener in listeners if listener.family == socket.AF_INET})
    settings = Settings.from_env(ports=ports)
    app = create_app(settings)
    updater = start_updates(settings, app)
    print(f"Mixdown is running at {settings.address}")
    open_page(settings.address)
    serve(app, listeners)
    if updater:
        updater.stop()
