// Shared by every dashboard page: page sections as tabs, and the Reports menu.
(() => {
  const article = document.querySelector("main > article");

  // Tabs: the part before the first h2 stays as the page summary; each h2 starts a tab.
  const headings = article ? [...article.children].filter((child) => child.tagName === "H2") : [];
  const panels = [];
  if (headings.length >= 2) {
    const style = article.querySelector("[data-tab-style]")?.dataset.tabStyle ?? "";
    const tabBar = document.createElement("div");
    tabBar.className = `tabs ${style}`.trim();
    tabBar.setAttribute("role", "tablist");
    headings[0].before(tabBar);
    headings.forEach((heading, index) => {
      const panel = document.createElement("section");
      const slug = heading.dataset.slug ?? heading.textContent.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
      panel.className = "tab-panel";
      panel.id = `tab-${slug}`;
      panel.setAttribute("role", "tabpanel");
      heading.before(panel);
      let node = heading;
      while (node && !(node !== heading && node.tagName === "H2")) {
        const next = node.nextElementSibling;
        panel.append(node);
        node = next;
      }
      const button = document.createElement("button");
      button.type = "button";
      button.setAttribute("role", "tab");
      button.setAttribute("aria-controls", panel.id);
      button.innerHTML = heading.dataset.tab ?? heading.innerHTML;
      if (heading.dataset.active !== undefined) button.classList.add("active-version");
      tabBar.append(button);
      panels.push({ panel, button, slug });
    });
    const select = (chosen, focus = false) => {
      for (const entry of panels) {
        const current = entry === chosen;
        entry.panel.hidden = !current;
        entry.button.setAttribute("aria-selected", current);
        entry.button.tabIndex = current ? 0 : -1;
      }
      history.replaceState(null, "", `${location.search}#${chosen.slug}`);
      if (focus) chosen.button.focus();
    };
    panels.forEach((entry) => { entry.button.onclick = () => select(entry); });
    tabBar.addEventListener("keydown", (event) => {
      const current = panels.findIndex(({ button }) => button === document.activeElement);
      if (current < 0 || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      const target = { ArrowLeft: current - 1, ArrowRight: current + 1, Home: 0, End: panels.length - 1 }[event.key];
      select(panels[(target + panels.length) % panels.length], true);
    });
    const fromHash = panels.find(({ slug }) => slug === location.hash.slice(1));
    const defaultTab = panels.find(({ button }) => button.classList.contains("active-version"));
    select(fromHash ?? defaultTab ?? panels[0]);
  }

  const menu = document.querySelector(".reports");
  document.addEventListener("click", (event) => { if (menu?.open && !menu.contains(event.target)) menu.open = false; });
  document.addEventListener("keydown", (event) => { if (event.key === "Escape" && menu?.open) { menu.open = false; menu.querySelector("summary").focus(); } });
})();
