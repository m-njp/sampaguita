import argparse
import json
import re
import subprocess
import sys
import threading
import time

SECONDS = 5
MARK = "live-card "
FIELDS = ("name", "temperature.gpu", "utilization.gpu", "memory.used", "memory.total", "power.draw")
HEAT_FIELDS = ("temperature.gpu.tlimit", "clocks_event_reasons.sw_thermal_slowdown", "clocks_event_reasons.hw_thermal_slowdown")
MAKER = re.compile(r"NVIDIA |GeForce | Laptop GPU")


def number(text):
    try:
        return float(text)
    except ValueError:
        return None


def read_card(text):
    values = [value.strip() for value in text.partition("\n")[0].split(",")]
    if len(values) not in (len(FIELDS), len(FIELDS) + len(HEAT_FIELDS)):
        return None
    name, heat, busy, used, total, power = values[0], *map(number, values[1 : len(FIELDS)])
    room, *slowdowns = values[len(FIELDS) :] or [""]
    if heat is None:
        return None
    return dict(name=MAKER.sub("", name), heat=heat, room=number(room), busy=busy, used=used, total=total, power=power, slowing="Active" in slowdowns)


def ask(fields):
    command = ["nvidia-smi", f"--query-gpu={','.join(fields)}", "--format=csv,noheader,nounits"]
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=4).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def graphics_card():
    return read_card(ask(FIELDS + HEAT_FIELDS)) or read_card(ask(FIELDS))


def split_output(text):
    lines, readings = [], []
    for line in text.splitlines(keepends=True):
        before, mark, reading = line.partition(MARK)
        if not mark:
            lines.append(line)
            continue
        try:
            readings.append(json.loads(reading))
        except ValueError:
            lines.append(line)
            continue
        lines += [before] if before else []
    return "".join(lines), readings


def with_card(arguments):
    parser = argparse.ArgumentParser(prog="run.py with-card", description="Run a command and add the graphics card's heat to its output, for the live page.")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="the command to run")
    options = parser.parse_args(arguments)
    if not options.command:
        parser.error("name the command to run")
    oneAtATime, finished = threading.Lock(), threading.Event()

    def write(line):
        with oneAtATime:
            sys.stdout.buffer.write(line)
            sys.stdout.buffer.flush()

    def report():
        while not finished.is_set():
            card = graphics_card()
            if card:
                write(f"{MARK}{json.dumps(dict(card, moment=round(time.time())))}\n".encode())
            finished.wait(SECONDS)

    reporting = threading.Thread(target=report, daemon=True)
    with subprocess.Popen(options.command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as process:
        reporting.start()
        for line in process.stdout:
            write(line)
        code = process.wait()
    finished.set()
    reporting.join()
    raise SystemExit(code)
