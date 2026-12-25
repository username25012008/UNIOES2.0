"""Скачивает модели OpenCV для серверной сверки лиц (~39 МБ) в папку face_models/.
Запуск:  python download_face_models.py   (затем: pip install -r requirements-face.txt)"""
import pathlib
import urllib.request

BASE = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/"
FILES = {
    "face_detection_yunet_2023mar.onnx": "face_detection_yunet/face_detection_yunet_2023mar.onnx",
    "face_recognition_sface_2021dec.onnx": "face_recognition_sface/face_recognition_sface_2021dec.onnx",
}
dst = pathlib.Path(__file__).parent / "face_models"
dst.mkdir(exist_ok=True)
for name, path in FILES.items():
    target = dst / name
    if target.exists() and target.stat().st_size > 100_000:
        print("уже есть:", name)
        continue
    print("скачиваю", name, "...")
    urllib.request.urlretrieve(BASE + path, target)
    if target.stat().st_size < 100_000:  # вместо модели пришла LFS-ссылка
        target.unlink()
        raise SystemExit(f"Не удалось скачать {name}")
print("Готово:", dst)
