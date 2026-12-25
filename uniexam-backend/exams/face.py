"""Необязательная серверная сверка лиц на OpenCV (детектор YuNet + распознаватель SFace).

Включается сама, если установлены opencv-python-headless и numpy и в FACE_MODELS_DIR лежат два файла:
  face_detection_yunet_2023mar.onnx
  face_recognition_sface_2021dec.onnx
(скачиваются из https://github.com/opencv/opencv_zoo, папки models/face_detection_yunet и models/face_recognition_sface).
Если чего-то нет, compare() возвращает None, и система опирается на проверку в браузере с пометкой «сервер не проверял».
"""
import os
import threading

from django.conf import settings

DETECTOR = "face_detection_yunet_2023mar.onnx"
RECOGNIZER = "face_recognition_sface_2021dec.onnx"
_lock = threading.Lock()
_cache = {}


def _models():
    """Загружает модели один раз. Возвращает (cv2, detector, recognizer) или None."""
    if "m" in _cache:
        return _cache["m"]
    with _lock:
        if "m" in _cache:
            return _cache["m"]
        m = None
        d = os.path.join(settings.FACE_MODELS_DIR, DETECTOR)
        r = os.path.join(settings.FACE_MODELS_DIR, RECOGNIZER)
        if os.path.exists(d) and os.path.exists(r):
            try:
                import cv2
                m = (cv2, cv2.FaceDetectorYN.create(d, "", (320, 320), 0.8), cv2.FaceRecognizerSF.create(r, ""))
            except Exception:  # нет opencv / несовместимая версия
                m = None
        _cache["m"] = m
        return m


def available():
    return _models() is not None


def _faces(cv2, det, raw):
    import numpy as np
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return None, []
    h, w = img.shape[:2]
    with _lock:  # детектор не потокобезопасен
        det.setInputSize((w, h))
        _, found = det.detect(img)
    return img, [] if found is None else list(found)


def compare(ref_raw, snap_raw, min_score):
    """{"match", "score", "faces"} или None, если серверная проверка недоступна/не смогла прочитать эталон."""
    m = _models()
    if m is None:
        return None
    cv2, det, rec = m
    try:
        ref_img, ref_faces = _faces(cv2, det, ref_raw)
        if not ref_faces:
            return None  # на эталоне не нашли лицо — сервер судить не может
        snap_img, snap_faces = _faces(cv2, det, snap_raw)
        if len(snap_faces) != 1:
            return {"match": False, "score": 0.0, "faces": len(snap_faces)}
        best = max(ref_faces, key=lambda f: f[-1])
        a = rec.feature(rec.alignCrop(ref_img, best))
        b = rec.feature(rec.alignCrop(snap_img, snap_faces[0]))
        score = float(rec.match(a, b, cv2.FaceRecognizerSF_FR_COSINE))
        return {"match": score >= min_score, "score": round(score, 4), "faces": 1}
    except Exception:
        return None
