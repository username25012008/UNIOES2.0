import { useMemo } from "react";
import { Collapse, Empty, Tag } from "antd";

/**
 * Список по категориям: строки раскладываются по группам (сворачиваемые разделы).
 * by(row) -> строка-ключ или { key, label }; группы сортируются по key.
 * children(rows, key) рисует содержимое группы. title(label, rows) — необязательный свой заголовок.
 */
export default function Grouped({ rows, by, children, title, empty, openAll }) {
  const groups = useMemo(() => {
    const m = new Map();
    (rows || []).forEach((r) => {
      const g = by(r);
      const key = typeof g === "string" ? g : g.key;
      const label = typeof g === "string" ? g : g.label ?? g.key;
      if (!m.has(key)) m.set(key, { key, label, rows: [] });
      m.get(key).rows.push(r);
    });
    return [...m.values()].sort((a, b) => String(a.key).localeCompare(String(b.key), "ru", { numeric: true }));
  }, [rows, by]);

  if (!groups.length) return empty ?? <Empty />;
  const open = openAll ?? (groups.length <= 4 || (rows || []).length <= 30);
  return (
    <Collapse
      key={`${groups.length}-${open}`} // смена набора групп — заново применить «раскрыто/свёрнуто»
      defaultActiveKey={open ? groups.map((g) => g.key) : groups.slice(0, 1).map((g) => g.key)}
      items={groups.map((g) => ({
        key: g.key,
        label: title ? title(g.label, g.rows) : <span className="font-medium">{g.label} <Tag className="ml-2">{g.rows.length}</Tag></span>,
        children: children(g.rows, g.key),
      }))}
    />
  );
}
