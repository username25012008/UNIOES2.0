import { useState } from "react";
import { Button, InputNumber, Popover, Select, Space } from "antd";
import { MATH_SNIPPETS, MATRIX_KINDS, matrixTemplate, systemTemplate, vectorTemplate } from "./richtext.js";

// Панель вставки формул, матриц, векторов и систем уравнений в текст вопроса
export default function MathToolbar({ onInsert }) {
  const [rows, setRows] = useState(2);
  const [cols, setCols] = useState(2);
  const [kind, setKind] = useState("p");
  const [n, setN] = useState(3);
  const [open, setOpen] = useState(false);

  const matrix = (
    <div className="space-y-2" style={{ width: 230 }}>
      <Space wrap>
        <InputNumber size="small" min={1} max={8} value={rows} onChange={(v) => setRows(v ?? 2)} addonAfter="строк" />
        <InputNumber size="small" min={1} max={8} value={cols} onChange={(v) => setCols(v ?? 2)} addonAfter="столб." />
      </Space>
      <Select size="small" value={kind} onChange={setKind} style={{ width: "100%" }}
        options={Object.entries(MATRIX_KINDS).map(([value, label]) => ({ value, label }))} />
      <Button size="small" type="primary" block onClick={() => { onInsert(matrixTemplate(rows, cols, kind)); setOpen(false); }}>Вставить матрицу</Button>
      <Space.Compact block>
        <InputNumber size="small" min={2} max={8} value={n} onChange={(v) => setN(v ?? 3)} addonAfter="компонент" />
        <Button size="small" onClick={() => { onInsert(vectorTemplate(n)); setOpen(false); }}>Вектор</Button>
      </Space.Compact>
      <Button size="small" block onClick={() => { onInsert(systemTemplate(n > 6 ? 3 : n)); setOpen(false); }}>Система уравнений</Button>
    </div>
  );

  return (
    <div className="-mt-1 mb-3 flex flex-wrap items-center gap-1">
      <span className="text-xs text-slate-500">Формула:</span>
      {MATH_SNIPPETS.map(([label, snip]) => (
        <Button key={label} size="small" onClick={() => onInsert(snip)}>{label}</Button>
      ))}
      <Popover trigger="click" open={open} onOpenChange={setOpen} title="Матрица, вектор, система" content={matrix}>
        <Button size="small" type="dashed">Матрица / вектор…</Button>
      </Popover>
    </div>
  );
}
