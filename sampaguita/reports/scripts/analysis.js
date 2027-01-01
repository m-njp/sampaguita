(() => {
  const parts = [...document.querySelectorAll("article")];
  const links = [...document.querySelectorAll("nav a")];
  const isPhone = matchMedia("(width < 48rem)");

  function show() {
    const open = parts.find((part) => `#${part.id}` === location.hash) ?? parts[0];
    for (const part of parts) part.hidden = part !== open;
    for (const link of links) {
      if (link.hash === `#${open.id}`) link.setAttribute("aria-current", "true");
      else link.removeAttribute("aria-current");
    }
    if (location.hash && isPhone.matches) open.scrollIntoView();
    else scrollTo(0, 0);
  }

  addEventListener("hashchange", show);
  show();
})();
