const $ = (selector) => document.querySelector(selector);
const data = JSON.parse($("#records").textContent);
const mobile = matchMedia("(max-width: 1050px)");
const detail = $("#mobile-case");
const guide = $("#guide");
const reports = $(".reports");
const form = $("#filters");
const pageSize = 10;
let filtered = data;
let page = 0;
let selected = 0;
let sortBy = "year";
let descending = true;

const icon = (name) => `<svg aria-hidden="true"><use href="#i-${name}"/></svg>`;
const entities = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const escape = (value) => String(value).replace(/[&<>"']/g, (character) => entities[character]);
const normalize = (value) => value.replace(/[₱,]/g, "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const pesos = new Intl.NumberFormat("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
function money(value, symbol = true) {
  if (value === null) return "Unverified";
  return (Number(value) < 0 ? "−" : "") + (symbol ? "₱" : "") + pesos.format(Math.abs(Number(value)));
}

function badge(status) {
  const name = escape(status.toLowerCase());
  return `<span class="status ${name}">${icon(name)}${escape(status)}</span>`;
}

function source([label, href]) {
  const type = href.startsWith("https:") ? "Web" : href.includes(".pdf#") ? "PDF" : "XLSX";
  const title = decodeURI(href.split("/").pop());
  return `<a class="source" href="${escape(href)}" target="_blank" rel="noopener" title="${escape(title)}">
    <small class="${type === "PDF" ? "pdf" : ""}">${type}</small>${escape(label)}${icon("external")}</a>`;
}

function fundEntries(states) {
  const entries = states.map((state, index) => {
    const recorded = state === "Recorded";
    return `<div>${index ? "Trust Fund" : "General Fund"}
      <span class="status ${recorded ? "explained" : "unresolved"}">
        ${icon(recorded ? "explained" : "missing")}${escape(state)}</span></div>`;
  });
  return `<div class="flow">${entries.join(icon("next"))}</div>`;
}

function evidence(item) {
  const figures = item.figures.map(([label, value]) =>
    `<div><dt>${escape(label)}</dt><dd>${escape(money(value))}</dd></div>`).join("");
  return `<div class="bar"><h2>${icon("report")}Finding Details</h2>${badge(item.status)}
    ${mobile.matches ? '<button class="square" aria-label="Close details">' + icon("close") + '</button>' : ""}</div>
    <div class="case-body">
      <div class="case-heading"><h2>${escape(item.town)}</h2><span class="year">FY ${escape(item.year)}</span></div>
      <div class="case-title">${escape(item.title)}</div>
      <div class="case-value">${escape(money(item.amount))}</div>
      ${item.flow ? fundEntries(item.flow) : `<dl>${figures}</dl>`}
      <h3 class="explained">${icon("explained")}Proven</h3><p>${escape(item.proven)}</p>
      ${item.reason ? '<h3 class="inferred">' + icon("inferred") + 'Possible Explanation</h3><p>' + escape(item.reason) + '</p>' : ""}
      <h3 class="unresolved">${icon("unresolved")}Still Open</h3><p>${escape(item.open)}</p>
    </div>
    ${item.sources.length ? '<section class="sources"><h3>Sources</h3>' + item.sources.map(source).join("") + "</section>" : ""}`;
}

function selectRow(index, open = true) {
  selected = index;
  document.querySelectorAll("#rows tr").forEach((row) => {
    const current = Number(row.dataset.index) === index;
    row.classList.toggle("active", current);
    row.querySelector("button").setAttribute("aria-pressed", current);
  });
  const item = filtered[index];
  $("#inspector").hidden = !item;
  if (!item) return;
  if (!mobile.matches) {
    $("#inspector").innerHTML = evidence(item);
  } else if (open) {
    detail.innerHTML = evidence(item);
    detail.querySelector("button").onclick = () => detail.close();
    detail.showModal();
    detail.scrollTop = 0;
  }
}

function render() {
  const start = page * pageSize;
  const end = Math.min(start + pageSize, filtered.length);
  $("#empty").hidden = filtered.length !== 0;
  $("#range").textContent = end ? `${start + 1} to ${end} of ${filtered.length}` : "";
  $("#previous").disabled = page === 0;
  $("#next").disabled = end >= filtered.length;
  $("#rows").innerHTML = filtered.slice(start, end).map((item, offset) => {
    const title = item.kind === "Fund Transfer" ? item.kind : item.title;
    return `<tr data-index="${start + offset}">
      <td><button class="town" aria-label="${escape([item.town, item.year, title].join(", "))}">${escape(item.town)}</button>
        <span class="mobile">${escape(title)}</span></td>
      <td>${escape(item.year)}</td><td>${escape(title)}</td>
      <td class="numeric">${escape(money(item.amount, false))}<span class="mobile">${badge(item.status)}</span></td>
      <td>${badge(item.status)}</td></tr>`;
  }).join("");
  selectRow(start, false);
}

function update() {
  const terms = normalize($("#query").value).replace(/\brevenue\b/g, "income").trim().split(/\s+/);
  filtered = data.filter((item) => {
    const search = normalize([item.region, item.town, item.year, item.kind, item.title, item.amount, ...item.figures.map(([label]) => label)].join(" "));
    return terms.every(term => search.includes(term))
      && ["region", "year", "kind", "status"].every(key => !$("#" + key).value || $("#" + key).value === String(item[key]));
  });
  filtered.sort((a, b) => {
    if (a[sortBy] === null || b[sortBy] === null) return (a[sortBy] === null) - (b[sortBy] === null);
    const difference = sortBy === "town" ? a.town.localeCompare(b.town) : a[sortBy] - b[sortBy];
    return descending ? -difference : difference;
  });
  document.querySelectorAll("[data-sort]").forEach(button => {
    button.parentElement.removeAttribute("aria-sort");
    button.querySelector("svg")?.remove();
    if (button.dataset.sort === sortBy) {
      button.parentElement.setAttribute("aria-sort", descending ? "descending" : "ascending");
      button.insertAdjacentHTML("beforeend", icon("sort"));
    }
  });
  page = 0;
  render();
}

for (const name of ["region", "year", "kind", "status"]) {
  const options = [...new Set(data.map(row => row[name]))];
  if (name !== "year") options.sort();
  for (const value of options) $("#" + name).add(new Option(value, value));
}
form.oninput = update;
form.onsubmit = event => event.preventDefault();
form.onreset = () => {
  sortBy = "year";
  descending = true;
  setTimeout(update, 0);
};
document.querySelectorAll("[data-sort]").forEach(button => {
  button.onclick = () => {
    const key = button.dataset.sort;
    descending = key === sortBy ? !descending : key !== "town";
    sortBy = key;
    update();
  };
});
$("#previous").onclick = () => { page--; render(); };
$("#next").onclick = () => { page++; render(); };
$("#rows").onclick = event => {
  const row = event.target.closest("tr");
  if (!row) return;
  row.querySelector("button").focus({preventScroll: true});
  selectRow(Number(row.dataset.index));
};
mobile.onchange = () => { detail.close(); selectRow(selected, false); };
$("#guide-open").onclick = () => guide.showModal();
$("#guide button").onclick = () => guide.close();
document.addEventListener("click", event => {
  if (!reports.contains(event.target)) reports.open = false;
  if (event.target === detail || event.target === guide) event.target.close();
});
reports.addEventListener("focusout", event => {
  if (event.relatedTarget && !reports.contains(event.relatedTarget)) reports.open = false;
});
document.addEventListener("keydown", event => {
  if (guide.open || detail.open) return;
  if (reports.open && reports.contains(event.target) && ["ArrowDown","ArrowUp","Home","End"].includes(event.key)) {
    event.preventDefault();
    const links = [...reports.querySelectorAll("a")];
    const current = links.indexOf(event.target);
    if (event.key === "Home") links[0].focus();
    else if (event.key === "End") links.at(-1).focus();
    else if (event.key === "ArrowUp") links.at(current <= 0 ? -1 : current - 1).focus();
    else links[(current + 1) % links.length].focus();
  }
  if (event.key === "Escape" && reports.open) {
    reports.open = false;
    $("summary").focus();
  }
  if (event.key === "/" && !event.ctrlKey && !event.metaKey && event.target !== $("#query")) {
    event.preventDefault();
    $("#query").focus();
  }
  if (event.target.matches(".town") && ["ArrowUp","ArrowDown"].includes(event.key)) {
    event.preventDefault();
    const row = event.target.closest("tr");
    const adjacent = event.key === "ArrowDown" ? row.nextElementSibling : row.previousElementSibling;
    if (adjacent) adjacent.querySelector("button").click();
  }
});
update();
