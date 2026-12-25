// Сравнение лиц в браузере (face-api, работает локально: снимки для сравнения никуда не уходят).
// Грузится лениво — только когда преподаватель включил проверку лица или поиск лиц на снимках.
let loading = null;

export function loadFaceApi() {
  loading ||= (async () => {
    const faceapi = await import("@vladmandic/face-api");
    try { await faceapi.tf.setBackend("webgl"); } catch { /* останется cpu */ }
    await faceapi.tf.ready();
    await Promise.all([
      faceapi.nets.tinyFaceDetector.loadFromUri("/models"),
      faceapi.nets.faceLandmark68Net.loadFromUri("/models"),
      faceapi.nets.faceRecognitionNet.loadFromUri("/models"),
    ]);
    return faceapi;
  })().catch((e) => { loading = null; throw e; });
  return loading;
}

const OPTS = (faceapi) => new faceapi.TinyFaceDetectorOptions({ inputSize: 320, scoreThreshold: 0.5 });

export async function countFaces(faceapi, source) {
  return (await faceapi.detectAllFaces(source, OPTS(faceapi))).length;
}

// {count, descriptor}: descriptor есть, только если на кадре ровно одно лицо
export async function describeFace(faceapi, source) {
  const all = await faceapi.detectAllFaces(source, OPTS(faceapi)).withFaceLandmarks().withFaceDescriptors();
  return { count: all.length, descriptor: all.length === 1 ? all[0].descriptor : null };
}

export const faceDistance = (faceapi, a, b) => faceapi.euclideanDistance(a, b);
