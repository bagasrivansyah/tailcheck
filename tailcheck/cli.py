"""TailCheck CLI: check / scout / trending / serve."""
from __future__ import annotations

import argparse
import json
import sys

from .agent import TailCheck, fmt_pct, fmt_usd, render_memo_text
from .sources import SourceError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tailcheck",
        description="Grounded due-diligence agent for Solana long-tail tokens. "
                    "CoinGecko market data + Solana onchain truth. Research only.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="Due-diligence memo for a ticker, name or Solana mint")
    p_check.add_argument("query", help="e.g. JUP, bonk, or a Solana mint address")
    p_check.add_argument("--json", action="store_true", help="Machine-readable memo")

    p_scout = sub.add_parser("scout", help="Screen the Solana long tail by volume")
    p_scout.add_argument("--limit", type=int, default=12)
    p_scout.add_argument("--json", action="store_true")

    p_trend = sub.add_parser("trending", help="CoinGecko trending coins")
    p_trend.add_argument("--json", action="store_true")

    p_serve = sub.add_parser("serve", help="Run the web dashboard")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.add_argument("--host", default="127.0.0.1")

    args = parser.parse_args(argv)
    agent = TailCheck()
    try:
        if args.command == "check":
            memo = agent.check(args.query)
            print(json.dumps(memo, indent=2) if args.json else render_memo_text(memo))
        elif args.command == "scout":
            result = agent.scout(limit=args.limit)
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print(f"TAILCHECK SCOUT — Solana long tail · {result['generated_at']}")
                print(f"{'SYM':<10}{'MCAP':>10}{'VOL24H':>10}{'24H':>9}{'RISK':>6}  FLAGS")
                for row in result["screened"]:
                    print(f"{row['symbol']:<10}{fmt_usd(row['market_cap_usd']):>10}"
                          f"{fmt_usd(row['volume_24h_usd']):>10}"
                          f"{fmt_pct(row['change_24h']):>9}{row['risk_score']:>6}  "
                          f"{'; '.join(row['top_flags'][:2])}")
                print("Market data by CoinGecko. Research only, not financial advice.")
        elif args.command == "trending":
            result = agent.trending()
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print(f"CoinGecko trending · {result['generated_at']}")
                for coin in result["trending"]:
                    print(f"  {coin['symbol']:<10} {coin['name']} "
                          f"(rank {coin['rank'] or 'n/a'})")
        elif args.command == "serve":
            from .web import serve
            serve(host=args.host, port=args.port)
    except SourceError as exc:
        print(f"Source unavailable: {exc}", file=sys.stderr)
        print("Tip: keyless CoinGecko is IP rate-limited; wait a minute or set "
              "COINGECKO_API_KEY (free Demo key).", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
