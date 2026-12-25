import { useState } from "react";
import { App, Alert, Button, Input, Modal, Table, Tabs, Upload } from "antd";
import { UploadOutlined } from "@ant-design/icons";
import { api, uploadFile } from "../../api/client.js";

// Автоматическое добавление студентов: ответы HEMIS (/me) в JSON или файл .json/.csv/.xlsx
export default function StudentsImport({ open, onClose, onDone }) {
  const { message } = App.useApp();
  const [text, setText] = useState("");
  const [file, setFile] = useState(null);
  const [tab, setTab] = useState("json");
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(false);

  const send = async (dry) => {
    setBusy(true);
    try {
      let r;
      if (tab === "file") {
        if (!file) throw new Error("Выберите файл");
        r = await uploadFile("/admin/students/import/", file, "file", { dry_run: dry ? "true" : "false" });
      } else {
        let students;
        try { students = JSON.parse(text); } catch { throw new Error("Это не JSON: вставьте ответ /me или список ответов"); }
        r = await api("/admin/students/import/", { method: "POST", body: { students, dry_run: dry } });
      }
      setRes(r);
      if (!dry) { message.success(`Создано: ${r.created}, обновлено: ${r.updated}`); onDone?.(); }
    } catch (e) { setRes(null); message.error(e.message); } finally { setBusy(false); }
  };
  const close = () => { setRes(null); setText(""); setFile(null); onClose(); };

  return (
    <Modal open={open} onCancel={close} width={720} title="Добавить студентов из HEMIS" destroyOnHidden
      footer={[<Button key="c" onClick={close}>Закрыть</Button>, <Button key="d" loading={busy} onClick={() => send(true)}>Проверить</Button>,
        <Button key="i" type="primary" loading={busy} disabled={!res || res.dry_run === false || (res.created + res.updated === 0)} onClick={() => send(false)}>Импортировать</Button>]}>
      <div className="space-y-3">
        <Alert type="info" showIcon title="Новые студенты получают неиспользуемый пароль и входят через «Забыли пароль» (код в Telegram), при условии что их телефон есть в профиле. Повторный импорт обновляет профили. Паспортные данные и адрес не читаются." />
        <Tabs activeKey={tab} onChange={(k) => { setTab(k); setRes(null); }} items={[
          { key: "json", label: "Ответ HEMIS (JSON)", children: <Input.TextArea rows={8} className="font-mono" value={text} onChange={(e) => { setText(e.target.value); setRes(null); }}
              placeholder='Один ответ /me или список: [ {"data": {"student_id_number": "…", "full_name": "…", "group": {"name": "…"}, "phone": "…", "image": "…"}}, … ]' /> },
          { key: "file", label: "Файл", children: <div className="space-y-2">
            <Upload accept=".json,.csv,.xlsx" maxCount={1} beforeUpload={(f) => { setFile(f); setRes(null); return false; }} onRemove={() => setFile(null)}><Button icon={<UploadOutlined />}>Выбрать файл</Button></Upload>
            <div className="text-xs text-gray-500">CSV или Excel: колонки login, full_name, group, phone, image (первая строка с названиями). JSON: список ответов /me.</div></div> },
        ]} />
        {res && (
          <>
            <Alert type={res.errors.length ? "warning" : "success"} showIcon
              title={`${res.dry_run ? "Проверка. Будет создано" : "Готово. Создано"}: ${res.created}, обновлено: ${res.updated}, без изменений: ${res.unchanged}, ошибок: ${res.errors.length}`} />
            {!!res.errors.length && <Table size="small" rowKey={(r) => `${r.row}-${r.login}`} dataSource={res.errors} pagination={{ pageSize: 5, hideOnSinglePage: true }}
              columns={[{ title: "Строка", dataIndex: "row", width: 80 }, { title: "ID", dataIndex: "login" }, { title: "Ошибка", dataIndex: "error" }]} />}
          </>
        )}
      </div>
    </Modal>
  );
}
