import { model } from "../words/home";
import type { CaseRecord, Line } from "../words/statementCase";
import { LENGTH, steps, type Step, UNSORTED } from "../words/steps";
import { calm, Clock } from "./clock";
import { placePage } from "./pdfView";
import { connectTimeline, endOf, startOf, stepAt } from "./timeline";

const ARRIVE = 0.7;
const FIRST_LINE = 0.2;
const FLIGHT = 0.2;
const REST = 0.75;

export function connectReplay(root: HTMLElement, { rows: lines, pdf }: CaseRecord) {
  const classified = lines.filter((line) => line.model);
  const between = (steps.find(({ step }) => step === "classify")!.length - FIRST_LINE - REST) / classified.length;
  const find = <Part extends HTMLElement>(name: string) => root.querySelector<Part>(`[data-${name}]`)!;
  const all = (name: string) => [...root.querySelectorAll<HTMLElement>(`[data-${name}]`)];
  const page = find("page");
  const rows = new Map(all("row").map((row) => [Number(row.dataset.row), row]));
  const timed = all("at").map((part) => ({ part, at: startOf[part.dataset.stepAt as Step] + Number(part.dataset.at) }));
  const matches = timed.filter(({ part }) => part.dataset.match);
  const order = new Map(classified.map((line, index) => [line.row, index]));
  const chips = all("chip").map((chip) => {
    const row = Number(chip.dataset.chip);
    return { chip, row, at: startOf.classify + FIRST_LINE + FLIGHT + order.get(row)! * between };
  });
  let followed: Line | undefined;
  let described: Line | undefined;

  function measure() {
    if (root.hidden) return;
    placePage(find("desk"), pdf);
    const name = find("model").getBoundingClientRect();
    const sources = chips.map(({ row }) => rows.get(row)!.getBoundingClientRect());
    const plots = chips.map(({ chip }) => chip.parentElement!.getBoundingClientRect());
    chips.forEach(({ chip }, index) => {
      const source = sources[index].width ? sources[index] : name;
      chip.style.setProperty("--from-x", `${Math.round(source.left - plots[index].left)}px`);
      chip.style.setProperty("--from-y", `${Math.round(source.top - plots[index].top)}px`);
    });
  }

  function describe(line: Line) {
    if (line === described) return;
    described = line;
    const { account, score, accepted } = line.model!;
    const share = `${(score * 100).toFixed(2)}%`;
    find("prompt").textContent = line.prompt;
    find("answer").textContent = accepted ? account : UNSORTED;
    find("score").textContent = accepted ? share : `Best Guess: ${account}, ${share}`;
  }

  function count(time: number) {
    const read = Math.min(classified.length, Math.max(0, (time - startOf.classify - FIRST_LINE) / between));
    find("live-lines").textContent = `${Math.floor(read)} of ${classified.length} lines`;
    find("live-time").textContent = `${(read * model.millisecondsPerLine).toFixed(1)} ms`;
    return classified[Math.min(classified.length - 1, Math.floor(read))];
  }

  function show(time: number) {
    const step = stepAt(time);
    const line = followed ?? count(time);
    root.dataset.step = step;
    root.classList.toggle("finding-open", step === "verify" && time >= startOf.verify + 0.4);
    page.classList.toggle("near", time >= ARRIVE);
    for (const { chip, at } of chips) chip.classList.toggle("landed", time >= at);
    for (const { part, at } of timed) part.classList.toggle("shown", time >= at);
    for (const [row, element] of rows) element.classList.toggle("current", step === "classify" && row === line.row);
    for (const { part, at } of matches) rows.get(Number(part.dataset.match))!.classList.toggle("matched", step === "read" && time >= at);
    for (const button of all("go")) {
      if (button.dataset.go === step) button.setAttribute("aria-current", "step");
      else button.removeAttribute("aria-current");
    }
    describe(line);
    moveTimeline(time);
  }

  const clock: Clock = new Clock(LENGTH, show, (running) => {
    find("play").hidden = running;
    find("pause").hidden = !running;
  });

  const moveTimeline = connectTimeline(root, (time) => {
    followed = undefined;
    if (clock.running) clock.pause();
    clock.move(time);
  });

  function start(step: Step) {
    followed = undefined;
    if (calm.matches) return clock.move(endOf[step] - 0.1);
    clock.move(startOf[step]);
    clock.play();
  }

  function play() {
    if (clock.time >= LENGTH || calm.matches) start("read");
    else clock.play();
  }

  function open(detail: string) {
    root.dataset.detail = detail;
    for (const tab of all("tab")) tab.setAttribute("aria-pressed", String(tab.dataset.tab === detail));
  }

  function reset() {
    followed = undefined;
    if (clock.running) clock.pause();
    open("facts");
    clock.move(0);
  }

  find("play").addEventListener("click", () => {
    play();
    find("pause").focus();
  });
  find("pause").addEventListener("click", () => {
    clock.pause();
    find("play").focus();
  });
  for (const button of all("go")) button.addEventListener("click", () => start(button.dataset.go as Step));
  for (const button of all("tab")) button.addEventListener("click", () => open(button.dataset.tab!));
  for (const button of all("line"))
    button.addEventListener("click", () => {
      followed = classified.find(({ row }) => row === Number(button.dataset.line));
      if (clock.running) clock.pause();
      clock.move(endOf.classify - 0.1);
      open("facts");
    });
  new ResizeObserver(measure).observe(root);

  return { root, clock, play, start, reset };
}

export type Replay = ReturnType<typeof connectReplay>;
