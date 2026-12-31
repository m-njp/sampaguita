(() => {
  const questions = JSON.parse(document.querySelector("#ask-data").textContent);
  const body = document.querySelector("#ask-body");
  const count = document.querySelector("#ask-count");
  const progress = document.querySelector("#ask-progress");
  const switches = [...document.querySelectorAll("[data-kind]")];
  const storeName = "sampaguita-answers";
  const kinds = [...new Set(questions.map(question => question.kind))];
  let answers = {};
  let kind = kinds[0];
  let showAll = false;
  const place = {};

  try { answers = JSON.parse(localStorage.getItem(storeName)) ?? {}; } catch { answers = {}; }

  const mine = () => questions.filter(question => question.kind === kind);
  const element = (tag, properties = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), properties);
    node.append(...children);
    return node;
  };
  const keep = () => {
    try { localStorage.setItem(storeName, JSON.stringify(answers)); } catch { /* the answers stay on this page */ }
  };

  function firstOpen() {
    const list = mine();
    const open = list.findIndex(question => !(question.id in answers));
    return open < 0 ? list.length : open;
  }

  function move(step) {
    place[kind] = Math.min(Math.max(place[kind] + step, 0), mine().length);
    showAll = false;
    draw(true);
  }

  function choose(question, answer) {
    answers[question.id] = answer;
    keep();
    move(1);
  }

  function choice(question, { key, name, hint }, isShort) {
    const button = element("button", { type: "button", className: "ask-choice" }, element("b", { textContent: name }));
    if (hint && !isShort) button.append(element("span", { textContent: hint }));
    button.setAttribute("aria-pressed", String(answers[question.id] === key));
    button.addEventListener("click", () => choose(question, key));
    return button;
  }

  function evidence(question) {
    const side = element("div", {}, element("h2", { textContent: question.title, tabIndex: -1 }));
    const where = element("p", { className: "ask-place" }, question.place);
    if (question.source) where.append(" ", element("a", { href: question.source, target: "_blank", rel: "noopener", textContent: "Open the Report" }));
    side.append(where);
    if (question.quote) side.append(element("blockquote", { className: "ask-quote", textContent: question.quote, tabIndex: 0 }));
    else side.append(element("ul", { className: "ask-lines" }, ...question.lines.map(line =>
      element("li", { textContent: line.text, className: line.asked ? "asked" : line.heading ? "heading-line" : "" }))));
    return side;
  }

  function finished() {
    const other = kinds.find(name => name !== kind && questions.some(question => question.kind === name && !(question.id in answers)));
    const box = element("div", { className: "ask-done" }, element("h2", { textContent: "All Answered", tabIndex: -1 }));
    box.append(element("p", { textContent: other ? "The other list still has open questions." : "Press Save Answers to keep them in a file." }));
    const back = element("button", { type: "button", textContent: "Look Again" });
    back.addEventListener("click", () => { place[kind] = 0; draw(true); });
    box.append(back);
    return box;
  }

  function draw(moved = false) {
    const list = mine();
    place[kind] ??= firstOpen();
    const done = list.filter(question => question.id in answers).length;
    count.textContent = `${done} of ${list.length} answered`;
    progress.value = list.length ? done / list.length : 0;
    for (const button of switches) button.setAttribute("aria-pressed", String(button.dataset.kind === kind));
    const question = list[place[kind]];
    if (!question) {
      body.replaceChildren(finished());
    } else {
      const shown = showAll || question.all.some(option => option.key === answers[question.id] && !question.choices.includes(option.key))
        ? question.all : question.choices.map(key => question.all.find(option => option.key === key));
      const isFull = shown.length === question.all.length;
      const choices = element("div", { className: isFull ? "ask-choices ask-full" : "ask-choices" }, ...shown.map(option => choice(question, option, isFull)));
      if (!isFull) {
        const more = element("button", { type: "button", className: "ask-choice", textContent: `Something Else, Show All ${question.all.length}` });
        more.addEventListener("click", () => { showAll = true; draw(); body.querySelector(".ask-choice").focus(); });
        choices.append(more);
      }
      const back = element("button", { type: "button", className: "ask-quiet", textContent: "Back", hidden: place[kind] === 0 });
      back.addEventListener("click", () => move(-1));
      const unsure = element("button", { type: "button", className: "to-end", textContent: "Not Sure" });
      unsure.addEventListener("click", () => choose(question, "not_sure"));
      const side = element("div", {}, choices, element("div", { className: "ask-moves" }, back, unsure));
      body.replaceChildren(evidence(question), side);
    }
    if (moved) body.querySelector("h2").focus({ preventScroll: matchMedia("(min-width: 821px)").matches });
  }

  for (const button of switches) button.addEventListener("click", () => { kind = button.dataset.kind; showAll = false; draw(); });

  document.querySelector("#ask-save").addEventListener("click", () => {
    const records = questions.filter(question => question.id in answers).map(question => ({ id: question.id, answer: answers[question.id] }));
    const link = element("a", { download: "sampaguita-answers.json" });
    link.href = URL.createObjectURL(new Blob([JSON.stringify(records, null, 1)], { type: "application/json" }));
    link.click();
    URL.revokeObjectURL(link.href);
  });

  draw();
})();
