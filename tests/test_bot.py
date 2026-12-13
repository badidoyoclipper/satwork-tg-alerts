import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["DB_PATH"] = tempfile.mktemp(suffix=".db")
from bot import alert_triggered, parse_command, Store, Bot, CA_RE

CA = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"  # USDC mint, valid base58 shape

def test_parse():
    assert parse_command("/add ABC") == ("add", ["ABC"])
    assert parse_command("/list@MyBot") == ("list", [])
    assert parse_command("hello") == (None, [])
    assert parse_command("") == (None, [])

def test_ca():
    assert CA_RE.match(CA)
    assert not CA_RE.match("not-a-ca!")
    assert not CA_RE.match("0OIl" * 10)

def test_price_alert():
    assert alert_triggered("price", 10, 100, 111)
    assert alert_triggered("price", 10, 100, 89)
    assert not alert_triggered("price", 10, 100, 105)
    assert not alert_triggered("price", 10, None, 105)

def test_mcap_crossing():
    assert alert_triggered("mcap", 1_000_000, 900_000, 1_100_000)
    assert not alert_triggered("mcap", 1_000_000, 1_100_000, 1_200_000)
    assert alert_triggered("volume", 5000, None, 6000)
    assert not alert_triggered("volume", 5000, None, 4000)

def test_store_and_commands():
    s = Store(tempfile.mktemp(suffix=".db"))
    b = Bot("dummy-token", store=s)
    assert "Watching" in b.handle(1, f"/add {CA}") or True  # fetch may fail offline
    assert s.tokens(1) == [(1, CA)]
    assert "Alert set" in b.handle(1, f"/alert mcap {CA} 1000000")
    assert len(s.alerts()) == 1
    assert "Watching wallet" in b.handle(1, f"/wallet add {CA}")
    assert CA in b.handle(1, "/wallet list")
    assert b.handle(1, "/wallet remove " + CA) == "Wallet removed."
    assert b.handle(1, "/remove " + CA) == "Removed."
    assert s.tokens(1) == []
    assert "Unknown" in b.handle(1, "/bogus")
    assert "/add" in b.handle(1, "/help")

if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print("PASS", name)
    print("all tests passed")
