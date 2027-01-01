// Municipality Profile: every finding, row and case about one place, one tab per page, in menu order.
(() => {
  const data = JSON.parse(document.getElementById("profile-data").textContent);
  const root = document.getElementById("profile-root");
  const entities = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (character) => entities[character]);
  const pesos = new Intl.NumberFormat("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const money = (value) => value === null ? "Unverified" : (Number(value) < 0 ? "−₱" : "₱") + pesos.format(Math.abs(Number(value)));
  const slug = (text) => text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

  const place = new URLSearchParams(location.search).get("place") ?? "";
  const known = data.places.find(({ name }) => name === place);

  if (!known) {
    const groups = new Map();
    for (const entry of data.places) {
      const label = entry.region === "Region I" ? `Region I, ${entry.province}` : entry.region;
      if (!groups.has(label)) groups.set(label, []);
      groups.get(label).push(entry);
    }
    const count = (name) => Object.values(data.byPlace[name] ?? {}).reduce((total, items) => total + items.length, 0);
    root.outerHTML = ""
      + [...groups].map(([label, members]) => `<h3>${escape(label)}</h3>
      <div class="place-grid">${members.map((entry) => `<a href="?place=${encodeURIComponent(entry.name)}">
        ${escape(entry.region === "Region I" ? entry.name.split(" (")[0] : entry.name)}<small>${escape(count(entry.name))}</small></a>`).join("")}</div>`).join("");
    return;
  }

  const byPage = data.byPlace[known.name] ?? {};
  const pages = data.pages.filter(({ href }) => byPage[href]?.length);
  const link = (href, section = "") => `${href}${section ? "#" + slug(section) : ""}`;

  function findings(items) {
    const rows = items.map((item) => `<tr><td>${escape(item.year)}</td><td>${escape(item.title)}</td><td>${escape(item.findingKind)}</td>
      <td>${escape(money(item.amount))}</td><td><span class="status-chip ${escape(item.status.toLowerCase())}">${escape(item.status)}</span></td></tr>`).join("");
    return `<div><table><thead><tr><th>FY</th><th>Finding</th><th>Type</th><th>Amount</th><th>Explanation</th></tr></thead>
      <tbody>${rows}</tbody></table></div><p class="open-link"><a href="${escape(link("Findings.html"))}">Open in the Discrepancy Review</a> for figures and sources.</p>`;
  }

  function sections(href, items) {
    const bySection = new Map();
    for (const item of items) {
      if (!bySection.has(item.section)) bySection.set(item.section, []);
      bySection.get(item.section).push(item);
    }
    return [...bySection].map(([section, entries]) => {
      const heading = section ? `<h3>${escape(section)}</h3>` : "";
      const rows = entries.filter(({ kind }) => kind === "row");
      const cases = entries.filter(({ kind }) => kind === "case");
      const tables = new Map();
      for (const row of rows) {
        const key = row.header.join("\u0001");
        if (!tables.has(key)) tables.set(key, { header: row.header, rows: [] });
        tables.get(key).rows.push(row.cells);
      }
      const tableHtml = [...tables.values()].map(({ header, rows: bodyRows }) => `<div><table>
        ${header.length ? `<thead><tr>${header.map((cell) => `<th>${escape(cell)}</th>`).join("")}</tr></thead>` : ""}
        <tbody>${bodyRows.map((cells) => `<tr>${cells.map((cell) => `<td>${escape(cell)}</td>`).join("")}</tr>`).join("")}</tbody>
        </table></div>`).join("");
      const caseHtml = cases.length ? `<div class="profile-cases">${cases.map((item) => `<details><summary>${escape(item.summary)}</summary>
        <p>${escape(item.body)}${item.body.length >= 600 ? "…" : ""}</p></details>`).join("")}</div>` : "";
      return heading + tableHtml + caseHtml + `<p class="open-link"><a href="${escape(link(href, section))}">Open on the page</a></p>`;
    }).join("");
  }

  root.outerHTML = `<div class="profile-heading"><h2>${escape(known.name)}</h2>
      <span>${escape(known.region === "Region I" ? "Region I, " + known.province : known.region)}</span></div>`
    + (pages.length ? pages.map(({ href, label }) => `<h2 data-slug="${escape(slug(label))}" data-tab="${escape(label)} <span class='count'>${escape(byPage[href].length)}</span>">${escape(label)}</h2>`
      + (href === "Findings.html" ? findings(byPage[href]) : sections(href, byPage[href]))).join("")
      : `<p>No page mentions ${escape(known.name)} yet.</p>`);
})();
