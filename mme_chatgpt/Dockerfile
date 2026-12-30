FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /opt/mme
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && mkdir -p /var/lib/mme-plan && chmod 700 /var/lib/mme-plan
COPY __init__.py __main__.py session.py login.py inference.py ./mme_chatgpt/
COPY tests/ ./mme_chatgpt/tests/
RUN python -m unittest discover -s mme_chatgpt/tests
ENTRYPOINT ["python", "-m", "mme_chatgpt"]
