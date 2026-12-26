import { useCallback, useEffect, useState } from "react";
import { App, Button, Card, Empty, Input, InputNumber, Modal, Segmented, Spin, Table, Tag } from "antd";
import { ArrowLeftOutlined, TeamOutlined } from "@ant-design/icons";
import { api } from "../../api/client.js";
import { fmtDate } from "../../components/common/constants.js";
import Grouped from "../../components/common/Grouped.jsx";

// Письменные работы: сначала группы преподавателя, затем сдавшие из выбранной группы, затем проверка работы
export default function Grading() {
  const { message, modal } = App.useApp();
  const [groups, setGroups] = useState(null);
  const [group, setGroup] = useState(null);
  const [tab, setTab] = useState("waiting");
  const [rows, setRows] = useState(null);
  const [q, setQ] = useState("");
  const [cur, setCur] = useState(null);
  const [g, setG] = useState({});
  const [busy, setBusy] = useState(false);

  const loadGroups = useCallback(() => api("/teacher/grading/groups/").then(setGroups).catch((e) => { message.error(e.message); setGroups([]); }), [message]);
  useEffect(() => { loadGroups(); }, [loadGroups]);

  const loadRows = useCallback(() => {
    if (!group) return undefined;
    return api("/teacher/grading/", { params: { group, status: tab, limit: 200 } }).then(setRows).catch((e) => { message.error(e.message); setRows([]); });
  }, [group, tab, message]);
  useEffect(() => { loadRows(); }, [loadRows]);

  const pick = (name) => { setGroup(name); setRows(null); setTab("waiting"); setQ(""); };
  const back = () => { setGroup(null); setRows(null); loadGroups(); };

  const readOnly = cur?.status === "final";
  const open = (r) => {
    setCur(r);
    setG(Object.fromEntries(r.answers.map((a) => [a.id, { points: r.status === "final" ? a.points : null, feedback: a.feedback || "" }])));
  };
  const upd = (id, patch) => setG((x) => ({ ...x, [id]: { ...x[id], ...patch } }));
  const total = cur ? Object.values(g).reduce((s, x) => s + (x.points || 0), 0) : 0;

  const submit = () => {
    if (Object.values(g).some((x) => x.points === null || x.points === undefined)) {
      return message.warning("Выставьте баллы за каждый письменный ответ (0 тоже нужно ввести)");
    }
    modal.confirm({
      title: "Подтвердить итоговую оценку?",
      content: `Итого ${total} баллов. После подтверждения оценка будет зафиксирована, прямое изменение невозможно.`,
      okText: "Зафиксировать", cancelText: "Назад",
      onOk: async () => {
        setBusy(true);
        try {
          await api("/teacher/grading/", { method: "POST", body: { attempt: cur.id, grades: Object.entries(g).map(([id, v]) => ({ id: Number(id), ...v })) } });
          message.success("Оценка выставлена");
          setCur(null); loadRows(); loadGroups();
        } catch (e) { message.error(e.message); } finally { setBusy(false); }
      },
    });
  };

  if (!groups) return <Spin />;

  if (!group) {
    const waiting = groups.reduce((s, x) => s + x.waiting, 0);
    return (
      <div className="space-y-3">
        <div className="flex items-center gap-2"><h1 className="text-xl font-semibold">Письменные работы</h1><Tag color="orange">Ожидают: {waiting}</Tag></div>
        <p className="text-gray-500">Выберите группу: появится список сдавших, а затем можно открыть и оценить работу.</p>
        {!groups.length && <Empty description="У вас пока нет групп с письменными экзаменами" />}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {groups.map((x) => (
            <Card key={x.group} hoverable onClick={() => pick(x.group)} size="small">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2 text-lg font-medium"><TeamOutlined />{x.group}</div>
                {x.waiting > 0 && <Tag color="orange">Ждут проверки: {x.waiting}</Tag>}
              </div>
              <div className="mt-1 text-gray-500">Проверено: {x.graded}</div>
            </Card>
          ))}
        </div>
      </div>
    );
  }

  const shown = (rows || []).filter((r) => !q.trim() || r.student.toLowerCase().includes(q.trim().toLowerCase()));
  return (
    <div className="space-y-3">
      <Button type="text" icon={<ArrowLeftOutlined />} onClick={back}>Все группы</Button>
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-xl font-semibold">Группа {group}</h1>
        <Segmented value={tab} onChange={(v) => { setTab(v); setRows(null); }} options={[{ value: "waiting", label: "Ждут проверки" }, { value: "final", label: "Проверенные" }]} />
        <Input.Search allowClear placeholder="Поиск по студенту" onSearch={setQ} style={{ width: 220 }} />
      </div>
      <Grouped rows={rows ? shown : []} by={(r) => r.exam} openAll empty={<Empty description={!rows ? "Загрузка…" : tab === "waiting" ? "Нет работ на проверку" : "Проверенных работ нет"} />}>{(data) => <Table rowKey="id" size="small" pagination={false} dataSource={data} scroll={{ x: true }} columns={[
        { title: "Студент", dataIndex: "student" },
        { title: "Сдано", dataIndex: "submitted_at", render: fmtDate },
        ...(tab === "final" ? [{ title: "Балл", render: (_, r) => `${r.score ?? "—"} / ${r.max_score}` }] : []),
        { title: "", render: (_, r) => <Button type={tab === "waiting" ? "primary" : "default"} size="small" onClick={() => open(r)}>{tab === "waiting" ? "Проверить" : "Посмотреть"}</Button> }]} />}</Grouped>
      <Modal open={!!cur} width={760} title={cur && `${cur.student} — ${cur.exam}`} onCancel={() => setCur(null)}
        okText="Завершить проверку" cancelText="Закрыть" onOk={submit} confirmLoading={busy} okButtonProps={{ style: readOnly ? { display: "none" } : undefined }}>
        {cur?.answers.map((a, k) => (
          <div key={a.id} className="mb-4 rounded-xl border border-gray-200 p-3">
            <p className="font-medium">{k + 1}. {a.question}</p>
            <p className="my-2 whitespace-pre-wrap rounded bg-gray-50 p-2">{a.answer || <i className="text-gray-400">Ответ не дан</i>}</p>
            <div className="flex items-center gap-2">Баллы: <InputNumber min={0} max={a.max} value={g[a.id]?.points} disabled={readOnly} onChange={(v) => upd(a.id, { points: v })} /> из {a.max}</div>
            <Input.TextArea className="mt-2" rows={2} disabled={readOnly} placeholder="Комментарий для студента" value={g[a.id]?.feedback} onChange={(e) => upd(a.id, { feedback: e.target.value })} />
          </div>
        ))}
        <p className="text-right font-semibold">Итого: {total}</p>
      </Modal>
    </div>
  );
}
