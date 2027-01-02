(() => {
  const find = (name) => document.getElementById(name);
  const shapes = {
    running: '<path d="M21 12a9 9 0 1 1-6-8.5"/>',
    done: '<path d="m4 12 6 6L20 6"/>',
    failed: '<path d="M6 6l12 12M18 6 6 18"/>',
    stopped: '<path d="M6 12h12"/>',
  };
  const words = { running: "Running", done: "Done", failed: "Failed", stopped: "Stopped" };
  const few = 8;
  const pesos = new Intl.NumberFormat("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  let steps = [];
  let gaps = [];
  let gapText = "null";
  let chosen = null;
  let followsNewest = true;
  let allSteps = false;
  let shownGaps = 12;
  let chosenGap = 0;
  let laptop = { card: null, heat: [] };
  let own = { card: null, heat: [] };

  const make = (name, text, className) => {
    const element = document.createElement(name);
    if (text) element.textContent = text;
    if (className) element.className = className;
    return element;
  };

  const lasted = (step) => {
    const seconds = Math.max(0, Math.round((step.ended ?? Date.now() / 1000) - step.started));
    if (seconds < 60) return `${seconds}s`;
    if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
    return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
  };

  const row = (name, fact, pressed, press, mark) => {
    const item = make("li");
    const button = make("button", "", mark ?? "");
    button.type = "button";
    button.title = name;
    button.setAttribute("aria-pressed", String(pressed));
    const icon = make("span");
    if (mark) {
      icon.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${shapes[mark]}</svg>`;
      button.setAttribute("aria-label", `${name}, ${words[mark]}, ${fact}`);
    }
    button.append(icon, make("span", name, "name"), make("span", fact, "fact"));
    button.addEventListener("click", press);
    item.append(button);
    return item;
  };

  const drawSteps = () => {
    const open = allSteps ? steps : steps.slice(0, few);
    const focused = document.activeElement?.closest("#step-list li");
    const place = focused ? [...focused.parentNode.children].indexOf(focused) : -1;
    find("step-list").replaceChildren(
      ...open.map((step) =>
        row(step.title, step.colab ? `Colab, ${lasted(step)}` : lasted(step), step.id === chosen, () => {
          chosen = step.id;
          followsNewest = step.id === steps[0].id;
          drawSteps();
          readLog(true);
        }, step.state),
      ),
    );
    if (place >= 0) find("step-list").children[place]?.querySelector("button").focus();
    find("step-more").hidden = steps.length <= few;
    find("step-more").textContent = allSteps ? "Show Less" : `Show ${steps.length - few} More`;
    find("step-none").hidden = steps.length > 0;
    find("step-open").hidden = !steps.length;
    const step = steps.find((item) => item.id === chosen);
    if (!step) return;
    find("step-title").textContent = step.title;
    find("step-time").textContent = `${words[step.state]}${step.colab ? " on Colab" : ""}, ${lasted(step)}`;
    find("step-command").textContent = step.command;
  };

  const drawLoss = (text) => {
    const points = [...text.matchAll(/step (\d+)\/(\d+) loss ([\d.]+)/g)].map((match) => match.slice(1).map(Number));
    find("step-loss").hidden = points.length < 2;
    if (points.length < 2) return;
    const last = points.at(-1);
    const losses = points.map((point) => point[2]);
    const top = Math.max(...losses);
    const bottom = Math.min(...losses);
    find("loss-words").textContent = `Step ${last[0].toLocaleString()} of ${last[1].toLocaleString()}, error ${last[2].toFixed(3)}, started at ${losses[0].toFixed(3)}`;
    find("loss-line").setAttribute(
      "points",
      points.map((point, index) => `${(index / (points.length - 1)) * 600},${5 + (1 - (point[2] - bottom) / (top - bottom || 1)) * 80}`).join(" "),
    );
  };

  const drawHeat = () => {
    const { card, heat } = own.card ? own : laptop;
    const step = own.card && steps.find((item) => item.id === chosen);
    const where = step?.colab ? "Colab" : "This laptop";
    const panel = find("card-heat");
    panel.hidden = !card;
    if (!card) return;
    const room = card.room === null ? null : Math.round(card.room);
    const hot = card.slowing || (room !== null && room <= 5);
    panel.classList.toggle("hot", hot);
    find("heat-now").textContent = `${Math.round(card.heat)} °C`;
    find("heat-words").textContent = [
      where,
      card.name,
      step?.ended
        ? "last reading"
        : card.slowing
          ? "too hot, slowing down"
          : room !== null && (room > 0 ? `${room}° below its limit` : "at its limit"),
    ].filter(Boolean).join(", ");
    const gigabytes = (value) => (value / 1024).toFixed(1);
    find("heat-facts").textContent = [
      card.busy !== null && `${card.busy}% busy`,
      card.used !== null && card.total !== null && `${gigabytes(card.used)} of ${gigabytes(card.total)} GB`,
      card.power !== null && `${Math.round(card.power)} W`,
    ].filter(Boolean).join(", ");
    const first = heat[0][0];
    const span = heat.at(-1)[0] - first || 1;
    const degrees = heat.map((reading) => reading[1]);
    const highest = Math.max(90, ...degrees);
    const lowest = Math.min(30, ...degrees);
    find("heat-line").setAttribute("points", heat.map(([moment, value]) => `${((moment - first) / span) * 600},${5 + ((highest - value) / (highest - lowest)) * 60}`).join(" "));
    const minutes = Math.max(1, Math.round(span / 60));
    find("heat-before").textContent = `Hottest in the last ${minutes === 1 ? "minute" : `${minutes} minutes`}: ${Math.round(Math.max(...degrees))} °C. The line runs from ${Math.round(lowest)} to ${Math.round(highest)} °C.`;
  };

  const readLog = async (fresh) => {
    if (!chosen) return;
    const wanted = chosen;
    const { text, card, heat } = await (await fetch(`/log?step=${wanted}`)).json();
    if (wanted !== chosen) return;
    own = { card, heat };
    drawHeat();
    const output = find("step-output");
    const atEnd = fresh || output.scrollHeight - output.scrollTop - output.clientHeight < 40;
    if (output.textContent !== text) output.textContent = text;
    if (atEnd) output.scrollTop = output.scrollHeight;
    drawLoss(text);
  };

  const sumRow = (name, detail, amount, className) => {
    const line = make("tr", "", className);
    const first = make("td", name);
    if (detail) first.append(make("small", detail));
    line.append(first, make("td", amount));
    return line;
  };

  const drawGaps = () => {
    const kind = find("gap-kind").value;
    const some = gaps.filter((gap) => kind === "All" || gap.answer === kind);
    find("gap-list").replaceChildren(
      ...some.slice(0, shownGaps).map((gap, index) =>
        row(`${gap.town} ${gap.year}, ${gap.line}`, `₱${(Math.abs(gap.gap) / 1e6).toFixed(1)}M`, index === chosenGap, () => {
          chosenGap = index;
          drawGaps();
        }),
      ),
    );
    find("gap-more").hidden = some.length <= shownGaps;
    find("gap-more").textContent = `Show ${Math.min(12, some.length - shownGaps)} More of ${some.length}`;
    find("gap-none").hidden = gaps.length > 0;
    const gap = some[chosenGap];
    const open = find("gap-open");
    open.hidden = !gap;
    if (!gap) return;
    const head = make("div", "", "live-head");
    head.append(make("h2", `${gap.town} ${gap.year}, ${gap.line}`), make("span", gap.answer, "quiet"));
    const table = make("table", "", "gap-sum");
    const body = make("tbody");
    body.append(sumRow("In the workbook", gap.workbookPlace, pesos.format(gap.workbook)));
    for (const term of gap.terms) body.append(sumRow(term.caption, term.place, `${term.sign < 0 ? "−" : "+"} ${pesos.format(Math.abs(term.amount))}`, "found"));
    if (Math.abs(gap.left) > 0.05) body.append(sumRow("Still missing", "", pesos.format(gap.left)));
    body.append(sumRow("In the Executive Summary", gap.summaryPlace, pesos.format(gap.summary), "total"));
    table.append(body);
    open.replaceChildren(head, table);
    if (gap.note) open.append(make("p", gap.note, "quiet"));
  };

  const readGaps = async () => {
    const text = await (await fetch("/gaps")).text();
    if (text === gapText) return;
    gapText = text;
    gaps = JSON.parse(text) ?? [];
    const before = find("gap-kind").value;
    const counts = gaps.reduce((sums, gap) => sums.set(gap.answer, (sums.get(gap.answer) ?? 0) + 1), new Map());
    find("gap-kind").replaceChildren(
      ...[["All", gaps.length], ...counts].map(([name, count]) => {
        const option = make("option", `${name} (${count})`);
        option.value = name;
        return option;
      }),
    );
    if (before === "All" || counts.has(before)) find("gap-kind").value = before;
    drawGaps();
  };

  const update = async () => {
    try {
      const found = await (await fetch("/steps")).json();
      steps = found.steps;
      if (steps.length && (followsNewest || !chosen)) chosen = steps[0].id;
      laptop = { card: found.card, heat: found.heat };
      drawSteps();
      await readLog(false);
      drawHeat();
      find("live-card").textContent = find("card-heat").hidden ? "No reading from the graphics card" : "";
      await readGaps();
    } catch {
      find("live-card").textContent = "Not connected. Start run.py live";
    }
    setTimeout(update, 2000);
  };

  find("step-more").addEventListener("click", () => {
    allSteps = !allSteps;
    drawSteps();
  });
  find("gap-more").addEventListener("click", () => {
    shownGaps += 12;
    drawGaps();
  });
  find("gap-kind").addEventListener("change", () => {
    chosenGap = 0;
    shownGaps = 12;
    drawGaps();
  });
  for (const button of document.querySelectorAll("[data-view]")) {
    button.addEventListener("click", () => {
      for (const other of document.querySelectorAll("[data-view]")) {
        other.setAttribute("aria-pressed", String(other === button));
        find(`view-${other.dataset.view}`).hidden = other !== button;
      }
    });
  }
  update();
})();
