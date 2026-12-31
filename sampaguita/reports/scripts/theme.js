(() => {
  const root = document.documentElement;
  const key = "sampaguita.theme";
  // A browser may isolate preferences for each local file.
  const fromReview = /^#review-(light|dark)$/.exec(location.hash);
  if (fromReview) root.dataset.theme = fromReview[1];
  else {
    try {
      if (localStorage.getItem(key) === "light") root.dataset.theme = "light";
    } catch { /* Storage can be disabled on local files. */ }
  }
  document.addEventListener("DOMContentLoaded", () => {
    const button = document.getElementById("theme");
    const back = document.getElementById("back");
    const inLab = !back || fromReview || /\/results\/[^/]+\/[^/]+\.html$/i.test(location.pathname);
    function sync() {
      const theme = root.dataset.theme;
      button.title = theme === "dark" ? "Switch to Light Mode" : "Switch to Dark Mode";
      button.setAttribute("aria-label", button.title);
      if (inLab) {
        if (back) back.hidden = false;
        for (const link of document.querySelectorAll('a[href*=".html"]')) {
          if (link.getAttribute("href").split("#")[0].endsWith(".html") && !/^https?:/.test(link.getAttribute("href"))) {
            link.hash = "review-" + theme;
          }
        }
      }
      try {
        localStorage.setItem(key, theme);
      } catch { /* The switch still works until the page closes. */ }
    }
    button.addEventListener("click", () => {
      root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
      if (fromReview) location.replace("#review-" + root.dataset.theme);
      sync();
    });
    sync();
  });
})();
