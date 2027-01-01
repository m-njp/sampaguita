export const money = (value: string) =>
  Number(value).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const pesos = (value: string) => `₱${money(value)}`;

export function firstDifference(one: string, other: string) {
  if (one.length !== other.length) return 0;
  const place = [...one].findIndex((character, index) => character !== other[index]);
  return place < 0 ? one.length : place;
}
