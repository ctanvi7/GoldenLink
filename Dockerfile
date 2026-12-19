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
COPY --from=frontend /build/dist frontend/dist
ENV PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["sh","-c","python seed_demo.py && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
