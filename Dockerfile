FROM node:22-alpine AS frontend
WORKDIR /build
COPY frontend/package.json ./
RUN npm install
COPY frontend/ ./
ENV VITE_API_URL=same-origin
RUN npm run build
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app/ app/
COPY goldenlink_intelligence/ goldenlink_intelligence/
COPY seed_demo.py .
COPY scripts/start_demo.py scripts/smoke_deployment.py scripts/
COPY --from=frontend /build/dist frontend/dist
ENV PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["python", "-m", "scripts.start_demo"]
