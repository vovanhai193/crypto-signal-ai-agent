import unicodedata

import pytest

from bot.parse import ParseError, parse_edit


@pytest.mark.parametrize("text, want", [
    ("entry 181.5 sl 178.5 tp 188,194 risk 40",
     {"entry": 181.5, "stop_loss": 178.5, "take_profits": [188, 194], "risk_usd": 40}),
    ("SL: 178.5", {"stop_loss": 178.5}),
    ("tp 188, 194.5", {"take_profits": [188, 194.5]}),
    ("tp 188 194", {"take_profits": [188, 194]}),
    ("entry 0.00001234", {"entry": 0.00001234}),
    ("khớp 181.6", {"fill_price": 181.6}),
    ("Khop 181.6", {"fill_price": 181.6}),
    ("đóng 190", {"exit_price": 190}),
    ("ĐÓNG 190", {"exit_price": 190}),
    ("entry 181.5\nsl = 178.5\nTP 188", {"entry": 181.5, "stop_loss": 178.5, "take_profits": [188]}),
    ("entry 181.5, sl 178.5; tp 188,194, risk $40",
     {"entry": 181.5, "stop_loss": 178.5, "take_profits": [188, 194], "risk_usd": 40}),
    (unicodedata.normalize("NFD", "khớp 181.6"), {"fill_price": 181.6}),  # some keyboards send it this way
])
def test_parse(text, want):
    assert parse_edit(text) == want


@pytest.mark.parametrize("text", [
    "entry 181,5", "entry 68,500", "ok vào đi", "entry", "sl abc", "entry 1 entry 2", "entry -5", "entry 181.5 nhé",
    "", "   ", "entry 1.500.000", "entry 0", "tp", "tp1 188 tp2 194", "khớp", "đóng 190 sl 170", "hello 5", "188",
    "entry 1e5", "tp 188,,194", "entry nan", "entry 181.5.",
])
def test_unclear_text_is_refused(text):
    with pytest.raises(ParseError) as e:
        parse_edit(text)
    assert "entry 181.5 sl 178.5 tp 188,194" in e.value.message
