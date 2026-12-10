export function formatInt(n: number): string {
  return String(Math.trunc(n)).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
}

const p2 = (n: number) => String(n).padStart(2, "0");

/** DD.MM.YYYY HH:mm in local time. */
export function formatDate(iso: string): string {
  const d = new Date(iso);
  return `${p2(d.getDate())}.${p2(d.getMonth() + 1)}.${d.getFullYear()} ${p2(d.getHours())}:${p2(d.getMinutes())}`;
}

export function formatCost(usd: number): string {
  if (usd > 0 && usd < 0.01) return "<$0.01";
  return `$${usd.toFixed(2)}`;
}

export function companyLabel(company: string): string {
  return company.charAt(0).toUpperCase() + company.slice(1);
}
