FROM python:3.11-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY cap_demo.py .

CMD ["python", "cap_demo.py"]
