const years = [...document.querySelectorAll<HTMLInputElement>("[data-year]")];
const figures = [...document.querySelectorAll<HTMLElement>("[data-figures]")];

function show() {
  const chosen = years.find(({ checked }) => checked)!.value;
  for (const part of figures) part.hidden = part.dataset.figures !== chosen;
}

for (const year of years) year.addEventListener("change", show);
show();
