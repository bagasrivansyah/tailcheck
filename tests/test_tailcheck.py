"""Offline unit tests: scoring rules + mint parsing (fixtures, no network)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tailcheck.agent import score_market, score_onchain, verdict
from tailcheck.sources import parse_mint_authorities


def test_illiquid_microcap_scores_high():
    flags = score_market({
        "market_cap": 400_000, "total_volume": 1_000, "market_cap_rank": None,
        "price_change_percentage_24h": 55.0, "ath_change_percentage": -99.0,
    })
    assert sum(f.points for f in flags) >= 55
    assert any(f.level == "risk" for f in flags)


def test_liquid_large_cap_scores_low():
    flags = score_market({
        "market_cap": 2_000_000_000, "total_volume": 200_000_000,
        "market_cap_rank": 40, "price_change_percentage_24h": 2.0,
        "ath_change_percentage": -30.0,
    })
    assert sum(f.points for f in flags) == 0


def test_active_authorities_flagged():
    mint = {"is_mint": True, "mint_authority": "Auth111", "freeze_authority": "Frz222"}
    flags = score_onchain(mint, [{"uiAmount": 10}], 1000)
    assert sum(f.points for f in flags) == 45


def test_renounced_and_distributed_ok():
    mint = {"is_mint": True, "mint_authority": None, "freeze_authority": None}
    holders = [{"uiAmount": 5}] * 20
    flags = score_onchain(mint, holders, 1000)
    assert all(f.level == "ok" for f in flags)


def test_holder_concentration():
    mint = {"is_mint": True, "mint_authority": None, "freeze_authority": None}
    flags = score_onchain(mint, [{"uiAmount": 400}], 1000)
    assert any("30%" in f.rule for f in flags)


def test_parse_mint():
    info = {"data": {"parsed": {"type": "mint", "info": {
        "mintAuthority": None, "freezeAuthority": "Frz", "decimals": 6}}}}
    parsed = parse_mint_authorities(info)
    assert parsed["is_mint"] and parsed["decimals"] == 6
    assert parsed["freeze_authority"] == "Frz"
    assert parse_mint_authorities(None)["is_mint"] is False


def test_verdict_bands():
    assert "HIGH" in verdict(80)
    assert "ELEVATED" in verdict(40)
    assert "MODERATE" in verdict(20)
    assert "LOWER" in verdict(0)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"ok {name}")
    print("all tests passed")
