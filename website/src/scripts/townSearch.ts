const search = document.querySelector<HTMLInputElement>("[data-search]")!;
const list = document.querySelector<HTMLElement>("[data-towns]")!;
const none = document.querySelector<HTMLElement>("[data-none]")!;

const plain = (text: string) => text.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
const towns = [...list.querySelectorAll<HTMLElement>("[data-town]")].map((row) => ({ row, name: plain(row.dataset.town!) }));

function filter() {
  const typed = plain(search.value);
  for (const { row, name } of towns) row.hidden = !name.includes(typed);
  none.hidden = towns.some(({ row }) => !row.hidden);
}

search.addEventListener("input", filter);
filter();

const current = list.querySelector<HTMLElement>("[aria-current]")!;
list.scrollTop = current.offsetTop - list.clientHeight / 2;
