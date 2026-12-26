FROM python:3.12-slim

RUN pip install --no-cache-dir uv

WORKDIR /app
COPY . /app

RUN uv sync --frozen
# Danh sách font của matplotlib làm sẵn, để tín hiệu đầu tiên không phải chờ.
RUN uv run python -m toolkit.chart

CMD ["uv", "run", "uvicorn", "service.app:app", "--host", "0.0.0.0", "--port", "8000"]
