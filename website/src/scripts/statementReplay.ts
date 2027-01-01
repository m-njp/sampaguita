import type { CaseRecord } from "../words/statementCase";
import { calm } from "./clock";
import { connectReplay, type Replay } from "./replayCase";
import { onShortcut } from "./shortcuts";

const records = import.meta.glob<{ default: CaseRecord }>("../data/cases/*.json");
const section = document.querySelector<HTMLElement>("[data-replays]")!;
const roots = [...section.querySelectorAll<HTMLElement>("[data-replay-root]")];
const choices = [...section.querySelectorAll<HTMLElement>("[data-case]")];
const replays = new Map<string, Promise<Replay>>();

let chosen = roots[0].dataset.replayRoot!;

function replayOf(name: string) {
  if (!replays.has(name)) {
    const root = roots.find(({ dataset }) => dataset.replayRoot === name)!;
    replays.set(name, records[`../data/cases/${name}.json`]().then(({ default: record }) => connectReplay(root, record)));
  }
  return replays.get(name)!;
}

async function choose(name: string) {
  if (name === chosen) return;
  const before = chosen;
  chosen = name;
  for (const choice of choices) choice.setAttribute("aria-pressed", String(choice.dataset.case === name));
  (await replayOf(before)).reset();
  const next = await replayOf(name);
  if (name !== chosen) return;
  for (const root of roots) root.hidden = root !== next.root;
  next.reset();
  if (!calm.matches) next.play();
}

let inView = false;
let resumes = !calm.matches;
const middle = new IntersectionObserver(
  async ([{ isIntersecting }]) => {
    inView = isIntersecting;
    const { clock, play } = await replayOf(chosen);
    if (inView !== isIntersecting) return;
    if (inView && resumes) play();
    else if (!inView) {
      resumes = clock.running || (resumes && clock.time === 0);
      if (clock.running) clock.pause();
    }
  },
  { rootMargin: "-45% 0px" },
);

async function goAndPlay() {
  section.scrollIntoView();
  (await replayOf(chosen)).start("read");
}

for (const choice of choices) choice.addEventListener("click", () => choose(choice.dataset.case!));
document.querySelector("[data-see]")?.addEventListener("click", goAndPlay);
onShortcut("Enter", async () => {
  const replay = await replayOf(chosen);
  const { top, bottom } = replay.root.getBoundingClientRect();
  if (replay.clock.running) replay.clock.pause();
  else if (top > window.innerHeight * 0.6 || bottom < 200) goAndPlay();
  else replay.play();
});
replayOf(chosen).then((replay) => {
  replay.reset();
  middle.observe(section);
});
