(() => {
  const root = document.documentElement;
  const button = document.querySelector("#light");
  const show = () => button.setAttribute("aria-pressed", String(root.dataset.light === "night"));
  button.addEventListener("click", () => {
    root.dataset.light = root.dataset.light === "night" ? "day" : "night";
    try { localStorage.setItem("light", root.dataset.light); } catch {}
    show();
  });
  show();
})();
