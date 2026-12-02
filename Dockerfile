FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 libgomp1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
ENV PYTHONUNBUFFERED=1 APS_DATA_DIR=/app/data APS_EMBEDDED_WORKERS=0
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Free, open-source (MIT) face detector from OpenCV Zoo, ~230KB. If the download fails the build
# continues and the engine falls back to skin-chroma detection automatically.
RUN python -c "import urllib.request;urllib.request.urlretrieve('https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx','engine/models/face_detection_yunet.onnx')" \
    && python -c "import cv2;cv2.FaceDetectorYN.create('engine/models/face_detection_yunet.onnx','',(320,320))" \
    || (rm -f engine/models/face_detection_yunet.onnx; echo 'face model not installed - using skin detection')
RUN useradd -m -u 1000 aps && mkdir -p /app/data && chown -R aps /app/data
USER aps
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/health')" || exit 1
CMD ["gunicorn", "-w", "3", "--threads", "8", "-b", "0.0.0.0:8000", "--timeout", "300", "wsgi:app"]
