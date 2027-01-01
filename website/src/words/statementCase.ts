import coverage from "../data/coverage.json";
import { pesos } from "./amounts";
import { UNSORTED } from "./steps";

export type Line = {
  row: number;
  caption: string;
  cell: string | null;
  value: string | null;
  earlier: string | null;
  model: { account: string; score: number; accepted: boolean } | null;
  prompt: string | null;
};
type Sum = { sum: string; printed: string; gap: string; holds: boolean };
type Place = { x: number; y: number; width: number; height: number };
type Report = { report: number; picture: string; page: number; mark: Place };

export type CaseRecord = {
  town: string;
  province: string;
  year: number;
  rows: Line[];
  equations: ({ total: string; parts: string[] } & Sum)[];
  finding: { caption: string; row: number; lines: { row: number; caption: string }[]; columns: ({ label: string; amounts: string[] } & Sum)[] };
  pdf: { picture: string; page: number; width: number; height: number; figures: { caption: string; value: string; row: number; gap: string; place: Place }[] };
  compared: { year: number; marked: string; lines: { caption: string; own: string; later: string; gap: string }[]; reports: Report[] };
};

const differs = (gap: string) => Number(gap) > 0;
const centavos = (value: string) => Math.round(Number(value) * 100);

function checksOf({ rows, equations, finding }: CaseRecord) {
  const captionAt = (cell: string) => rows.find((line) => line.cell === cell)!.caption;
  const names = new Set<string>();
  const checks = equations.map(({ total, parts, holds, gap }) => {
    const caption = captionAt(total);
    const name = names.has(caption) ? parts.map(captionAt).join(" and ") : caption;
    names.add(caption);
    return { name, holds, gap };
  });
  const [{ label, holds, gap }] = finding.columns;
  return label === "PDF" ? [{ name: `${finding.caption} on the ${label}`, holds, gap }, ...checks] : checks;
}

export function readCase(name: string, record: CaseRecord) {
  const { town, province, year, rows, finding, compared } = record;
  const [first] = finding.columns;
  if (Math.abs(centavos(first.printed) - centavos(first.sum)) !== centavos(first.gap))
    throw new Error(`${name}: the discrepancy is not the difference of its two amounts`);

  const classified = rows.filter((line) => line.model);
  const sorted = classified.filter((line) => line.model!.accepted);
  const unsorted = classified.filter((line) => !line.model!.accepted);
  const accounts = [...new Set(sorted.map((line) => line.model!.account))].sort((one, other) => Number(one === "Other Lines") - Number(other === "Other Lines"));
  const buckets = accounts.map((account) => ({ name: account, held: false, lines: sorted.filter((line) => line.model!.account === account) }));
  if (unsorted.length) buckets.push({ name: UNSORTED, held: true, lines: unsorted });

  const earlierYear = compared.year < year;
  return {
    name,
    record,
    finding,
    buckets,
    checks: checksOf(record),
    fromPdf: first.label === "PDF",
    figures: record.pdf.figures.map((figure) => ({ ...figure, agrees: !differs(figure.gap) })),
    compared: { ...compared, line: compared.lines.find(({ caption }) => caption === compared.marked)! },
    changed: new Set(earlierYear ? compared.lines.filter(({ gap }) => differs(gap)).map(({ later }) => later) : []),
    sign: !first.holds ? pesos(first.gap) : unsorted.length ? `${unsorted.length} Lines Unsorted` : "No Discrepancy",
    calm: first.holds,
    place: `${town}, ${province} ${coverage.towns.find((place) => place.name === town)!.zip}`,
    label: `${town} ${year}`,
    document: `Executive Summary ${year}`,
    facts: { read: "Figures Found", classify: "What the Model Reads", verify: "Sums Checked", compare: `${compared.year} in Both Reports` },
  };
}

export type Case = ReturnType<typeof readCase>;
export const result = (gap: string) => (differs(gap) ? pesos(gap) : "Agrees");
