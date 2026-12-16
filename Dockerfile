# Hugging Face Space (Docker SDK). The EURUSD data is downloaded once at build time.
FROM python:3.11-slim
RUN useradd -m -u 1000 user
WORKDIR /home/user/app
COPY --chown=user requirements.txt requirements-app.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-app.txt
COPY --chown=user . .
USER user
RUN python run.py download --start-year 2015 && rm -rf data/raw
ENV HOST=0.0.0.0 PORT=7860 PYTHONUNBUFFERED=1
EXPOSE 7860
CMD ["python", "app.py"]
