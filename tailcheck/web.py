"""TailCheck web dashboard — stdlib only, no build step.

GET /                 dashboard (search box + scout table, live data)
GET /api/check?q=JUP  JSON memo
GET /api/scout        JSON scout screen
"""
from __future__ import annotations

import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .agent import TailCheck, fmt_pct, fmt_usd
from .sources import SourceError

CSS = """
body{font-family:system-ui,sans-serif;background:#0b1020;color:#e8ecf8;margin:0}
.wrap{max-width:960px;margin:0 auto;padding:32px 20px}
h1{font-size:34px;margin:0} .sub{color:#9fb0d8;margin:6px 0 24px}
.card{background:#141b33;border:1px solid #26315c;border-radius:14px;padding:20px;margin:16px 0}
input{width:70%;padding:12px;border-radius:10px;border:1px solid #33427a;background:#0b1020;color:#fff;font-size:16px}
button{padding:12px 20px;border-radius:10px;border:0;background:#14f195;color:#04240f;font-weight:700;cursor:pointer}
table{width:100%;border-collapse:collapse} td,th{padding:8px;border-bottom:1px solid #26315c;text-align:left}
.risk{color:#ff6b6b}.warn{color:#ffb86b}.ok{color:#14f195}
.score{font-size:44px;font-weight:800} a{color:#7dd3fc} small{color:#9fb0d8}
"""


def sparkline_svg(prices: list[float], width: int = 560, height: int = 90) -> str:
    if not prices or len(prices) < 2:
        return ""
    lo, hi = min(prices), max(prices)
    span = (hi - lo) or 1
    points = " ".join(
        f"{i/(len(prices)-1)*width:.1f},{height-4-(p-lo)/span*(height-8):.1f}"
        for i, p in enumerate(prices))
    return (f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
            f'<polyline fill="none" stroke="#14f195" stroke-width="2" points="{points}"/></svg>')


def memo_html(memo: dict) -> str:
    market = memo.get("market") or {}
    icon = {"risk": "🔴", "warn": "🟠", "ok": "🟢"}
    flags = "".join(
        f'<tr><td>{icon[f["level"]]}</td><td>{html.escape(f["rule"])}</td>'
        f'<td>{html.escape(f["observed"])}</td><td>+{f["points"]}</td></tr>'
        for f in memo["flags"])
    onchain = memo.get("onchain") or {}
    onchain_html = ""
    if onchain:
        onchain_html = (
            f"<p>Supply <b>{onchain.get('supply_ui')}</b> · mint authority "
            f"<b>{html.escape(str(onchain.get('mint_authority') or 'renounced'))}</b> · "
            f"freeze authority <b>{html.escape(str(onchain.get('freeze_authority') or 'renounced'))}</b> "
            f"· Solana slot {onchain.get('solana_slot')}</p>")
    return f"""
<div class="card">
 <h2>{html.escape(str(memo.get('name')))} ({html.escape(str(memo.get('symbol')))})</h2>
 <div class="score">{memo['risk_score']}<small>/100 risk</small></div>
 <p><b>{html.escape(memo['verdict'])}</b></p>
 <p>Price <b>{fmt_usd(market.get('price_usd'))}</b> · Market cap
 <b>{fmt_usd(market.get('market_cap_usd'))}</b> (rank {market.get('market_cap_rank') or 'n/a'}) ·
 24h volume <b>{fmt_usd(market.get('volume_24h_usd'))}</b><br>
 Change 24h {fmt_pct(market.get('change_24h'))} · 7d {fmt_pct(market.get('change_7d'))} ·
 30d {fmt_pct(market.get('change_30d'))} · ATH {fmt_usd(market.get('ath_usd'))}
 ({fmt_pct(market.get('ath_change_pct'))})</p>
 {sparkline_svg(market.get('sparkline_7d') or [])}
 {onchain_html}
 <table><tr><th></th><th>Rule</th><th>Observed</th><th>Points</th></tr>{flags}</table>
 <p><small>Sources: CoinGecko {html.escape(', '.join(memo['sources']['coingecko_calls']))} ·
 Solana RPC {html.escape(', '.join(memo['sources']['solana_rpc_calls']))}<br>
 {html.escape(memo['sources']['attribution'])} Research only, not financial advice.</small></p>
</div>"""


def scout_html(result: dict) -> str:
    rows = "".join(
        f"<tr><td><a href='/?q={html.escape(r['id'] or '')}'>{html.escape(r['symbol'])}</a></td>"
        f"<td>{html.escape(r['name'] or '')}</td><td>{fmt_usd(r['market_cap_usd'])}</td>"
        f"<td>{fmt_usd(r['volume_24h_usd'])}</td><td>{fmt_pct(r['change_24h'])}</td>"
        f"<td>{r['risk_score']}</td></tr>"
        for r in result["screened"])
    return (f"<div class='card'><h2>Solana long-tail scout</h2>"
            f"<table><tr><th>Symbol</th><th>Name</th><th>Market cap</th>"
            f"<th>24h volume</th><th>24h</th><th>Risk</th></tr>{rows}</table>"
            f"<p><small>Market data by CoinGecko · {result['generated_at']}</small></p></div>")


class Handler(BaseHTTPRequestHandler):
    agent = TailCheck()

    def log_message(self, *args):  # quiet
        pass

    def _send(self, body: str, content_type: str = "text/html; charset=utf-8"):
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)
        try:
            if parsed.path == "/api/check":
                memo = self.agent.check(params.get("q", [""])[0])
                return self._send(json.dumps(memo, indent=2), "application/json")
            if parsed.path == "/api/scout":
                return self._send(json.dumps(self.agent.scout(), indent=2),
                                  "application/json")
            query = params.get("q", [""])[0]
            body = ""
            if query:
                body += memo_html(self.agent.check(query))
            body += scout_html(self.agent.scout())
            page = f"""<!doctype html><html><head><meta charset="utf-8">
<title>TailCheck — Solana long-tail due diligence</title><style>{CSS}</style></head>
<body><div class="wrap">
<h1>🦎 TailCheck</h1>
<p class="sub">Grounded due-diligence agent for Solana long-tail tokens.
CoinGecko market data + Solana onchain truth. Every number traceable.
Research only — never trades.</p>
<form method="get"><input name="q" placeholder="Ticker, name, or Solana mint — e.g. JUP"
value="{html.escape(query)}"> <button>Check</button></form>
{body}
<p><small>Data by <a href="https://www.coingecko.com">CoinGecko</a> ·
Built for the Superteam × CoinGecko Long Tail hackathon.</small></p>
</div></body></html>"""
            self._send(page)
        except SourceError as exc:
            self._send(f"<div class='wrap'><p>Source unavailable: {html.escape(str(exc))}</p>"
                       f"<p>Keyless CoinGecko is IP rate-limited; wait a minute or set "
                       f"COINGECKO_API_KEY.</p></div>")


def serve(host: str = "127.0.0.1", port: int = 8765) -> None:
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"TailCheck dashboard: http://{host}:{port}")
    server.serve_forever()
