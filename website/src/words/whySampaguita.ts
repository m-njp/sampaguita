import results from "../data/performance.json";
import { site } from "./site";
import { towns } from "./towns";

type Share = { part: number; whole: number };
const percent = ({ part, whole }: Share) => ({ value: ((100 * part) / whole).toFixed(1), unit: "%" });
const missed = ({ part, whole }: Share) => percent({ part: whole - part, whole });
const changed = towns.flatMap(({ years }) => years).filter(({ changes }) => changes.length).length;

export const whySampaguita = {
  title: "Why Sampaguita",
  paragraphs: [
    "Each COA report prints two fiscal years, so one year always sits between two reports. You only see that it changed by opening both of them.",
    `I checked ${towns.length} municipalities and found that these years changed in value. Sampaguita now does this for every town and every year, and it marks ${changed} of them.`,
    "It also adds the totals again. A figure it cannot prove stays blank.",
    "It runs on your own computer, so the files stay with you.",
  ],
  figures: "How Well It Works",
  columns: [
    {
      title: "What It Catches",
      figures: [
        { ...percent(results.swappedInTotal), name: "Of Swapped Digits in a Total" },
        { ...percent(results.swappedInLine), name: "Of Swapped Digits in a Line" },
        { ...percent(results.movedColumns), name: "Of Figures After the Columns Move" },
        { value: String(results.falseAlarms.part), unit: "", name: `False Alarms in ${results.falseAlarms.whole} Clean Workbooks` },
      ],
    },
    {
      title: "What It Still Misses",
      figures: [
        { ...missed(results.companyWording), name: "Of Figures in Company Wording" },
        { ...missed(results.exchanged), name: "Of Exchanged Amounts" },
        { ...missed(results.reworded), name: "Of Reworded Lines" },
        { ...missed(results.inThousands), name: "Of Figures Printed in Thousands" },
      ],
    },
  ],
  note: "Development set. Not yet reviewed by an accountant.",
  page: {
    title: `Why Sampaguita: What It Finds and What It Misses | ${site.name}`,
    description: "How well Sampaguita reads financial statements and finds errors in COA reports of Cagayan, and where its limits are.",
  },
};
