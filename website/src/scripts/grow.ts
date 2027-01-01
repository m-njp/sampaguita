import { calm } from "./clock";
import { load } from "./paintings";

function grow(plant: Element) {
  plant.classList.remove("growing");
  void (plant as HTMLElement).offsetWidth;
  plant.classList.add("growing");
}

async function paintingOf(plant: Element) {
  const address = /url\("(.+?)"\)/.exec(getComputedStyle(plant).backgroundImage)?.[1];
  if (address) await load(address);
}

const seen = new IntersectionObserver(
  (entries) => {
    for (const { target, isIntersecting } of entries) {
      if (isIntersecting) grow(target);
      else target.classList.remove("growing");
    }
  },
  { threshold: 0.3 },
);

if (!calm.matches)
  for (const plant of document.querySelectorAll("[data-plant]")) {
    plant.addEventListener("click", () => grow(plant));
    paintingOf(plant).then(() => seen.observe(plant));
  }
