// Where to Look: press a square, read what is odd, and open the cell.
(() => {
  const reports = JSON.parse(document.querySelector("#look-data").textContent);
  const map = document.querySelector("#look-map");
  const side = document.querySelector("#look-side");
  const detail = document.querySelector("#look-detail");
  const sheet = document.querySelector("#look-sheet");
  const save = document.querySelector("#look-save");
  const switches = [...document.querySelectorAll("[data-region]")];
  const narrow = matchMedia("(max-width: 900px)");
  const storeName = "sampaguita-look-answers";
  const looks = { "Very Unusual": "very", "Unusual": "odd", "As Expected": "usual", "Can't Tell": "unread" };
  const answerNames = [["check", "Worth Checking"], ["fine", "Has a Good Reason"]];
  const firstOthers = 4;
  let answers = {};
  let region = switches[0].dataset.region;
  let open = null;

  try { answers = JSON.parse(localStorage.getItem(storeName)) ?? {}; } catch { answers = {}; }

  const element = (tag, properties = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), properties);
    node.append(...children);
    return node;
  };
  const shape = (tag, attributes = {}, text = "") => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
    node.textContent = text;
    return node;
  };
  const plural = (count, one, many) => `${count} ${count === 1 ? one : many}`;
  const ranked = () => reports.filter(report => report.region === region && report.order !== null).sort((first, second) => first.order - second.order);

  function spoken(report) {
    const parts = [`${report.town} ${report.year}`, report.level];
    if (report.leads.length) parts.push(plural(report.leads.length, "thing to look at", "things to look at"));
    if (report.proven.length) parts.push(plural(report.proven.length, "proven error", "proven errors"));
    return parts.join(", ");
  }

  function square(report) {
    const button = element("button", {
      type: "button", title: spoken(report), textContent: report.leads.length || "",
      className: `square ${looks[report.level]}${report.proven.length ? " proven" : ""}`,
    });
    button.setAttribute("aria-label", spoken(report));
    button.setAttribute("aria-pressed", String(report === open));
    button.dataset.key = `${report.town}|${report.year}`;
    button.tabIndex = report === open ? 0 : -1;
    button.addEventListener("click", () => show(report, true));
    return button;
  }

  function drawMap() {
    const mine = reports.filter(report => report.region === region);
    const years = [...new Set(mine.map(report => report.year))].sort();
    const towns = [...new Set(mine.map(report => report.town))].sort((first, second) => first.localeCompare(second));
    const find = new Map(mine.map(report => [`${report.town}|${report.year}`, report]));
    map.style.setProperty("--years", years.length);
    map.parentElement.classList.toggle("one-year", years.length === 1);
    const head = element("tr", {}, element("th", { scope: "col", textContent: "Town" }), ...years.map(year => element("th", { scope: "col", ariaLabel: year },
      element("span", { textContent: String(year).slice(0, 2) }), String(year).slice(2))));
    const rows = towns.map(town => element("tr", {}, element("th", { scope: "row", textContent: town }), ...years.map(year => {
      const report = find.get(`${town}|${year}`);
      return element("td", {}, ...(report ? [square(report)] : []));
    })));
    map.replaceChildren(element("thead", {}, head), element("tbody", {}, ...rows));
    if (!map.querySelector(".square[tabindex='0']")) map.querySelector(".square").tabIndex = 0;
  }

  function chart(lead, year) {
    if (lead.history.length < 3) return [];
    const width = 400, height = 170, left = 14, right = 14, top = 26, bottom = 26;
    const range = lead.expected && lead.history.some(([when]) => when === year) ? lead.expected : null;
    const amounts = [0, ...lead.history.map(([, amount]) => amount), ...(range ? [range.low, range.high] : [])];
    const least = Math.min(...amounts), most = Math.max(...amounts);
    const first = lead.history[0][0], last = lead.history.at(-1)[0];
    const across = when => left + (when - first) / (last - first || 1) * (width - left - right);
    const up = amount => height - bottom - (amount - least) / (most - least || 1) * (height - top - bottom);
    const words = lead.history.map(([when, , text]) => `${when}: ${text}`).join(", ");
    const picture = shape("svg", { class: "look-chart", viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": `${lead.title} by year. ${words}` });
    picture.append(shape("line", { class: "base", x1: left, x2: width - right, y1: up(0), y2: up(0) }));
    if (range) picture.append(shape("line", { class: "range", x1: across(year), x2: across(year), y1: up(range.low), y2: up(range.high) }));
    picture.append(shape("polyline", { class: "line", points: lead.history.map(([when, amount]) => `${across(when)},${up(amount)}`).join(" ") }));
    for (const [when, amount, text] of lead.history) {
      const point = shape("circle", { class: when === year ? "this" : "", cx: across(when), cy: up(amount), r: when === year ? 6 : 4.5 });
      point.append(shape("title", {}, `${when}: ${text}`));
      picture.append(point);
      const anchor = when === first ? "start" : when === last ? "end" : "middle";
      const edge = when === first ? 0 : when === last ? width : across(when);
      if (when === year || ((when === first || when === last) && Math.abs(across(when) - across(year)) > 34)) {
        picture.append(shape("text", { class: when === year ? "now" : "", x: edge, y: height - 6, "text-anchor": anchor }, when));
      }
      if (when === year) {
        const isBelowRange = range && amount < range.low;
        const beside = when === first ? [across(when) + 12, "start"] : [across(when) - 12, "end"];
        const [x, where] = isBelowRange ? beside : [edge, anchor];
        picture.append(shape("text", { class: "now", x, y: isBelowRange ? up(amount) + 4 : Math.max(up(amount) - 12, 12), "text-anchor": where }, text));
      }
    }
    const out = [picture];
    if (range) out.push(element("p", { className: "look-range" }, element("i"), `Usual for ${year}: ${range.words[0]} to ${range.words[1]}`));
    return out;
  }

  const list = (title, entries) => entries.length ? [element("h4", { textContent: title }), element("ul", { className: "look-rows" }, ...entries)] : [];
  const printed = rows => list("Where It Is Printed", rows.map(row => element("li", {},
    element("span", { textContent: row.page }), element("b", { textContent: row.amount }),
    element("small", {}, `${row.where}. `, element("a", { href: row.href, target: "_blank", rel: "noopener", textContent: "Open the Workbook" })))));

  function answer(lead) {
    const buttons = answerNames.map(([key, name]) => {
      const button = element("button", { type: "button", textContent: name });
      button.setAttribute("aria-pressed", String(answers[lead.id]?.answer === key));
      button.addEventListener("click", () => {
        if (answers[lead.id]?.answer === key) delete answers[lead.id];
        else answers[lead.id] = { answer: key, kinds: lead.kinds };
        try { localStorage.setItem(storeName, JSON.stringify(answers)); } catch { /* the answers stay on this page */ }
        for (const [position, other] of buttons.entries()) other.setAttribute("aria-pressed", String(answers[lead.id]?.answer === answerNames[position][0]));
        showSave();
      });
      return button;
    });
    return element("div", { className: "look-answers", role: "group", ariaLabel: "Your answer" }, ...buttons);
  }

  function body(lead, year) {
    const [first, ...others] = lead.clues;
    return [
      element("p", { className: "say", textContent: first.text }),
      ...others.map(clue => element("p", { textContent: clue.text })),
      ...chart(lead, year),
      ...printed(lead.rows),
      ...list("Lines That Moved the Same Way", lead.moved.map(line => element("li", {}, element("span", { textContent: line.name }), element("b", { textContent: line.amount })))),
      element("h4", { textContent: "It Could Be Innocent" }),
      element("ul", {}, ...lead.reasons.map(reason => element("li", { textContent: reason }))),
      answer(lead),
    ];
  }

  function fold(lead, year) {
    const box = element("details", {}, element("summary", {}, element("b", { textContent: lead.title }), lead.clues[0].name));
    box.addEventListener("toggle", () => { if (box.open && box.children.length === 1) box.append(...body(lead, year)); });
    return box;
  }

  function step() {
    const order = ranked();
    if (!order.some(report => report !== open)) return "";
    const position = order.indexOf(open);
    const button = element("button", { type: "button", textContent: "Next Lead" });
    button.addEventListener("click", () => show(order[(position + 1) % order.length], true));
    return button;
  }

  function provenErrors(report) {
    const review = document.querySelector("#look").dataset.review;
    const box = element("div", { className: "look-proven" }, element("h3", { textContent: "Proven Errors" }));
    const [short, full] = [report.proven.filter(error => !error.text), report.proven.filter(error => error.text)];
    for (const error of full) box.append(element("details", { open: error === full[0] }, element("summary", {}, element("b", { textContent: error.title })), element("p", { textContent: error.text }), ...printed(error.rows)));
    if (short.length) box.append(element("ul", {}, ...short.map(error => element("li", { textContent: error.title }))));
    if (review) box.append(element("p", {}, element("a", { href: review, textContent: "Open the Discrepancy Review" })));
    return box;
  }

  function likelyLines(report) {
    return element("div", { className: "look-more" }, element("details", {},
      element("summary", {}, element("b", { textContent: "Likely, Please Check" }), plural(report.likely.length, "line with wording Sampaguita does not know", "lines with wording Sampaguita does not know")),
      element("p", { textContent: "A suggested meaning is not a finding and is not used in any total. Check it in the workbook." }),
      element("ul", { className: "look-rows" }, ...report.likely.map(line => element("li", {},
        element("span", { textContent: `${line.caption}: likely ${line.meaning.charAt(0).toLowerCase()}${line.meaning.slice(1)}` }),
        element("small", {}, `${line.where}. `, element("a", { href: line.href, target: "_blank", rel: "noopener", textContent: "Open the Workbook" })))))));
  }

  function fill(report) {
    const top = element("div", { className: "look-top" },
      element("div", {}, element("h2", { textContent: `${report.town} ${report.year}`, tabIndex: -1 }),
        element("span", { className: "level" }, element("i", { className: `square ${looks[report.level]}` }), report.level)), step());
    const close = element("button", { type: "button", className: "look-close", textContent: "Close" });
    close.addEventListener("click", () => sheet.close());
    top.append(close);
    const [first, ...others] = report.leads;
    const parts = [top];
    const isSumFirst = report.proven.some(error => error.gap);
    if (isSumFirst) parts.push(provenErrors(report));
    if (first) parts.push(element("h3", { textContent: first.title }), ...body(first, report.year));
    else if (report.level !== "As Expected") parts.push(element("p", { textContent: "There is too little to compare this report with." }));
    else if (!report.proven.length) parts.push(element("p", { textContent: "Nothing here stands out." }));
    if (others.length) {
      const more = element("div", { className: "look-more" }, element("h3", { textContent: "Also in This Report" }), ...others.slice(0, firstOthers).map(lead => fold(lead, report.year)));
      if (others.length > firstOthers) {
        const button = element("button", { type: "button", textContent: `Show ${others.length - firstOthers} More` });
        button.addEventListener("click", () => button.replaceWith(...others.slice(firstOthers).map(lead => fold(lead, report.year))));
        more.append(button);
      }
      parts.push(more);
    }
    if (report.proven.length && !isSumFirst) parts.push(provenErrors(report));
    if (report.likely.length) parts.push(likelyLines(report));
    detail.replaceChildren(...parts);
  }

  function show(report, pressed) {
    open = report;
    for (const button of map.querySelectorAll(".square")) {
      const isOpen = button.dataset.key === `${report.town}|${report.year}`;
      button.setAttribute("aria-pressed", String(isOpen));
      button.tabIndex = isOpen ? 0 : -1;
    }
    fill(report);
    side.scrollTop = 0;
    if (narrow.matches && pressed) {
      sheet.append(detail);
      if (!sheet.open) sheet.showModal();
      sheet.scrollTop = 0;
      detail.querySelector("h2").focus({ preventScroll: true });
    }
  }

  function showSave() { save.hidden = !Object.keys(answers).length; }

  function draw() {
    for (const button of switches) button.setAttribute("aria-pressed", String(button.dataset.region === region));
    open = ranked()[0] ?? reports.find(report => report.region === region);
    drawMap();
    show(open, false);
  }

  map.addEventListener("keydown", event => {
    const moves = { ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [-1, 0], ArrowDown: [1, 0] };
    const move = moves[event.key];
    const cell = event.target.closest("td");
    if (!move || !cell) return;
    event.preventDefault();
    const rows = [...map.tBodies[0].rows];
    let row = rows.indexOf(cell.parentElement), column = cell.cellIndex, next = null;
    while (!next) {
      row += move[0];
      column += move[1];
      const target = rows[row]?.cells[column];
      if (!target || column < 1) return;
      next = target.querySelector("button");
    }
    event.target.tabIndex = -1;
    next.tabIndex = 0;
    next.focus();
  });
  for (const button of switches) button.addEventListener("click", () => { region = button.dataset.region; draw(); });
  sheet.addEventListener("click", event => { if (event.target === sheet) sheet.close(); });
  sheet.addEventListener("close", () => {
    side.append(detail);
    map.querySelector(".square[aria-pressed='true']")?.focus({ preventScroll: true });
  });
  save.addEventListener("click", () => {
    const records = Object.entries(answers).map(([id, entry]) => ({ id, ...entry }));
    const link = element("a", { download: "sampaguita-look-answers.json" });
    link.href = URL.createObjectURL(new Blob([JSON.stringify(records, null, 1)], { type: "application/json" }));
    link.click();
    URL.revokeObjectURL(link.href);
  });

  showSave();
  draw();
})();
