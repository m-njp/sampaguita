import argparse
import json
import re
import subprocess
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from sampaguita.commands import cardReadings

STEPS = Path("cache/live")
GAPS = Path("results/summaryGaps/gaps.json")
PORT = 8770
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
STEP_ID = re.compile(r"\d{13}")
BEAT_SECONDS = 3
SILENT_SECONDS = 15
MOST_LOG_BYTES = 200_000
COLAB = re.compile(r"(?:^|[\s/\\\"])colab(?:[\s\"]|$)")
READINGS = deque(maxlen=3600 // cardReadings.SECONDS)


def save_step(path, record):
    waiting = path.with_suffix(".part")
    waiting.write_text(json.dumps(record, ensure_ascii=False), encoding="utf8")
    for _ in range(20):
        try:
            waiting.replace(path)
            return
        except PermissionError:
            time.sleep(0.05)


def step(arguments):
    parser = argparse.ArgumentParser(prog="run.py step", description="Run a command and show it on the live page.")
    parser.add_argument("title", help="what this step does, in a few words")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="the command to run")
    options = parser.parse_args(arguments)
    if not options.command:
        parser.error("name the command to run")
    command = [str(Path(options.command[0]).resolve()) if Path(options.command[0]).is_file() else options.command[0], *options.command[1:]]
    STEPS.mkdir(parents=True, exist_ok=True)
    started = time.time()
    path = STEPS / f"{int(started * 1000)}.json"
    record = dict(title=options.title, command=subprocess.list2cmdline(options.command), started=started, beat=started, ended=None, code=None)
    save_step(path, record)
    finished = threading.Event()

    def beat():
        while not finished.wait(BEAT_SECONDS):
            save_step(path, record | dict(beat=time.time()))

    beating = threading.Thread(target=beat, daemon=True)
    beating.start()
    code = 1
    try:
        with path.with_suffix(".log").open("wb") as log, subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as process:
            for line in process.stdout:
                log.write(line)
                log.flush()
                sys.stdout.buffer.write(line)
                sys.stdout.buffer.flush()
            code = process.wait()
    finally:
        finished.set()
        beating.join()
        save_step(path, record | dict(beat=time.time(), ended=time.time(), code=code))
    raise SystemExit(code)


def steps():
    found = []
    for path in sorted(STEPS.glob("*.json"), reverse=True):
        try:
            record = json.loads(path.read_text(encoding="utf8"))
        except (OSError, ValueError):
            continue
        running = record["ended"] is None
        silent = running and time.time() - record["beat"] > SILENT_SECONDS
        state = "stopped" if silent else "running" if running else "done" if record["code"] == 0 else "failed"
        found.append(dict(id=path.stem, title=record["title"], command=record["command"], colab=bool(COLAB.search(record["command"])), started=record["started"], ended=record["ended"] or (record["beat"] if silent else None), state=state))
    return found


def watch_card():
    while True:
        READINGS.append((round(time.time()), cardReadings.graphics_card()))
        time.sleep(cardReadings.SECONDS)


def card_now():
    readings = list(READINGS)
    return dict(card=readings[-1][1] if readings else None, heat=[(moment, card["heat"]) for moment, card in readings if card])


def log_of(stepId):
    if not STEP_ID.fullmatch(stepId):
        return None
    path = STEPS / f"{stepId}.log"
    if not path.exists():
        return ""
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - MOST_LOG_BYTES))
        text = stream.read().decode("utf8", "replace")
        return text.partition("\n")[2] if path.stat().st_size > MOST_LOG_BYTES else text


def shown_log(text):
    shown, readings = cardReadings.split_output(text)
    return dict(text=shown, card=readings[-1] if readings else None, heat=[(reading["moment"], reading["heat"]) for reading in readings])


def answer(address):
    parts = urlsplit(address)
    if parts.path == "/":
        from sampaguita.reports.builders.livePage import render

        return "text/html", render()
    if parts.path == "/steps":
        return "application/json", json.dumps(dict(steps=steps(), **card_now()), ensure_ascii=False)
    if parts.path == "/gaps":
        return "application/json", GAPS.read_text(encoding="utf8") if GAPS.exists() else "null"
    if parts.path == "/log":
        text = log_of(parse_qs(parts.query).get("step", [""])[0])
        return ("application/json", json.dumps(shown_log(text), ensure_ascii=False)) if text is not None else None
    return None


class LiveHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        found = answer(self.path) if self.headers.get("Host") in HOSTS else None
        if found is None:
            self.send_error(404)
            return
        kind, text = found
        content = text.encode("utf8")
        self.send_response(200)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *parts):
        return


def live(arguments):
    argparse.ArgumentParser(prog="run.py live", description="Show running steps and their output in the browser.").parse_args(arguments)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), LiveHandler)
    threading.Thread(target=watch_card, daemon=True).start()
    print(f"Open http://127.0.0.1:{PORT}", flush=True)
    server.serve_forever()
