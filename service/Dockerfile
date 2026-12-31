FROM python:3.12-slim

RUN pip install --no-cache-dir uv

# Không chạy bằng root: code ở đây đọc dữ liệu từ ngoài (Binance, OpenRouter, Telegram).
RUN useradd --create-home --uid 1000 app && mkdir -p /app/data && chown -R app:app /app
USER app
WORKDIR /app

# Thư viện trước, code sau: đổi code thì không phải cài lại thư viện.
COPY --chown=app:app pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache
# `uv run` về sau dùng đúng môi trường đã cài, không tải thêm gì lúc chạy.
ENV UV_NO_SYNC=1

COPY --chown=app:app . .
# Danh sách font của matplotlib làm sẵn, để tín hiệu đầu tiên không phải chờ.
RUN uv run python -m toolkit.chart

CMD ["uv", "run", "uvicorn", "service.app:app", "--host", "0.0.0.0", "--port", "8000"]
