import { useEffect, useRef, useState } from "react";
import { Alert, Button, Modal, Tag } from "antd";
import { ApiError, api, fetchBlob } from "../../api/client.js";
import { capture, cameraAlive, openCamera, stopCamera } from "./camera.js";
import { countFaces, describeFace, faceDistance, loadFaceApi } from "./faceapi.js";

/* Во время экзамена: маленькое превью камеры и снимок раз в snapshot_interval секунд.
   Если камеру отключили, показывается блокирующее окно, а сервер видит, что снимки перестали приходить
   (в строгом режиме без них ответы не сохраняются). */
export default function ProctorCamera({ cfg, attemptId }) {
  const [state, setState] = useState("starting"); // starting | on | lost
  const [err, setErr] = useState("");
  const [warn, setWarn] = useState("");
  const video = useRef(null);
  const ctl = useRef({ restart: null });

  useEffect(() => {
    const s = { stream: null, timer: null, faceapi: null, desc: null, lostSent: false, stopped: false };
    const c = ctl.current;
    const wantFaces = cfg.detect_faces || cfg.face_verify !== "off";

    async function loop() {
      if (s.stopped) return;
      let next = cfg.snapshot_interval;
      try {
        if (!cameraAlive(s.stream)) {
          setState("lost");
          if (!s.lostSent) {
            s.lostSent = true;
            api(`/student/attempts/${attemptId}/event/`, { method: "POST", body: { kind: "camera_off" } }).catch(() => {});
          }
        } else {
          const img = capture(video.current, 320, 0.6);
          if (img) {
            const body = { image: img };
            if (s.faceapi) {
              if (cfg.face_verify !== "off" && s.desc) {
                const r = await describeFace(s.faceapi, video.current);
                body.faces = r.count;
                if (r.descriptor) body.distance = faceDistance(s.faceapi, s.desc, r.descriptor);
              } else body.faces = await countFaces(s.faceapi, video.current);
            }
            const r = await api(`/student/attempts/${attemptId}/snapshot/`, { method: "POST", body });
            next = r.next_in || next;
            s.lostSent = false;
            setState("on");
            setWarn("");
          }
        }
      } catch (e) {
        if (e instanceof ApiError && e.status === 429) next = cfg.snapshot_interval / 2;
        else if (e instanceof ApiError && e.status === 400) return; // экзамен завершён
        else { next = 10; setWarn("Снимок не отправлен — проверьте сеть"); }
      }
      if (!s.stopped) s.timer = setTimeout(loop, next * 1000);
    }

    async function start() {
      try {
        stopCamera(s.stream);
        s.stream = await openCamera();
        if (s.stopped) { stopCamera(s.stream); return; }
        if (video.current) video.current.srcObject = s.stream;
        s.stream.getVideoTracks()[0].addEventListener("ended", () => { clearTimeout(s.timer); loop(); });
        if (wantFaces && !s.faceapi) {
          s.faceapi = await loadFaceApi();
          if (cfg.face_verify !== "off") {
            try {
              const img = new Image();
              img.src = URL.createObjectURL(await fetchBlob("/student/reference-photo/"));
              await img.decode();
              s.desc = (await describeFace(s.faceapi, img)).descriptor;
            } catch { s.desc = null; }
          }
        }
        setErr("");
        clearTimeout(s.timer);
        s.timer = setTimeout(loop, 3000); // первый снимок — когда камера «прогреется»
      } catch (e) { setErr(e.message); setState("lost"); }
    }

    c.restart = start;
    start();
    return () => { s.stopped = true; clearTimeout(s.timer); stopCamera(s.stream); c.restart = null; };
  }, [cfg, attemptId]);

  return (
    <>
      <div className="fixed bottom-3 right-3 z-1001 rounded-lg bg-white p-1 shadow-lg">
        <video ref={video} autoPlay muted playsInline className="block rounded" style={{ width: 120, transform: "scaleX(-1)" }} />
        <div className="mt-1 text-center"><Tag color={state === "on" ? "green" : state === "lost" ? "red" : "gold"} className="m-0">{state === "on" ? "Камера работает" : state === "lost" ? "Камера отключена" : "Запуск камеры…"}</Tag></div>
        {warn && <div className="mt-1 text-center text-xs text-red-600">{warn}</div>}
      </div>
      <Modal open={state === "lost"} closable={false} maskClosable={false} keyboard={false} footer={null} centered title="Камера не работает">
        <p className="mb-3">Для этого экзамена нужна включённая камера. Время идёт.{cfg.strict ? " Пока камера выключена, ответы не сохраняются." : " Отсутствие снимков фиксируется и видно проверяющему."}</p>
        {err && <Alert className="mb-3" type="error" showIcon title={err} />}
        <Button type="primary" block onClick={() => ctl.current.restart?.()}>Включить камеру</Button>
      </Modal>
    </>
  );
}
