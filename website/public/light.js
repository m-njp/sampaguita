const root = document.documentElement;
if (!matchMedia("(prefers-reduced-motion: reduce)").matches) root.dataset.moving = "";
try {
  if (localStorage.getItem("light") === "night") root.dataset.light = "night";
} catch {
  delete root.dataset.light;
}
