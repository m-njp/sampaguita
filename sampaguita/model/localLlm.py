import atexit
import json
import os
import re
import secrets
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from contextlib import suppress
from pathlib import Path

from sampaguita.core.policy import FEWEST_REASONING_TOKENS, LOOPBACK, load_policy
from sampaguita.core.shared import sha
from sampaguita.model.serverLifetime import end_with_this_program

FOLDER = Path("artifacts/qwen3.5-4b")
SOURCE = FOLDER / "source.json"
SERVER = FOLDER / "server"
PROGRAM = "llama-server.exe"
LISTENING = re.compile(r"listening on http://(?:127\.0\.0\.1|localhost):(\d+)")
POLL_SECONDS = 0.2
STOP_SECONDS = 10
SHOWN_LOG = 1500
ANSWER_TOKENS = 1024
TOOL_TOKENS = 768
LARGEST_REPLY = 20_000_000
HIDDEN_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class ModelUnavailable(RuntimeError):
    pass


class ModelRefused(RuntimeError):
    pass


def read_source():
    if not SOURCE.exists():
        raise ModelUnavailable(f"{SOURCE.as_posix()} is missing, so the local model cannot be checked.")
    return json.loads(SOURCE.read_text(encoding="utf8"))


def pinned_files(source):
    for name, expected in source["files"].items():
        yield FOLDER / name, expected, source["bytes"][name]
    for archive in source["server"]["archives"]:
        for name, (expected, size) in archive["holds"].items():
            yield SERVER / name, expected, size


def file_problems(source, full=True):
    pinned = list(pinned_files(source))
    for path, expected, size in pinned:
        if not path.is_file():
            yield f"{path.as_posix()} is missing. Run: run.py fetch-local-model"
        elif path.stat().st_size != size or ((full or path.parent == SERVER) and sha(path) != expected):
            yield f"{path.as_posix()} is not the file named in {SOURCE.as_posix()}"
    if SERVER.is_dir():
        for path in sorted(set(SERVER.iterdir()) - {path for path, *_ in pinned}):
            if path.is_file() or path.is_dir():
                yield f"{path.as_posix()} does not belong to the pinned server"


def adapter_path(name, source):
    if not name:
        return None
    record = source["optionalAdapters"].get(name)
    if record is None:
        raise ModelUnavailable(f"No adapter named {name} is listed in {SOURCE.as_posix()}.")
    path = FOLDER / record["file"]
    if not path.is_file() or sha(path) != record["sha256"]:
        raise ModelUnavailable(f"The adapter {name} is missing or is not the recorded file.")
    return path


def model_files(source):
    names = list(source["files"])
    vision = next(name for name in names if name.startswith("mmproj"))
    return FOLDER / next(name for name in names if name != vision), FOLDER / vision


def server_command(runtime, settings, source, adapter=None):
    if runtime["host"] not in LOOPBACK:
        raise ModelUnavailable("The model may only listen on this computer.")
    model, vision = model_files(source)
    command = [
        str((SERVER / PROGRAM).resolve()),
        *("--model", str(model)),
        *("--mmproj", str(vision)),
        *("--host", runtime["host"]),
        *("--port", str(runtime["port"])),
        *("--ctx-size", str(settings["ctxSize"] * settings.get("questionsAtOnce", 1))),
        *("--n-gpu-layers", str(settings["nGpuLayers"])),
        *("--flash-attn", "on" if settings["flashAttn"] else "off"),
        *("--cache-type-k", settings["cacheTypeK"]),
        *("--cache-type-v", settings["cacheTypeV"]),
        *("--parallel", str(settings.get("questionsAtOnce", 1))),
        *("--fit", "off"),
        *("--cache-ram", "0"),
        "--jinja",
        *("--reasoning-format", "deepseek"),
        *("--reasoning-budget", str(settings["reasoningBudgetTokens"])),
        "--offline",
        "--no-ui",
        "--no-slots",
    ]
    command += [] if settings["mmprojOffload"] else ["--no-mmproj-offload"]
    command += ["--lora", str(adapter)] if adapter else []
    return command


def response_format(schema):
    first = next(iter(schema.get("properties", {})), None)
    if first != "reasoning":
        raise ValueError("The first field of every answer must be reasoning, so the model thinks before it decides.")
    return dict(type="json_schema", json_schema=dict(name="answer", strict=True, schema=schema))


class LocalServer:
    Refused = ModelRefused

    def __init__(self, mode="textMode", lora=None, policy=None, **changes):
        policy = policy or load_policy()
        self.mode = mode
        self.runtime = policy.runtime
        self.settings = dict(policy.runtime[mode]) | changes
        self.lora = policy.runtime["loraAdapter"] if lora is None else lora
        self.process = self.log = self.address = self.end = None
        self.key = secrets.token_urlsafe(32)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *problem):
        self.stop()

    def start(self):
        source = read_source()
        if problems := list(file_problems(source, full=False)):
            raise ModelUnavailable("\n".join(problems))
        adapter = adapter_path(self.lora, source)
        try:
            self.launch(server_command(self.runtime, self.settings, source, adapter))
        except ModelUnavailable:
            if not (self.settings["mmprojOffload"] and self.settings.get("noMmprojOffloadFallback")):
                raise
            self.settings["mmprojOffload"] = False
            self.launch(server_command(self.runtime, self.settings, source, adapter))

    def launch(self, command):
        self.log = tempfile.NamedTemporaryFile(prefix="sampaguita-model-", suffix=".log", delete_on_close=False)
        atexit.register(self.stop)
        try:
            self.process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=self.log,
                stderr=subprocess.STDOUT,
                env=os.environ | dict(LLAMA_API_KEY=self.key),
                creationflags=HIDDEN_WINDOW,
            )
            self.end = end_with_this_program(self.process)
            self.wait_until_ready()
        except BaseException:
            self.stop()
            raise

    def stop(self):
        atexit.unregister(self.stop)
        if self.end:
            self.end()
        if self.process:
            try:
                self.process.wait(STOP_SECONDS)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(STOP_SECONDS)
        self.process = self.address = self.end = None
        if self.log:
            self.log.close()
            self.forget_log()
            self.log = None

    def forget_log(self):
        for _ in range(STOP_SECONDS):
            with suppress(PermissionError):
                Path(self.log.name).unlink(missing_ok=True)
                return
            time.sleep(POLL_SECONDS)

    def written(self):
        return Path(self.log.name).read_text(encoding="utf8", errors="replace") if self.log else ""

    def wait_until_ready(self):
        deadline = time.monotonic() + self.runtime["startupTimeoutSeconds"]
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise ModelUnavailable(f"The local model stopped while starting.\n{self.written()[-SHOWN_LOG:]}")
            if self.address is None and (found := LISTENING.search(self.written())):
                self.address = f"http://127.0.0.1:{found[1]}"
            if self.address and self.is_ready():
                return
            time.sleep(POLL_SECONDS)
        raise ModelUnavailable(f"The local model did not start in {self.runtime['startupTimeoutSeconds']} seconds.\n{self.written()[-SHOWN_LOG:]}")

    def is_ready(self):
        try:
            return self.request("/health").get("status") == "ok"
        except (ModelUnavailable, ModelRefused):
            return False

    def request(self, path, body=None):
        if self.address is None:
            raise ModelUnavailable("The local model is not running.")
        content = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf8")
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}
        question = urllib.request.Request(self.address + path, data=content, headers=headers)
        try:
            with self.opener.open(question, timeout=self.runtime["requestTimeoutSeconds"]) as reply:
                return json.loads(reply.read(LARGEST_REPLY))
        except urllib.error.HTTPError as problem:
            said = problem.read(SHOWN_LOG).decode("utf8", "replace")
            raise ModelRefused(f"The local model answered {problem.code}: {said}") from None
        except (OSError, ValueError) as problem:
            said = f"\n{self.written()[-SHOWN_LOG:]}" if self.process and self.process.poll() is not None else ""
            raise ModelUnavailable(f"The local model did not answer: {problem}{said}") from None

    def chat(self, messages, **options):
        repeatable = dict(temperature=float(self.settings["temperature"]), seed=self.runtime["seed"], cache_prompt=self.runtime["reusePromptState"])
        answer = self.request("/v1/chat/completions", dict(messages=messages, **repeatable, **options))
        choice = answer["choices"][0]
        message = choice["message"]
        return dict(
            content=message.get("content") or "",
            reasoning=message.get("reasoning_content") or "",
            toolCalls=message.get("tool_calls") or [],
            finish=choice.get("finish_reason"),
            usage=answer.get("usage") or {},
            timings=answer.get("timings") or {},
        )

    def grammar_completion(self, messages, schema, maxTokens=ANSWER_TOKENS):
        return self.chat(messages, response_format=response_format(schema), chat_template_kwargs=dict(enable_thinking=False), max_tokens=maxTokens)

    def thinking_tool_step(self, messages, tools=(), budget=None, maxTokens=TOOL_TOKENS):
        budget = budget or self.settings["reasoningBudgetTokens"]
        if budget < FEWEST_REASONING_TOKENS:
            raise ValueError(f"Thinking needs at least {FEWEST_REASONING_TOKENS} tokens.")
        offered = dict(tools=list(tools), tool_choice="auto", parallel_tool_calls=True) if tools else {}
        return self.chat(
            messages, **offered, chat_template_kwargs=dict(enable_thinking=True), reasoning_budget_tokens=budget, max_tokens=budget + maxTokens
        )
