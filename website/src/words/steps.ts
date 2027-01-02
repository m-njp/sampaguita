const LENGTHS = { read: 5.2, classify: 7.4, verify: 5.4, compare: 6 };
export type Step = keyof typeof LENGTHS;
const STEP_NAMES: [Step, string][] = [["read", "PDF"], ["classify", "Classify"], ["verify", "Verify"], ["compare", "Compare"]];

let start = 0;
export const steps = STEP_NAMES.map(([step, name]) => {
  const part = { step, name, start, length: LENGTHS[step] };
  start += LENGTHS[step];
  return part;
});
export const LENGTH = start;
export const clockTime = (seconds: number) => `0:${String(Math.floor(seconds)).padStart(2, "0")}`;
export const OTHER_LINES = "Other Lines";
export const proofOf = ({ account, proven }: { account: string; proven: boolean }) =>
  proven ? "Proven by Arithmetic" : account === OTHER_LINES ? "Not One of the Main Accounts" : "Named by Its Words and Place";
