FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/home/user/.cache/huggingface \
    NON_BLOCKING_WARMUP=true \
    PORT=7860

RUN useradd -m -u 1000 user
WORKDIR /app

COPY --chown=user:user requirements-retrieval.txt .

# Install CPU-only PyTorch first to avoid multi-GB CUDA dependencies on CPU Spaces
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir -r requirements-retrieval.txt

COPY --chown=user:user . .

RUN mkdir -p /home/user/.cache/huggingface && chown -R user:user /home/user/.cache

USER user

EXPOSE 7860

CMD ["uvicorn", "retrieval.api:app", "--host", "0.0.0.0", "--port", "7860"]
