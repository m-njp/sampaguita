import { clockTime, LENGTH, steps, type Step } from "../words/steps";

export const startOf = Object.fromEntries(steps.map(({ step, start }) => [step, start])) as Record<Step, number>;
export const endOf = Object.fromEntries(steps.map(({ step, start, length }) => [step, start + length])) as Record<Step, number>;
export const stepAt = (time: number) => steps.findLast(({ start }) => time >= start)!.step;

const placeOf = (time: number) => steps.reduce((place, { start, length }) => place + Math.min(1, Math.max(0, (time - start) / length)), 0);
const timeAt = (place: number) => {
  const { start, length } = steps[Math.min(steps.length - 1, Math.floor(place))];
  return start + (place - Math.min(steps.length - 1, Math.floor(place))) * length;
};

export function connectTimeline(root: HTMLElement, moved: (time: number) => void) {
  const range = root.querySelector<HTMLInputElement>("[data-time]")!;
  const now = root.querySelector<HTMLElement>("[data-now]")!;
  const clock = root.querySelector<HTMLElement>("[data-clock]")!;
  const tracks = [...root.querySelectorAll<HTMLElement>("[data-track]")];
  range.addEventListener("input", () => moved(timeAt(Number(range.value))));

  return (time: number) => {
    const place = placeOf(time);
    range.value = String(place);
    range.setAttribute("aria-valuetext", `${clockTime(time)} of ${clockTime(LENGTH)}`);
    now.style.setProperty("--at", String(place / steps.length));
    now.textContent = clock.textContent = clockTime(time);
    tracks.forEach((track, index) => track.style.setProperty("--done", String(Math.min(1, Math.max(0, place - index)))));
  };
}
