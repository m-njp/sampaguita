const mac = /Mac|iPhone|iPad/.test(navigator.userAgent);
const actions = new Map<string, () => void>();

if (mac) for (const sign of document.querySelectorAll("[data-command]")) sign.textContent = "⌘";

document.addEventListener("keydown", (event) => {
  const action = actions.get(event.key);
  if (!action || event.repeat || !(mac ? event.metaKey : event.ctrlKey)) return;
  event.preventDefault();
  action();
});

export function onShortcut(key: string, action: () => void) {
  actions.set(key, action);
}
