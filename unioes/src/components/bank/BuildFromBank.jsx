import { useEffect, useState } from "react";
import { App, Alert, Button, Card, InputNumber, Modal, Select, Switch, Tag } from "antd";
import { api } from "../../api/client.js";
import RichText from "../common/RichText.jsx";
import { DIFFICULTY, QUESTION_TYPE } from "../common/constants.js";

const LEVELS = ["easy", "medium", "hard"];

// Один вариант «как увидит студент»: номера, баллы, сложность; верные ответы отмечены для преподавателя
export function SampleVariant({ sample, title = "Пример варианта" }) {
  if (!sample?.length) return null;
  return (
    <Card size="small" title={title} extra={<span className="text-gray-500">вопросов: {sample.length}, баллов: {sample.reduce((s, q) => s + q.points, 0)}</span>}>
      <div className="max-h-[480px] space-y-3 overflow-auto">
        {sample.map((q) => (
          <div key={q.n} className="rounded-lg border border-gray-200 p-3">
            <div className="mb-1 flex flex-wrap items-center gap-2"><b>Вопрос {q.n}</b><Tag color={DIFFICULTY[q.difficulty].color}>{DIFFICULTY[q.difficulty].label}</Tag>
              <Tag>{q.points} б.</Tag><span className="text-xs text-gray-500">{QUESTION_TYPE[q.question_type]}</span></div>
            <RichText text={q.text} />
            {q.question_type !== "written" && (
              <ol className="mt-2 list-[upper-alpha] pl-6">
                {q.options.map((o, i) => <li key={i} className={q.correct_answers.includes(i) ? "font-medium text-green-700" : ""}><RichText text={o} /></li>)}
              </ol>
            )}
          </div>
        ))}
      </div>
      <div className="mt-2 text-xs text-gray-500">Зелёным отмечены правильные ответы: студент их не видит.</div>
    </Card>
  );
}

// Сборка экзамена из базы: сколько вариантов, сколько вопросов каждой сложности, баллы за вопрос
export default function BuildFromBank({ exam, open, onClose, onBuilt }) {
  const { message } = App.useApp();
  const [banks, setBanks] = useState([]);
  const [bank, setBank] = useState();
  const [variants, setVariants] = useState(3);
  const [counts, setCounts] = useState({ easy: 0, medium: 0, hard: 0 });
  const [points, setPoints] = useState({ easy: 1, medium: 2, hard: 3 });
  const [unique, setUnique] = useState(true);
  const [sample, setSample] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { if (open) api("/banks/").then(setBanks).catch((e) => message.error(e.message)); }, [open, message]);
  const cur = banks.find((b) => b.id === bank);
  const total = LEVELS.reduce((s, l) => s + (counts[l] || 0) * (points[l] || 0), 0);
  const perVariant = LEVELS.reduce((s, l) => s + (counts[l] || 0), 0);
  const body = (dry) => ({ bank, variants, counts, points, unique, dry_run: dry });

  const run = async (dry) => {
    setBusy(true);
    try {
      const r = await api(`/exams/${exam.id}/from-bank/`, { method: "POST", body: body(dry) });
      if (dry) setSample(r.sample); else { message.success("Экзамен собран из базы"); onBuilt(); onClose(); }
    } catch (e) { setSample(null); message.error(e.message); } finally { setBusy(false); }
  };
  const ok = bank && perVariant > 0 && total === exam.max_score;

  return (
    <Modal open={open} onCancel={onClose} afterClose={() => setSample(null)} width={780} title="Собрать экзамен из базы" destroyOnHidden
      footer={[<Button key="c" onClick={onClose}>Закрыть</Button>, <Button key="p" disabled={!ok} loading={busy} onClick={() => run(true)}>Показать пример варианта</Button>,
        <Button key="b" type="primary" disabled={!ok} loading={busy} onClick={() => run(false)}>Собрать экзамен</Button>]}>
      <div className="space-y-3">
        <Alert type="warning" showIcon title="Вопросы, которые уже есть в экзамене, будут заменены. Лимит баллов экзамена сохраняется." />
        <div className="flex flex-wrap items-center gap-2">
          <span>База:</span>
          <Select style={{ minWidth: 320 }} placeholder="Выберите базу" value={bank} onChange={(v) => { setBank(v); setSample(null); }}
            options={banks.map((b) => ({ value: b.id, label: `${b.title} (${b.total})` }))} />
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span>Вариантов:</span><InputNumber min={0} max={50} value={variants} onChange={(v) => setVariants(v ?? 0)} />
          <span className="text-xs text-gray-500">0 — у каждого студента свой набор. Студенты поровну распределяются по вариантам.</span>
        </div>
        <div className="grid gap-2 sm:grid-cols-3">
          {LEVELS.map((l) => (
            <Card key={l} size="small" title={<Tag color={DIFFICULTY[l].color}>{DIFFICULTY[l].label}</Tag>}>
              <div className="space-y-2">
                <div>Вопросов в варианте: <InputNumber min={0} max={500} value={counts[l]} onChange={(v) => { setCounts({ ...counts, [l]: v ?? 0 }); setSample(null); }} /></div>
                <div>Баллов за вопрос: <InputNumber min={1} max={1000} value={points[l]} onChange={(v) => { setPoints({ ...points, [l]: v ?? 1 }); setSample(null); }} /></div>
                {cur && <div className={`text-xs ${(counts[l] || 0) > cur.counts[l] ? "text-red-500" : "text-gray-500"}`}>В базе: {cur.counts[l]}</div>}
              </div>
            </Card>
          ))}
        </div>
        <div className={total === exam.max_score ? "text-green-700" : "text-red-500"}>
          Вопросов в варианте: {perVariant}. Сумма баллов: {total} из {exam.max_score}{total !== exam.max_score && " — должна равняться максимальному баллу экзамена"}.
        </div>
        <div className="flex items-center gap-2"><Switch checked={unique} onChange={setUnique} /> Без повторов между вариантами (насколько позволяет база)</div>
        {sample && <SampleVariant sample={sample} />}
      </div>
    </Modal>
  );
}
