#!/usr/bin/env python3
"""SATWORK SW-1003: lightweight Telegram token alert bot for Solana.

Stdlib only. Market data: DexScreener public API (no key).
Wallet watcher: Solana public JSON-RPC getSignaturesForAddress polling.
Bot token comes from env TELEGRAM_BOT_TOKEN, never hardcode it.
"""
import json
import os
import re
import sqlite3
import time
import urllib.request
import urllib.error

DEXSCREENER = "https://api.dexscreener.com/latest/dex/tokens/"
SOLANA_RPC = os.environ.get("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
POLL_SECONDS = int(os.environ.get("POLL_SECONDS", "30"))
DB_PATH = os.environ.get("DB_PATH", "alerts.db")
CA_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


def http_json(url, payload=None, timeout=15):
    data = json.dumps(payload).encode() if payload is not None else None
    last_err = None
    for attempt in range(3):
        req = urllib.request.Request(url, data=data,
                                     headers={"Content-Type": "application/json",
                                              "User-Agent": "satwork-tg-alerts/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except Exception as e:  # transient network / truncated body
            last_err = e
            time.sleep(1 + attempt)
    raise last_err


# ---------- store ----------
class Store:
    def __init__(self, path=DB_PATH):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS watchlist(chat_id INTEGER, ca TEXT, PRIMARY KEY(chat_id, ca));
        CREATE TABLE IF NOT EXISTS alerts(chat_id INTEGER, ca TEXT, kind TEXT, threshold REAL,
            last_value REAL, PRIMARY KEY(chat_id, ca, kind));
        CREATE TABLE IF NOT EXISTS wallets(chat_id INTEGER, address TEXT, last_sig TEXT,
            PRIMARY KEY(chat_id, address));
        """)
        self.db.commit()

    def add_token(self, chat, ca):
        self.db.execute("INSERT OR IGNORE INTO watchlist VALUES (?,?)", (chat, ca)); self.db.commit()

    def remove_token(self, chat, ca):
        self.db.execute("DELETE FROM watchlist WHERE chat_id=? AND ca=?", (chat, ca))
        self.db.execute("DELETE FROM alerts WHERE chat_id=? AND ca=?", (chat, ca)); self.db.commit()

    def tokens(self, chat=None):
        q = "SELECT chat_id, ca FROM watchlist" + (" WHERE chat_id=?" if chat else "")
        return self.db.execute(q, (chat,) if chat else ()).fetchall()

    def set_alert(self, chat, ca, kind, threshold):
        self.db.execute("INSERT OR REPLACE INTO alerts VALUES (?,?,?,?,NULL)",
                        (chat, ca, kind, threshold)); self.db.commit()

    def alerts(self):
        return self.db.execute("SELECT chat_id, ca, kind, threshold, last_value FROM alerts").fetchall()

    def set_last(self, chat, ca, kind, value):
        self.db.execute("UPDATE alerts SET last_value=? WHERE chat_id=? AND ca=? AND kind=?",
                        (value, chat, ca, kind)); self.db.commit()

    def add_wallet(self, chat, addr):
        self.db.execute("INSERT OR IGNORE INTO wallets VALUES (?,?,NULL)", (chat, addr)); self.db.commit()

    def remove_wallet(self, chat, addr):
        self.db.execute("DELETE FROM wallets WHERE chat_id=? AND address=?", (chat, addr)); self.db.commit()

    def wallets(self, chat=None):
        q = "SELECT chat_id, address, last_sig FROM wallets" + (" WHERE chat_id=?" if chat else "")
        return self.db.execute(q, (chat,) if chat else ()).fetchall()

    def set_sig(self, chat, addr, sig):
        self.db.execute("UPDATE wallets SET last_sig=? WHERE chat_id=? AND address=?",
                        (sig, chat, addr)); self.db.commit()


# ---------- market data ----------
def fetch_token(ca):
    """Return dict(price, mcap, volume, symbol). DexScreener first,
    GeckoTerminal public API as fallback. Both need no API key."""
    try:
        data = http_json(DEXSCREENER + ca)
        pairs = [p for p in (data.get("pairs") or []) if p.get("chainId") == "solana"]
        if pairs:
            p = max(pairs, key=lambda x: (x.get("liquidity") or {}).get("usd") or 0)
            return {
                "symbol": (p.get("baseToken") or {}).get("symbol", "?"),
                "price": float(p.get("priceUsd") or 0),
                "mcap": float(p.get("marketCap") or p.get("fdv") or 0),
                "volume": float((p.get("volume") or {}).get("h24") or 0),
            }
    except Exception:
        pass
    try:
        data = http_json("https://api.geckoterminal.com/api/v2/networks/solana/tokens/" + ca)
        a = data["data"]["attributes"]
        return {
            "symbol": a.get("symbol", "?"),
            "price": float(a.get("price_usd") or 0),
            "mcap": float(a.get("market_cap_usd") or a.get("fdv_usd") or 0),
            "volume": float((a.get("volume_usd") or {}).get("h24") or 0),
        }
    except Exception:
        return None


def fetch_signatures(address, limit=5):
    try:
        data = http_json(SOLANA_RPC, {"jsonrpc": "2.0", "id": 1,
                                      "method": "getSignaturesForAddress",
                                      "params": [address, {"limit": limit}]})
        return [s["signature"] for s in (data.get("result") or [])]
    except Exception:
        return []


# ---------- alert logic (pure, unit-tested) ----------
def alert_triggered(kind, threshold, last_value, value):
    """price: % move since last check >= threshold.
    mcap/volume: crossing the threshold upward."""
    if value is None or threshold is None:
        return False
    if kind == "price":
        if not last_value:
            return False
        return abs(value - last_value) / last_value * 100 >= threshold
    if kind in ("mcap", "volume"):
        if last_value is None:
            return value >= threshold
        return last_value < threshold <= value
    return False


def parse_command(text):
    """Return (command, args list). Handles /cmd@BotName form."""
    parts = (text or "").strip().split()
    if not parts or not parts[0].startswith("/"):
        return None, []
    return parts[0][1:].split("@")[0].lower(), parts[1:]


HELP = """Commands:
/add <CA> - add token to watchlist
/remove <CA> - remove token
/list - show watchlist with price / mcap / volume
/alert price|mcap|volume <CA> <threshold> - set alert
  price threshold = % move, mcap/volume threshold = USD level
/wallet add <address> - watch a public wallet
/wallet remove <address>
/wallet list
/help - this message"""


def fmt_usd(v):
    if v >= 1_000_000:
        return f"${v/1_000_000:.2f}M"
    if v >= 1_000:
        return f"${v/1_000:.1f}K"
    return f"${v:.2f}"


class Bot:
    def __init__(self, token, store=None):
        self.token = token
        self.store = store or Store()
        self.offset = 0

    def api(self, method, payload):
        return http_json(f"https://api.telegram.org/bot{self.token}/{method}", payload)

    def send(self, chat, text):
        try:
            self.api("sendMessage", {"chat_id": chat, "text": text,
                                     "disable_web_page_preview": True})
        except Exception as e:
            print("send failed:", e)

    def handle(self, chat, text):
        cmd, args = parse_command(text)
        if cmd in ("start", "help"):
            return HELP
        if cmd == "add" and args and CA_RE.match(args[0]):
            self.store.add_token(chat, args[0])
            info = fetch_token(args[0])
            name = info["symbol"] if info else "token"
            return f"Watching {name} ({args[0][:6]}...). Set alerts with /alert."
        if cmd == "remove" and args:
            self.store.remove_token(chat, args[0]); return "Removed."
        if cmd == "list":
            rows = self.store.tokens(chat)
            if not rows:
                return "Watchlist empty. /add <CA>"
            lines = []
            for _, ca in rows:
                i = fetch_token(ca)
                lines.append(f"{i['symbol']} price ${i['price']:.8g} mcap {fmt_usd(i['mcap'])} vol24h {fmt_usd(i['volume'])}"
                             if i else f"{ca[:6]}... no market data")
            return "\n".join(lines)
        if cmd == "alert" and len(args) == 3 and args[0] in ("price", "mcap", "volume") and CA_RE.match(args[1]):
            try:
                threshold = float(args[2])
            except ValueError:
                return "Threshold must be a number."
            self.store.add_token(chat, args[1])
            self.store.set_alert(chat, args[1], args[0], threshold)
            return f"Alert set: {args[0]} {args[2]} for {args[1][:6]}..."
        if cmd == "wallet" and args:
            if args[0] == "add" and len(args) == 2 and CA_RE.match(args[1]):
                self.store.add_wallet(chat, args[1]); return "Watching wallet."
            if args[0] == "remove" and len(args) == 2:
                self.store.remove_wallet(chat, args[1]); return "Wallet removed."
            if args[0] == "list":
                rows = self.store.wallets(chat)
                return "\n".join(a for _, a, _ in rows) or "No wallets watched."
        return "Unknown command. /help"

    def check_alerts(self):
        cache = {}
        for chat, ca, kind, threshold, last in self.store.alerts():
            if ca not in cache:
                cache[ca] = fetch_token(ca)
            info = cache[ca]
            if not info:
                continue
            value = info[kind]
            if alert_triggered(kind, threshold, last, value):
                self.send(chat, f"ALERT {info['symbol']} {kind} = "
                                f"{fmt_usd(value) if kind != 'price' else '$' + format(value, '.8g')} "
                                f"(threshold {threshold})\n{ca}")
            self.store.set_last(chat, ca, kind, value)

    def check_wallets(self):
        for chat, addr, last_sig in self.store.wallets():
            sigs = fetch_signatures(addr)
            if not sigs:
                continue
            if last_sig and sigs[0] != last_sig:
                for sig in sigs:
                    if sig == last_sig:
                        break
                    self.send(chat, f"Wallet {addr[:6]}... new tx:\nhttps://solscan.io/tx/{sig}")
            self.store.set_sig(chat, addr, sigs[0])

    def run(self):
        print("bot running, poll", POLL_SECONDS, "s")
        last_check = 0
        while True:
            try:
                data = self.api("getUpdates", {"offset": self.offset, "timeout": 20})
                for upd in data.get("result", []):
                    self.offset = upd["update_id"] + 1
                    msg = upd.get("message") or {}
                    if msg.get("text"):
                        reply = self.handle(msg["chat"]["id"], msg["text"])
                        if reply:
                            self.send(msg["chat"]["id"], reply)
            except Exception as e:
                print("poll error:", e); time.sleep(5)
            if time.time() - last_check >= POLL_SECONDS:
                last_check = time.time()
                try:
                    self.check_alerts(); self.check_wallets()
                except Exception as e:
                    print("check error:", e)


if __name__ == "__main__":
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN in env (see .env.example)")
    Bot(token).run()
