# Hugging Face Spaces (Docker, free CPU). Same stack as tested locally: uvicorn (WSGI) + separate worker.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 libgomp1 && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user PATH=/home/user/.local/bin:$PATH PYTHONUNBUFFERED=1 \
    APS_DATA_DIR=/home/user/app/data APS_EMBEDDED_WORKERS=0 APS_WORKERS=2 \
    APS_TRUST_PROXY=1 APS_SECURE_COOKIES=1 APS_PAID_PLANS=0 APS_SIGNUPS_PER_IP_DAY=3
WORKDIR /home/user/app
COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir --user -r requirements.txt "uvicorn>=0.30"
COPY --chown=user . .
RUN python -c "import urllib.request;urllib.request.urlretrieve('https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx','engine/models/face_detection_yunet.onnx')" \
    && python -c "import cv2;cv2.FaceDetectorYN.create('engine/models/face_detection_yunet.onnx','',(320,320))" \
    || rm -f engine/models/face_detection_yunet.onnx
EXPOSE 7860
CMD ["bash", "deploy/huggingface/start.sh"]
