const light = import.meta.glob<string>("../assets/meadow/{day,dusk}/*.webp", { eager: true, query: "?url", import: "default" });
const dark = import.meta.glob<string>("../assets/meadow/{night,afterglow}/*.webp", { eager: true, query: "?url", import: "default" });
const kept: HTMLImageElement[] = [];

export async function load(address: string) {
  const picture = new Image();
  picture.src = address;
  kept.push(picture);
  await picture.decode().catch(() => undefined);
}

export function prepare(mode: "day" | "night") {
  return Promise.all(Object.values(mode === "night" ? dark : light).map(load));
}
