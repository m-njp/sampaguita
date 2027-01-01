import type { CaseRecord } from "../words/statementCase";

const TABLE = { left: 0.137, width: 0.755, height: 296 };
const AROUND = 10;
const NARROW = 600;
const MARGIN = 16;

function viewOf({ width, height, figures }: CaseRecord["pdf"], narrow: boolean) {
  const left = (Math.min(...figures.map(({ place }) => place.x)) / 100) * width;
  const right = (Math.max(...figures.map(({ place }) => place.x + place.width)) / 100) * width;
  const top = (Math.min(...figures.map(({ place }) => place.y)) / 100) * height;
  const bottom = (Math.max(...figures.map(({ place }) => place.y + place.height)) / 100) * height;
  if (narrow) return { x: left - AROUND, y: top - AROUND, width: right - left + 2 * AROUND, height: bottom - top + 2 * AROUND };
  return { x: TABLE.left * width, y: (top + bottom - TABLE.height) / 2, width: TABLE.width * width, height: TABLE.height };
}

export function placePage(desk: HTMLElement, pdf: CaseRecord["pdf"]) {
  const page = desk.querySelector<HTMLElement>("[data-page]")!;
  const width = desk.clientWidth;
  const height = desk.clientHeight;
  if (!width || !height) return;
  const view = viewOf(pdf, width < NARROW);
  const near = Math.min((width - 2 * MARGIN) / view.width, (height - 2 * MARGIN) / view.height);
  const far = Math.min((width - 2 * MARGIN) / pdf.width, (height - 2 * MARGIN) / pdf.height);
  const set = (name: string, value: string) => page.style.setProperty(name, value);
  set("--near-width", `${pdf.width * near}px`);
  set("--near-x", `${(width - view.width * near) / 2 - view.x * near}px`);
  set("--near-y", `${Math.min(0, Math.max(height - pdf.height * near, (height - view.height * near) / 2 - view.y * near))}px`);
  set("--far-scale", String(far / near));
  set("--far-x", `${(width - pdf.width * far) / 2}px`);
  set("--far-y", `${(height - pdf.height * far) / 2}px`);
}
