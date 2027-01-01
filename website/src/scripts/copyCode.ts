const SHOWN = 2000;

for (const button of document.querySelectorAll<HTMLElement>("[data-copy]")) {
  const label = button.querySelector("[data-label]")!;
  const before = label.textContent;
  button.addEventListener("click", async () => {
    await navigator.clipboard.writeText(button.parentElement!.querySelector("[data-code]")!.textContent!);
    label.textContent = button.dataset.copied!;
    setTimeout(() => (label.textContent = before), SHOWN);
  });
}
