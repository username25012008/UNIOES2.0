import { useCallback, useEffect, useMemo, useState } from "react";
import { App, Alert, Button, Card, Empty, Input, Popconfirm, Segmented, Select, Table, Tag, Typography } from "antd";
import { api } from "../../api/client.js";
import dayjs from "dayjs";
import { groupOptions } from "../common/groupOptions.js";

const ST = { present: ["Присутствует", "green"], absent: ["Отсутствует", "red"], "": ["Не отмечен", "default"] };

// Журнал переклички на начало экзамена. Коды групп приходят только наблюдателю и администратору.
export default function RollCall() {
  const { message } = App.useApp();
  const [exams, setExams] = useState(null);
  const [examId, setExamId] = useState();
  const [d, setD] = useState(null);
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState("all");

  useEffect(() => {
    api("/roll/exams/").then((x) => { setExams(x); if (x.length) setExamId((cur) => cur ?? x[0].id); }).catch((e) => { message.error(e.message); setExams([]); });
  }, [message]);

  const load = useCallback(() => {
    if (!examId) return undefined;
    return api(`/roll/exams/${examId}/`).then(setD).catch((e) => message.error(e.message));
  }, [examId, message]);
  useEffect(() => { load(); const t = setInterval(load, 15000); return () => clearInterval(t); }, [load]); // студенты входят — список живой

  const mark = async (marks) => {
    try { await api(`/roll/exams/${examId}/`, { method: "POST", body: marks.all_present ? marks : { marks } }); await load(); }
    catch (e) { message.error(e.message); }
  };
  const regen = async (c) => {
    try { await api(`/roll/exams/${examId}/codes/${c.group_id}/regenerate/`, { method: "POST" }); message.success(`Новый код для ${c.group}`); load(); }
    catch (e) { message.error(e.message); }
  };

  const rows = useMemo(() => (d?.students || []).filter((s) => {
    if (filter !== "all" && s.status !== (filter === "unmarked" ? "" : filter)) return false;
    const t = q.trim().toLowerCase();
    return !t || s.name.toLowerCase().includes(t) || s.login.includes(t);
  }), [d, q, filter]);

  if (!exams) return null;
  if (!exams.length) return <Empty description="На сегодня нет опубликованных экзаменов" />;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Select value={examId} onChange={(v) => { setExamId(v); setD(null); }} style={{ minWidth: 320 }}
          options={groupOptions(exams, (e) => dayjs(e.start_at).format("DD.MM.YYYY"), (e) => ({ value: e.id, label: `${dayjs(e.start_at).format("HH:mm")} · ${e.room ? `${e.room} · ` : ""}${e.title} · ${e.groups.join(", ")}` }))} />
        {d && <Tag color="blue">Всего {d.summary.total}</Tag>}
        {d && <Tag color="green">Присутствуют {d.summary.present}</Tag>}
        {d && <Tag color="red">Отсутствуют {d.summary.absent}</Tag>}
        {d && <Tag>Не отмечены {d.summary.unmarked}</Tag>}
      </div>

      {d?.codes && (
        <Card size="small" title="Коды входа по группам">
          <div className="flex flex-wrap gap-3">
            {d.codes.map((c) => (
              <div key={c.group_id} className="rounded-lg bg-slate-50 px-4 py-2">
                <div className="text-xs text-gray-500">{c.group}</div>
                <Typography.Text copyable className="text-2xl font-semibold tracking-widest">{c.code}</Typography.Text>
                <div><Popconfirm title="Выдать группе новый код? Старый перестанет работать" onConfirm={() => regen(c)} okText="Да" cancelText="Нет">
                  <Button size="small" type="link" className="px-0">Заменить код</Button></Popconfirm></div>
              </div>
            ))}
          </div>
          <div className="mt-2 text-xs text-gray-500">Называйте код группы только в аудитории. Код нужен, если преподаватель включил «Вход по коду» в настройках экзамена.</div>
        </Card>
      )}
      {d && d.summary.total === 0 && <Alert type="warning" showIcon title="В группах этого экзамена нет студентов" />}

      <div className="flex flex-wrap items-center gap-2">
        <Segmented value={filter} onChange={setFilter} options={[
          { value: "all", label: "Все" }, { value: "unmarked", label: "Не отмечены" }, { value: "present", label: "Присутствуют" }, { value: "absent", label: "Отсутствуют" }]} />
        <Input.Search allowClear placeholder="ФИО или логин" onSearch={setQ} style={{ width: 240 }} />
        <Popconfirm title="Отметить «присутствует» всех, кого ещё не отметили?" onConfirm={() => mark({ all_present: true })} okText="Да" cancelText="Нет">
          <Button>Отметить всех неотмеченных</Button>
        </Popconfirm>
      </div>

      <Table rowKey="id" size="small" loading={!d} dataSource={rows} pagination={{ pageSize: 50, hideOnSinglePage: true }} scroll={{ x: 700 }} columns={[
        { title: "Студент", render: (_, r) => <div>{r.name}<div className="text-xs text-gray-500">{r.login}</div></div> },
        { title: "Группа", dataIndex: "group" },
        { title: "Статус", dataIndex: "status", render: (v, r) => <><Tag color={ST[v][1]}>{ST[v][0]}</Tag>{r.started && <Tag color="blue">начал экзамен</Tag>}</> },
        { title: "Отметка", render: (_, r) => (
          <div className="flex gap-2">
            <Button size="small" type={r.status === "present" ? "primary" : "default"} onClick={() => mark([{ student: r.id, status: "present" }])}>Присутствует</Button>
            <Button size="small" danger type={r.status === "absent" ? "primary" : "default"} onClick={() => mark([{ student: r.id, status: "absent" }])}>Отсутствует</Button>
            {r.status && <Button size="small" type="text" onClick={() => mark([{ student: r.id, status: "" }])}>Сбросить</Button>}
          </div>) },
      ]} />
    </div>
  );
}
