const pictures = import.meta.glob<{ default: ImageMetadata }>("../assets/pages/*.webp", { eager: true });

export const pictureOf = (name: string) => pictures[`../assets/pages/${name}`].default;
