import { useEffect, useRef, useState } from "react";
import { Alert, Button, Checkbox, Modal, Tag } from "antd";
import { fetchBlob } from "../../api/client.js";
import { capture, openCamera, stopCamera } from "./camera.js";
import { rulesOf } from "./rules.js";
import { describeFace, faceDistance, loadFaceApi } from "./faceapi.js";

const loadImage = (blob) => new Promise((res, rej) => {
  const img = new Image();
  img.onload = () => res(img);
  img.onerror = rej;
  img.src = URL.createObjectURL(blob);
});

/* Перед стартом: правила, согласие, проверка камеры и (если включено) лица.
   Браузер лишь собирает данные: допускает к экзамену сервер (onStart вернёт его отказ). */
export default function ProctorCheck({ exam, open, onCancel, onStart }) {
  const p = exam?.proctoring;
  const [consent, setConsent] = useState(false);
  const [stream, setStream] = useState(null);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [note, setNote] = useState("");
  const [live, setLive] = useState(false); // в видео пошли кадры
  const video = useRef(null);
  const ref = useRef({ faceapi: null, desc: null });
  const streamRef = useRef(null);

  useEffect(() => { if (video.current && stream) video.current.srcObject = stream; }, [stream, open]);
  useEffect(() => () => stopCamera(streamRef.current), []);

  const close = () => { stopCamera(streamRef.current); streamRef.current = null; setStream(null); setLive(false); setConsent(false); setErr(""); setNote(""); onCancel(); };

  const enableCamera = async () => {
    setErr(""); setBusy("Включаем камеру…");
    try {
      const s = await openCamera();
      streamRef.current = s; setStream(s);
      if (p.face_verify !== "off" || p.detect_faces) {
        setBusy("Загружаем модель распознавания (один раз, несколько секунд)…");
        ref.current.faceapi = await loadFaceApi();
      }
      if (p.face_verify !== "off") {
        setBusy("Читаем фото из вашего профиля…");
        try {
          const img = await loadImage(await fetchBlob("/student/reference-photo/"));
          const r = await describeFace(ref.current.faceapi, img);
          ref.current.desc = r.descriptor;
          if (!r.descriptor) setNote("На фото в профиле не удалось найти одно лицо. Окончательное решение примет сервер.");
        } catch {
          setNote("Фото из профиля недоступно. Окончательное решение примет сервер или проверяющий.");
        }
      }
    } catch (e) { setErr(e.message || "Не удалось подготовить камеру"); }
    setBusy("");
  };

  const go = async () => {
    setErr("");
    if (!p.camera) return onStart({}).catch((e) => setErr(e.message));
    const v = video.current;
    setBusy("Проверяем…");
    try {
      const shot = capture(v, 480, 0.7);
      if (!shot) throw new Error("Камера ещё не передаёт изображение — подождите секунду");
      const body = {};
      if (p.face_verify !== "off") {
        const { faceapi, desc } = ref.current;
        const cur = await describeFace(faceapi, v);
        if (cur.count !== 1) throw new Error(cur.count === 0 ? "В кадре не видно лица. Сядьте напротив камеры при хорошем свете" : "В кадре должен быть только один человек");
        body.face = { image: shot, distance: desc ? faceDistance(faceapi, desc, cur.descriptor) : null };
      }
      await onStart(body);
    } catch (e) { setErr(e.message); }
    setBusy("");
  };

  if (!exam) return null;
  const rules = rulesOf(p);
  const ready = !p.camera || (!!stream && live);
  return (
    <Modal title={`Перед началом: ${exam.title}`} open={open} onCancel={close} footer={null} destroyOnHidden maskClosable={false}>
      {!!rules.length && (<>
        <p className="mb-2 font-medium">На этом экзамене действуют правила:</p>
        <ul className="mb-3 list-disc pl-5 text-sm">{rules.map((r) => <li key={r}>{r}</li>)}</ul>
      </>)}
      {p.camera && <Alert className="mb-3" type="info" showIcon title="Снимки хранятся на сервере университета и видны только наблюдателям и администратору, не преподавателю. Срок хранения ограничен." />}
      <Checkbox checked={consent} onChange={(e) => setConsent(e.target.checked)}>Я ознакомился(лась) с правилами и согласен(на) на описанный контроль</Checkbox>
      {p.camera && stream && <video ref={video} autoPlay muted playsInline onPlaying={() => setLive(true)} className="mt-3 w-full rounded-lg bg-black" style={{ maxHeight: 260, transform: "scaleX(-1)" }} />}
      {note && <Alert className="mt-3" type="warning" showIcon title={note} />}
      {err && <Alert className="mt-3" type="error" showIcon title={err} />}
      <div className="mt-4 flex flex-wrap items-center gap-2">
        {p.camera && !stream && <Button type="primary" disabled={!consent} loading={!!busy} onClick={enableCamera}>Включить камеру</Button>}
        {ready && <Button type="primary" disabled={!consent || !!busy} loading={!!busy && !!stream} onClick={go}>
          {p.face_verify !== "off" ? "Проверить лицо и начать" : "Начать экзамен"}</Button>}
        <Button onClick={close}>Отмена</Button>
        {busy && <Tag>{busy}</Tag>}
      </div>
    </Modal>
  );
}

