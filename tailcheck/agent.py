"""TailCheck agent: grounded due-diligence memos for Solana long-tail tokens.

Design rule (the track's lens): every number in a memo is traceable to a
CoinGecko API field or a Solana RPC result, and the memo lists exactly
which calls produced it. The risk score is a transparent rule table, not
a black box — each flag shows the rule, the observed value and the points.
TailCheck never trades, never holds keys and never moves funds.
"""
from __future__ import annotations

import re
import time

from .sources import CoinGecko, SolanaRPC, SourceError, parse_mint_authorities

BASE58 = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
SOLANA_CATEGORY = "solana-ecosystem"


def fmt_usd(value) -> str:
    if value is None:
        return "n/a"
    value = float(value)
    if abs(value) >= 1e9:
        return f"${value/1e9:,.2f}B"
    if abs(value) >= 1e6:
        return f"${value/1e6:,.2f}M"
    if abs(value) >= 1e3:
        return f"${value/1e3:,.1f}K"
    if abs(value) >= 1:
        return f"${value:,.2f}"
    return f"${value:.6g}"


def fmt_pct(value) -> str:
    return "n/a" if value is None else f"{float(value):+.1f}%"


class Flag:
    def __init__(self, level: str, rule: str, observed: str, points: int):
        self.level = level          # "risk" | "warn" | "ok"
        self.rule = rule
        self.observed = observed
        self.points = points        # added to risk score (0-100)

    def as_dict(self) -> dict:
        return {"level": self.level, "rule": self.rule,
                "observed": self.observed, "points": self.points}


def score_market(market: dict) -> list[Flag]:
    """Rules over CoinGecko market fields only."""
    flags: list[Flag] = []
    mcap = market.get("market_cap") or 0
    volume = market.get("total_volume") or 0
    rank = market.get("market_cap_rank")

    if mcap and volume:
        ratio = volume / mcap
        if ratio < 0.005:
            flags.append(Flag("risk", "24h volume under 0.5% of market cap (illiquid)",
                              f"vol/mcap = {ratio:.2%}", 25))
        elif ratio < 0.02:
            flags.append(Flag("warn", "24h volume under 2% of market cap (thin)",
                              f"vol/mcap = {ratio:.2%}", 10))
        else:
            flags.append(Flag("ok", "Healthy turnover vs market cap",
                              f"vol/mcap = {ratio:.1%}", 0))
    if mcap and mcap < 1_000_000:
        flags.append(Flag("risk", "Market cap under $1M (deep long tail)",
                          fmt_usd(mcap), 20))
    elif mcap and mcap < 10_000_000:
        flags.append(Flag("warn", "Market cap under $10M", fmt_usd(mcap), 8))
    elif mcap:
        flags.append(Flag("ok", "Market cap above $10M", fmt_usd(mcap), 0))
    if rank is None:
        flags.append(Flag("warn", "No CoinGecko market-cap rank", "unranked", 8))

    change_24h = market.get("price_change_percentage_24h_in_currency")
    if change_24h is None:
        change_24h = market.get("price_change_percentage_24h")
    if change_24h is not None and abs(change_24h) > 40:
        flags.append(Flag("warn", "24h move larger than 40% (unstable)",
                          fmt_pct(change_24h), 10))

    ath_change = market.get("ath_change_percentage")
    if ath_change is not None and ath_change < -95:
        flags.append(Flag("warn", "More than 95% below all-time high",
                          fmt_pct(ath_change), 6))
    return flags


def score_onchain(mint_info: dict, holders: list[dict], supply_ui) -> list[Flag]:
    """Rules over Solana RPC fields only."""
    flags: list[Flag] = []
    if mint_info.get("is_mint"):
        if mint_info.get("mint_authority"):
            flags.append(Flag("risk", "Mint authority still active (supply can be inflated)",
                              mint_info["mint_authority"][:12] + "…", 25))
        else:
            flags.append(Flag("ok", "Mint authority renounced", "none", 0))
        if mint_info.get("freeze_authority"):
            flags.append(Flag("risk", "Freeze authority still active (accounts can be frozen)",
                              mint_info["freeze_authority"][:12] + "…", 20))
        else:
            flags.append(Flag("ok", "Freeze authority renounced", "none", 0))
    if holders and supply_ui:
        top = [h.get("uiAmount") or 0 for h in holders]
        total = float(supply_ui)
        if total > 0:
            top1 = max(top) / total if top else 0
            top10 = sum(sorted(top, reverse=True)[:10]) / total
            if top1 > 0.30:
                flags.append(Flag("risk", "Largest account holds over 30% of supply",
                                  f"top1 = {top1:.1%}", 20))
            elif top1 > 0.15:
                flags.append(Flag("warn", "Largest account holds over 15% of supply",
                                  f"top1 = {top1:.1%}", 10))
            else:
                flags.append(Flag("ok", "No single account over 15% of supply",
                                  f"top1 = {top1:.1%}", 0))
            if top10 > 0.60:
                flags.append(Flag("warn", "Top 10 accounts hold over 60% of supply",
                                  f"top10 = {top10:.1%}", 10))
    return flags


def verdict(score: int) -> str:
    if score >= 55:
        return "HIGH RISK — multiple hard flags; do not touch without deep manual review"
    if score >= 30:
        return "ELEVATED RISK — proceed only with position sizing for total loss"
    if score >= 12:
        return "MODERATE — normal long-tail caution applies"
    return "LOWER RISK for a long-tail token — still not financial advice"


class TailCheck:
    def __init__(self, cg: CoinGecko | None = None, rpc: SolanaRPC | None = None):
        self.cg = cg or CoinGecko()
        self.rpc = rpc or SolanaRPC()

    # -- resolution ----------------------------------------------------
    def resolve(self, query: str) -> dict:
        """Ticker/name -> CoinGecko coin; or a Solana mint address."""
        query = query.strip()
        if BASE58.match(query):
            return {"kind": "mint", "mint": query}
        coins = self.cg.search(query)
        if not coins:
            raise SourceError("CoinGecko", f"no coin matches '{query}'")
        exact = [c for c in coins if c.get("symbol", "").lower() == query.lower()]
        pick = exact[0] if exact else coins[0]
        return {"kind": "coin", "id": pick["id"], "symbol": pick.get("symbol"),
                "name": pick.get("name"), "rank": pick.get("market_cap_rank"),
                "alternatives": [c["id"] for c in coins[1:5]]}

    # -- main memo ------------------------------------------------------
    def check(self, query: str) -> dict:
        started = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
        resolved = self.resolve(query)
        memo: dict = {
            "query": query, "generated_at": started,
            "coingecko_mode": self.cg.mode, "flags": [], "errors": [],
        }
        mint = None
        market = None

        if resolved["kind"] == "coin":
            coin = self.cg.coin(resolved["id"])
            platforms = coin.get("platforms") or {}
            mint = platforms.get("solana") or None
            md = coin.get("market_data") or {}
            markets = self.cg.markets([resolved["id"]])
            market = markets[0] if markets else {}
            memo.update(
                name=coin.get("name"), symbol=(coin.get("symbol") or "").upper(),
                coingecko_id=resolved["id"],
                coingecko_url=f"https://www.coingecko.com/en/coins/{resolved['id']}",
                categories=coin.get("categories") or [],
                genesis_date=coin.get("genesis_date"),
                links={k: v for k, v in (coin.get("links") or {}).items()
                       if k in ("homepage", "twitter_screen_name") and v},
                sentiment_up=coin.get("sentiment_votes_up_percentage"),
                market={
                    "price_usd": market.get("current_price"),
                    "market_cap_usd": market.get("market_cap"),
                    "market_cap_rank": market.get("market_cap_rank"),
                    "volume_24h_usd": market.get("total_volume"),
                    "change_1h": market.get("price_change_percentage_1h_in_currency"),
                    "change_24h": market.get("price_change_percentage_24h_in_currency"),
                    "change_7d": market.get("price_change_percentage_7d_in_currency"),
                    "change_30d": market.get("price_change_percentage_30d_in_currency"),
                    "ath_usd": market.get("ath"),
                    "ath_change_pct": market.get("ath_change_percentage"),
                    "circulating_supply": market.get("circulating_supply"),
                    "total_supply": market.get("total_supply"),
                    "sparkline_7d": (market.get("sparkline_in_7d") or {}).get("price", []),
                    "last_updated": market.get("last_updated"),
                },
                description=((coin.get("description") or {}).get("en") or "")[:400],
            )
            memo["flags"] += [f.as_dict() for f in score_market(market)]
            if not mint:
                memo["flags"].append(Flag(
                    "warn", "No Solana mint listed on CoinGecko for this coin",
                    "platforms.solana empty", 5).as_dict())
        else:
            mint = resolved["mint"]
            memo.update(name="Unknown token (mint lookup)", symbol="?", mint=mint)

        memo["mint"] = mint
        if mint:
            memo["solscan_url"] = f"https://solscan.io/token/{mint}"
            # Each RPC call stands alone: one rate-limited method must not
            # erase the onchain facts the others returned.
            supply, holders, mint_info, sigs, slot = {}, [], {}, [], None
            for label, fn in (
                ("supply", lambda: self.rpc.token_supply(mint)),
                ("holders", lambda: self.rpc.largest_accounts(mint)),
                ("mint", lambda: parse_mint_authorities(self.rpc.account_info(mint))),
                ("sigs", lambda: self.rpc.recent_signatures(mint, limit=20)),
                ("slot", lambda: self.rpc.slot()),
            ):
                try:
                    value = fn()
                except SourceError as exc:
                    memo["errors"].append(str(exc))
                    continue
                if label == "supply":
                    supply = value or {}
                elif label == "holders":
                    holders = value or []
                elif label == "mint":
                    mint_info = value or {}
                elif label == "sigs":
                    sigs = value or []
                else:
                    slot = value
            memo["onchain"] = {
                "supply_ui": supply.get("uiAmount"),
                "decimals": supply.get("decimals"),
                "mint_authority": mint_info.get("mint_authority"),
                "freeze_authority": mint_info.get("freeze_authority"),
                "largest_accounts": [
                    {"address": h.get("address"), "ui_amount": h.get("uiAmount")}
                    for h in holders[:10]
                ],
                "recent_signatures_sampled": len(sigs),
                "latest_signature_time": (
                    sigs[0].get("blockTime") if sigs else None),
                "solana_slot": slot,
            }
            memo["flags"] += [f.as_dict() for f in score_onchain(
                mint_info, holders, supply.get("uiAmount"))]

        memo["risk_score"] = min(100, sum(f["points"] for f in memo["flags"]))
        memo["verdict"] = verdict(memo["risk_score"])
        memo["sources"] = {
            "coingecko_calls": list(self.cg.calls),
            "solana_rpc_calls": list(self.rpc.calls),
            "attribution": "Market data by CoinGecko (https://www.coingecko.com). "
                           "Onchain data from Solana mainnet RPC.",
        }
        return memo

    # -- scout ----------------------------------------------------------
    def scout(self, limit: int = 12) -> dict:
        """Screen the Solana-ecosystem long tail by volume, flag the risky."""
        rows = self.cg.category_markets(SOLANA_CATEGORY, per_page=100)
        screened = []
        for row in rows:
            mcap = row.get("market_cap") or 0
            if mcap >= 500_000_000 or mcap <= 0:
                continue  # scout the long tail, not majors or unpriced rows
            if not (row.get("total_volume") or 0):
                continue
            flags = score_market(row)
            screened.append({
                "id": row.get("id"), "symbol": (row.get("symbol") or "").upper(),
                "name": row.get("name"), "price_usd": row.get("current_price"),
                "market_cap_usd": row.get("market_cap"),
                "volume_24h_usd": row.get("total_volume"),
                "change_24h": row.get("price_change_percentage_24h_in_currency"),
                "risk_score": min(100, sum(f.points for f in flags)),
                "top_flags": [f.rule for f in flags if f.level != "ok"][:3],
            })
            if len(screened) >= limit:
                break
        return {
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
            "category": SOLANA_CATEGORY, "coingecko_mode": self.cg.mode,
            "screened": screened,
            "sources": {"coingecko_calls": list(self.cg.calls),
                        "attribution": "Market data by CoinGecko."},
        }

    def trending(self) -> dict:
        coins = self.cg.trending()
        return {
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
            "trending": [
                {"id": c["item"].get("id"), "symbol": c["item"].get("symbol"),
                 "name": c["item"].get("name"),
                 "rank": c["item"].get("market_cap_rank"),
                 "price_usd": (c["item"].get("data") or {}).get("price")}
                for c in coins[:10]
            ],
            "sources": {"coingecko_calls": list(self.cg.calls),
                        "attribution": "Market data by CoinGecko."},
        }


def render_memo_text(memo: dict) -> str:
    lines = []
    title = f"{memo.get('name','?')} ({memo.get('symbol','?')})"
    lines.append(f"TAILCHECK MEMO — {title}")
    lines.append(f"Generated {memo['generated_at']} · {memo['coingecko_mode']}")
    if memo.get("coingecko_url"):
        lines.append(f"CoinGecko: {memo['coingecko_url']}")
    if memo.get("mint"):
        lines.append(f"Solana mint: {memo['mint']}")
        lines.append(f"Solscan: {memo.get('solscan_url','')}")
    market = memo.get("market") or {}
    if market:
        lines += [
            "",
            f"Price {fmt_usd(market.get('price_usd'))} · "
            f"Market cap {fmt_usd(market.get('market_cap_usd'))} "
            f"(rank {market.get('market_cap_rank') or 'n/a'}) · "
            f"24h volume {fmt_usd(market.get('volume_24h_usd'))}",
            f"Change 1h {fmt_pct(market.get('change_1h'))} · "
            f"24h {fmt_pct(market.get('change_24h'))} · "
            f"7d {fmt_pct(market.get('change_7d'))} · "
            f"30d {fmt_pct(market.get('change_30d'))}",
            f"ATH {fmt_usd(market.get('ath_usd'))} "
            f"({fmt_pct(market.get('ath_change_pct'))} from ATH)",
        ]
    onchain = memo.get("onchain") or {}
    if onchain:
        lines += [
            "",
            f"Onchain supply {onchain.get('supply_ui')} "
            f"(decimals {onchain.get('decimals')}) · slot {onchain.get('solana_slot')}",
            f"Mint authority: {onchain.get('mint_authority') or 'renounced'} · "
            f"Freeze authority: {onchain.get('freeze_authority') or 'renounced'}",
        ]
    lines += ["", f"RISK SCORE {memo['risk_score']}/100 — {memo['verdict']}", ""]
    icon = {"risk": "🔴", "warn": "🟠", "ok": "🟢"}
    for flag in memo["flags"]:
        lines.append(f"{icon[flag['level']]} {flag['rule']} "
                     f"[{flag['observed']}] (+{flag['points']})")
    for error in memo.get("errors", []):
        lines.append(f"⚠️ Source unavailable: {error}")
    lines += ["", "Sources (every number above comes from these calls):"]
    for call in memo["sources"]["coingecko_calls"]:
        lines.append(f"  CoinGecko {call}")
    for call in memo["sources"]["solana_rpc_calls"]:
        lines.append(f"  Solana RPC {call}")
    lines.append(memo["sources"]["attribution"])
    lines.append("Research only. Not financial advice. TailCheck never trades.")
    return "\n".join(lines)
