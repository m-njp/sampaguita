export const site = {
  name: "Sampaguita",
  tagline: "Built for COA Region 2",
  independence: "Independent. Not affiliated with the Commission on Audit.",
  repository: "https://github.com/m-njp/sampaguita",
  picture: { file: "share.png", width: 1200, height: 630, alt: "Auditing the Already Audited Reports, above a meadow with two sampaguita flowers" },
};

export const notFound = {
  title: "Page Not Found",
  description: "This address does not lead to a page of Sampaguita.",
  back: "Go to Sampaguita",
};

export const creator = { name: "Niño Justin Marcos", bio: "Creator of Sampaguita" };

export const github = { label: "Check on GitHub", href: site.repository };
export const linkedin = { label: "Connect on LinkedIn", href: "https://www.linkedin.com/in/nino-marcos/" };

export const home = import.meta.env.BASE_URL;
export const checkTown = { label: "Check a Town", href: `${home}check-a-town/` };

export const menu = [
  { label: "See It Work", href: `${home}#see-it-work` },
  { ...checkTown, phone: true },
  { label: "Why Sampaguita", href: `${home}why-sampaguita/`, phone: true },
  { label: "Contribute", href: `${home}contribute/` },
];

export const projectLinks = [
  { label: "License", href: `${site.repository}/blob/main/LICENSE` },
  { label: "Report a Problem", href: `${site.repository}/issues` },
];
