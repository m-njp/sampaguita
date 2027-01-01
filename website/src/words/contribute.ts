import { site } from "./site";

const issues = `${site.repository}/issues`;

export const contributePage = {
  title: "Contribute",
  lead: "No accountant has reviewed Sampaguita yet, so that is where I need the most help.",
  ways: [
    { title: "You Know COA Accounting", text: "Tell me which line went to the wrong account.", label: "Open an Issue", href: issues },
    { title: "You Found a Mistake", text: "Send me the town, the year, and what the report prints.", label: "Report It", href: issues },
    { title: "You Write Python", text: "Branch out from testing, then open a pull request.", label: "Read the Guide", href: `${site.repository}/blob/main/CONTRIBUTING.md` },
  ],
  run: {
    title: "Run It on Your Computer",
    lead: "It works on Windows, with Git and Python 3.13.",
    steps: [
      { title: "Get the Code", code: `git clone ${site.repository}.git\ncd sampaguita` },
      { title: "Set It Up", code: ".\\Install.cmd" },
      { title: "Check a Workbook", code: '.\\.venv\\Scripts\\python.exe -B run.py analyse "statements.xlsx"' },
    ],
    copy: "Copy",
    copied: "Copied",
  },
  page: {
    title: `Contribute to ${site.name}: Help Check COA Reports`,
    description: "Help improve Sampaguita as an accountant, a reader or a developer, and check a financial statement on your own computer.",
  },
};
