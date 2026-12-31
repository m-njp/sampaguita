(() => {
  const filters = document.querySelector(".filters");
  const search = filters.querySelector("input");
  const selector = filters.querySelector("select");
  const output = filters.querySelector("output");
  const unit = filters.dataset.unit;
  const groups = document.querySelectorAll(".report-group");
  const normalize = text => text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const cases = [...document.querySelectorAll("details[data-tags], details[data-cause], details[data-group]")].map(row => ({
    row,
    text: normalize(row.querySelector("summary").textContent),
    values: row.dataset.tags?.split(" ") ?? [row.dataset.cause ?? row.dataset.group],
  }));

  function refresh() {
    const terms = normalize(search.value).trim().split(/\s+/);
    let visible = 0;
    for (const {row, text, values} of cases) {
      const match = !selector.value || values.includes(selector.value);
      row.hidden = !match || !terms.every(term => text.includes(term));
      if (!row.hidden) visible++;
    }
    for (const group of groups) group.hidden = !group.querySelector("details[data-group]:not([hidden])");
    const plural = unit.endsWith("y") ? unit.slice(0, -1) + "ies" : unit + "s";
    output.textContent = visible ? `${visible} ${visible === 1 ? unit : plural}` : `No matching ${plural}`;
  }

  search.addEventListener("input", refresh);
  selector.addEventListener("change", refresh);
  refresh();
})();
