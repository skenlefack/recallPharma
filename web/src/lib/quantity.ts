/** Quantité de substance active (RG-31) dans l'unité la plus lisible : 2 500 mg, 10 g, 25 kg, 250 000 000 UI. */
export function formatQuantity(value: string | number, unit: string): string {
  let n = Number(value);
  let u = unit;
  if (u === "mg" && n >= 1_000_000) [n, u] = [n / 1_000_000, "kg"];
  else if (u === "mg" && n >= 1000) [n, u] = [n / 1000, "g"];
  return `${n.toLocaleString("fr-FR", { maximumFractionDigits: 3 })} ${u}`;
}
