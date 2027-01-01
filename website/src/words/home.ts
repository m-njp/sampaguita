import coverage from "../data/coverage.json";
import results from "../data/performance.json";

const { statements, towns } = coverage;

export const page = {
  title: "Sampaguita: Auditing the Already Audited Reports of Cagayan",
  description: `Sampaguita reads ${statements} financial statements from ${towns.length} towns of Cagayan, checks whether the totals add up, and compares each year with the next report. Built for COA Region 2.`,
};

export const opening = {
  title: "Auditing the Already Audited Reports",
  lead: "Built for and trained on Commission on Audit reports from Region 2.",
  start: "See It Work",
};

export const statement = { title: "Five Real Statements", sheet: "Statement of Financial Position", code: "Python Code" };

export const model = {
  name: "Qwen3 0.6B",
  facts: [`${results.modelLayers} layers`, `${results.millisecondsPerLine} ms per line`],
  millisecondsPerLine: results.millisecondsPerLine,
};

export const neuroSymbolic = {
  title: "What Is Neuro-Symbolic AI?",
  definition: "the subfield of artificial intelligence (AI) that combines neural and symbolic approaches",
  meanings: [
    { term: "Neural", text: "means artificial neural networks, such as deep learning. They learn from data." },
    { term: "Symbolic", text: "means knowledge that is written out in a formal language, such as logic, and worked on with exact steps." },
  ],
  source: { label: "Hitzler et al., National Science Review, 2022", href: "https://pmc.ncbi.nlm.nih.gov/articles/PMC9166567/" },
  printed: "One Line in the Report",
  neural: {
    input: "The Name",
    title: "Neural: Qwen",
    text: "It only sorts the name into the right account, like an automatic sorter.",
  },
  symbolic: {
    input: "The Amount",
    title: "Symbolic: Python",
    text: "It adds the amounts and compares them with the printed total.",
  },
  matches: "Matches the Report",
};

export const places = { title: `${towns.length} Towns of Cagayan`, towns };

export const why = {
  title: "How Sampaguita Came to Life",
  lead: "A personal note from the developer.",
};

export const closing = { title: "Contribute to Sampaguita" };
