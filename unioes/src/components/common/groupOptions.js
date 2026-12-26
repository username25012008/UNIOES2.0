// Для Select: [{label: "Предмет", options: [...]}, ...] вместо одного длинного списка
export function groupOptions(items, by, toOption) {
  const m = new Map();
  items.forEach((x) => { const k = by(x) || "Без категории"; if (!m.has(k)) m.set(k, []); m.get(k).push(toOption(x)); });
  return [...m.entries()].sort(([a], [b]) => a.localeCompare(b, "ru", { numeric: true })).map(([label, options]) => ({ label, options }));
}
