export async function openCamera() {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error("Браузер не поддерживает доступ к камере (нужен HTTPS или localhost)");
  try {
    return await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480, facingMode: "user" }, audio: false });
  } catch (e) {
    throw new Error(e?.name === "NotAllowedError" ? "Доступ к камере запрещён. Разрешите камеру в настройках браузера и повторите"
      : e?.name === "NotFoundError" ? "Камера не найдена" : "Не удалось включить камеру", { cause: e });
  }
}

export const stopCamera = (stream) => stream?.getTracks().forEach((t) => t.stop());

export function cameraAlive(stream) {
  const t = stream?.getVideoTracks()[0];
  return !!t && t.readyState === "live" && t.enabled && !t.muted;
}

// Кадр → JPEG data-URL. Маленького размера: снимков много, файлы хранятся на сервере
export function capture(video, maxW = 320, quality = 0.6) {
  const w = video.videoWidth, h = video.videoHeight;
  if (!w || !h) return null;
  const k = Math.min(1, maxW / w);
  const c = document.createElement("canvas");
  c.width = Math.round(w * k);
  c.height = Math.round(h * k);
  c.getContext("2d").drawImage(video, 0, 0, c.width, c.height);
  return c.toDataURL("image/jpeg", quality);
}

// Сведения об устройстве, которые сообщает браузер (IP определяет сервер сам, этому полю доверять нельзя)
export function deviceMeta() {
  return {
    platform: navigator.platform || "", screen: `${screen.width}x${screen.height}`,
    tz: Intl.DateTimeFormat().resolvedOptions().timeZone || "", lang: navigator.language || "",
    webdriver: !!navigator.webdriver, cores: navigator.hardwareConcurrency || 0,
    touch: navigator.maxTouchPoints || 0,
  };
}
