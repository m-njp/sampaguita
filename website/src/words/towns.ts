import coverage from "../data/coverage.json";
import townYears from "../data/townYears.json";
import { pesos } from "./amounts";
import { checkTown, site } from "./site";

type Change = { caption: string; own: string; later: string; difference: string; transfersOnly: boolean };
export type Year = {
  year: number;
  assets: string | null;
  liabilities: string | null;
  equity: string | null;
  gap: string | null;
  report: string;
  changes: Change[];
};

const figures: Record<string, Year[]> = townYears;
const size = (value: string) => value.replace("-", "");

export const needsCheck = ({ gap, changes }: Year) => Number(gap) !== 0 || changes.length > 0;

export function shortPesos(value: string) {
  const millions = Number(value) / 1e6;
  return millions >= 1000 ? `₱${(millions / 1000).toFixed(2)} Billion` : `₱${millions.toFixed(1)} Million`;
}

export const towns = coverage.towns.map(({ name, page, zip }) => {
  const years = figures[name];
  return { name, zip, years, newest: years.at(-1)!, href: `${checkTown.href}${page}/`, page };
});
export type Town = (typeof towns)[number];

const [first, last] = [towns[0].years[0].year, towns[0].newest.year];

export const townList = {
  title: checkTown.label,
  search: "Town or ZIP Code",
  none: "No town of Cagayan has that name.",
  page: {
    title: `Check a Town: Assets, Liabilities and Equity in Cagayan | ${site.name}`,
    description: `Total Assets, Total Liabilities and Net Assets/Equity of ${towns.length} towns of Cagayan, ${first} to ${last}, from the reports of the Commission on Audit.`,
  },
};

export const townWords = {
  all: "All Towns",
  blank: "Left Blank",
  agrees: "Adds Up",
  accounts: { assets: "Total Assets", liabilities: "Total Liabilities", equity: "Net Assets/Equity" },
  report: (year: number) => `${year} Report`,
  source: (year: number) => `Open the ${year} Report`,
  gap: (gap: string) => `Liabilities and Equity Are ${pesos(size(gap))} ${Number(gap) > 0 ? "More" : "Less"} Than Assets`,
  changed: (year: number) => `Changed in the ${year + 1} Report`,
  transfersOnly: "Only Transfers Are Counted Differently",
  difference: (difference: string) => `${Number(difference) > 0 ? "+" : "−"}${pesos(size(difference))}`,
  page: ({ name }: Town) => ({
    title: `${name}, Cagayan: Financial Statements, ${first} to ${last} | ${site.name}`,
    description: `Total Assets, Total Liabilities and Net Assets/Equity of ${name}, Cagayan, ${first} to ${last}, with a link to each report of the Commission on Audit.`,
  }),
};
