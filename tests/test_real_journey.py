"""The whole path in one process: button -> bot -> service -> tracker -> Telegram,
with only Telegram and the exchange faked."""

import json
import re
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from bot.api import ServiceApi, Telegram
from bot.handlers import handle_update
from service.app import app, get_atr_fetcher, get_price_fetcher, get_store
from service.deps import get_funding_fetcher
from service.real_store import RealTradeStore
from service.real_tracker import run_real_tracker
from service.store import SignalStore
from service.telegram import send_telegram
from shared.config import load_config
from tests.test_real_tracker import Exchange


@respx.mock
def test_from_the_signal_to_a_corrected_result(tmp_path, monkeypatch):
    for k, v in dict(SIGNAL_API_TOKEN="t", TELEGRAM_BOT_TOKEN="tok", TELEGRAM_CHAT_ID="42", TELEGRAM_OWNER_ID="42").items():
        monkeypatch.setenv(k, v)
    store = SignalStore(f"sqlite:///{tmp_path}/t.db")
    real, cfg = RealTradeStore(store.engine), load_config()
    app.dependency_overrides |= {get_store: lambda: store, get_price_fetcher: lambda: (lambda s: 101.0),
                                 get_funding_fetcher: lambda: (lambda s, start, end: []),
                                 get_atr_fetcher: lambda: (lambda s, tf=None: 10.0)}
    chat = []  # every message in the chat; its id is its position

    def deliver(request):
        chat.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": len(chat), "reply_to_message": {}}})

    respx.post("https://api.telegram.org/bottok/sendMessage").mock(side_effect=deliver)
    respx.post(url__regex="https://api.telegram.org/bottok/(answer|edit).*").mock(return_value=httpx.Response(400))
    text = lambda i=-1: re.sub(r"<[^>]+>", "", chat[i]["text"])  # noqa: E731
    who = {"from": {"id": 42}, "chat": {"id": 42}}

    try:
        with TestClient(app) as service, httpx.Client() as net:
            api, tg = ServiceApi("http://testserver", "t", service), Telegram("tok", "42", net)

            def tap(label):
                """Press a button of the newest message that has it."""
                for i in range(len(chat), 0, -1):
                    for row in (chat[i - 1].get("reply_markup") or {}).get("inline_keyboard", []):
                        for b in row:
                            if b["text"] == label:
                                message = {"message_id": i, "chat": who["chat"]}
                                return handle_update({"callback_query": {"id": "x", "from": who["from"], "message": message,
                                                                         "data": b["callback_data"]}}, api, tg, 42, "42")
                raise AssertionError(label)

            def say(words):
                handle_update({"message": {**who, "message_id": 999, "text": words,
                                           "reply_to_message": {"message_id": len(chat)}}}, api, tg, 42, "42")

            def track(minutes):
                def send(message, reply_to):
                    return send_telegram(message["text"], "tok", "42", net, reply_to, message["reply_markup"])

                start = real.list()[0].created_at.replace(second=0, microsecond=0)
                monkeypatch.setattr("tests.test_real_tracker.T0", start)
                return run_real_tracker(cfg, store, real, exchange, send, now=start + timedelta(minutes=minutes))

            r = service.post("/signals", headers={"Authorization": "Bearer t"}, json=dict(
                symbol="SOL/USDT:USDT", direction="LONG", entry=100.5, stop_loss=98.5, take_profits=[104.5, 108.5], rr=4,
                confidence=0.6, reasons=["x"], method="trend-pullback", htf="4h", ltf="1h",
                candle_ts=int(datetime.now(timezone.utc).timestamp()) // 3600 * 3600))
            assert r.status_code == 201, r.text
            before = {c.name: getattr(store.get(1), c.name) for c in store.get(1).__table__.columns}

            tap("✏️ Sửa rồi vào")
            assert "entry 100.5 sl 98.5 tp 104.5,108.5 risk 20" in text()
            say("vào giúp mình")
            assert "Mình chưa hiểu" in text() and real.list() == []
            say("entry 100 sl 101")  # answers the bot's "I did not understand"
            assert "SL phải thấp hơn" in text() and real.list() == []
            say("entry 100 sl 98")  # and answers the refusal
            assert "⏳ CHỜ KHỚP\n🟢 SOL LONG\nEntry 100\nSL 98 (−2.0% · −1.00R)" in text()

            exchange = Exchange({5: (101, 100, 101), 9: (105, 101, 104), 20: (101, 99.9, 100)})
            track(8)
            assert "giá khớp 100" in text() and chat[-1]["reply_parameters"]["message_id"] == 1
            say("tp 104,110")
            assert "TP1 104 (+4.0% · +2.00R)\nTP2 110 (+10.0% · +5.00R)" in text()
            track(15)
            sent = len(chat)
            track(16)
            assert len(chat) == sent  # nothing new, nothing said
            track(30)
            assert "đã trừ phí" in text()
            closed = real.list()[0]
            assert closed.status == "CLOSED" and closed.net_r is not None

            tap("✏️ Sửa kết quả")
            say("đóng 101")
            sent = len(chat)
            track(31)
            assert len(chat) == sent  # the answer was already the final result
            assert "đã trừ phí" in text() and real.list()[0].gross_r > closed.gross_r
            assert before == {c.name: getattr(store.get(1), c.name) for c in store.get(1).__table__.columns}
    finally:
        app.dependency_overrides.clear()
