import { calm } from "./clock";

const HALF = 0.5;

const seen = new IntersectionObserver(
  (entries) => {
    for (const { target, isIntersecting, intersectionRatio } of entries) {
      if (!isIntersecting) target.classList.add("waiting");
      else if (intersectionRatio >= HALF) target.classList.remove("waiting");
    }
  },
  { threshold: [0, HALF] },
);

if (!calm.matches)
  for (const part of document.querySelectorAll("[data-roll]")) {
    part.classList.add("waiting");
    seen.observe(part);
  }
