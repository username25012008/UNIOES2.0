import { useState } from "react";
import { Alert, Button, Form, Input, Modal, Steps } from "antd";
import { API_URL as BASE, passwordRules, PASSWORD_HINT } from "../../api/client.js";

const API = `${BASE}/auth/password-reset`;

async function post(path, body) {
  const res = await fetch(`${API}/${path}/`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || data.message || "Ошибка запроса");
  return data;
}

// Восстановление пароля: 1) ID, бот присылает код в Telegram; 2) код и новый пароль
export default function ForgotPassword({ open, onClose, initialLogin = "" }) {
  const [step, setStep] = useState(0);
  const [login, setLogin] = useState("");
  const [bot, setBot] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [f1] = Form.useForm();
  const [f2] = Form.useForm();

  const reset = () => { setStep(0); setErr(""); setDone(false); f1.resetFields(); f2.resetFields(); };
  const close = () => { onClose(); setTimeout(reset, 200); };
  const run = async (fn) => { setBusy(true); setErr(""); try { await fn(); } catch (e) { setErr(e.message); } finally { setBusy(false); } };

  const request = (v) => run(async () => {
    const r = await post("request", { login: v.login });
    setLogin(v.login); setBot(r.bot); setStep(1);
  });
  const confirm = (v) => run(async () => {
    await post("confirm", { login, code: v.code, new_password: v.new_password });
    setDone(true);
  });

  return (
    <Modal open={open} onCancel={close} footer={null} title="Восстановление пароля" destroyOnHidden afterOpenChange={(o) => o && initialLogin && f1.setFieldsValue({ login: initialLogin })}>
      <Steps size="small" current={done ? 2 : step} className="mb-4" items={[{ title: "ID" }, { title: "Код" }, { title: "Готово" }]} />
      {err && <Alert type="error" showIcon className="mb-3" title={err} />}
      {done ? (
        <div className="space-y-3">
          <Alert type="success" showIcon title="Пароль изменён. Войдите с новым паролем." />
          <Button type="primary" block onClick={close}>Ко входу</Button>
        </div>
      ) : step === 0 ? (
        <Form form={f1} layout="vertical" onFinish={request} requiredMark={false}>
          <p className="text-gray-600">Введите свой ID. Бот университета пришлёт в Telegram код, который нужно вставить на следующем шаге.</p>
          <Form.Item name="login" label="ID" normalize={(v) => (v || "").replace(/\D/g, "")}
            rules={[{ required: true, message: "Введите ID" }, { pattern: /^\d{12}$/, message: "ID должен состоять из 12 цифр" }]}>
            <Input inputMode="numeric" maxLength={12} />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={busy}>Получить код</Button>
        </Form>
      ) : (
        <Form form={f2} layout="vertical" onFinish={confirm} requiredMark={false}>
          <Alert type="info" showIcon className="mb-3" title="Если профиль найден и Telegram привязан, код уже в боте."
            description={<>Код не пришёл? Telegram нужно привязать один раз: откройте бота{bot ? <> <a href={`https://t.me/${bot}`} target="_blank" rel="noreferrer">@{bot}</a></> : ""},
              нажмите «Старт», затем «Поделиться номером». Номер должен совпадать с номером в вашем профиле. После этого вернитесь и нажмите «Выслать код снова».</>} />
          <Form.Item name="code" label="Код из Telegram" normalize={(v) => (v || "").replace(/\s/g, "")}
            rules={[{ required: true, message: "Вставьте код" }, { pattern: /^\d{6}$/, message: "Код состоит из 6 цифр" }]}>
            <Input inputMode="numeric" maxLength={6} autoComplete="one-time-code" placeholder="123456" />
          </Form.Item>
          <Form.Item name="new_password" label="Новый пароль" rules={passwordRules} extra={PASSWORD_HINT}><Input.Password autoComplete="new-password" /></Form.Item>
          <Form.Item name="again" label="Повторите пароль" dependencies={["new_password"]}
            rules={[{ required: true, message: "Повторите пароль" }, ({ getFieldValue }) => ({ validator: (_, v) => (!v || v === getFieldValue("new_password") ? Promise.resolve() : Promise.reject(new Error("Пароли не совпадают"))) })]}>
            <Input.Password autoComplete="new-password" />
          </Form.Item>
          <div className="flex gap-2">
            <Button onClick={() => run(async () => { await post("request", { login }); })} loading={busy}>Выслать код снова</Button>
            <Button type="primary" htmlType="submit" loading={busy} className="flex-1">Сменить пароль</Button>
          </div>
        </Form>
      )}
    </Modal>
  );
}
