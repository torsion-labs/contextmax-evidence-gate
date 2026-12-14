"""Unit tests for SubQSavantClient transport hardening and strict JSON parsing."""

import pytest

from contextmax_gate.savant_client import SubQSavantClient, compute_usage, parse_savant_payload


def test_client_rejects_invalid_key_and_insecure_url() -> None:
    with pytest.raises(ValueError, match="ASCII SUBQ_API_KEY"):
        SubQSavantClient(api_key="bad\nkey")

    with pytest.raises(ValueError, match="https://"):
        SubQSavantClient(api_key="valid_test_key", base_url="http://api.subq.ai")


def test_parse_rejects_duplicate_json_keys() -> None:
    bad_json = '{"answered": true, "answered": false, "answer": "x", "citations": []}'
    with pytest.raises(ValueError, match="Duplicate JSON key"):
        parse_savant_payload(bad_json)


def test_parse_strips_markdown_fences() -> None:
    fenced = '```json\n{"answered": false, "answer": "Not found", "citations": []}\n```'
    parsed = parse_savant_payload(fenced)
    assert parsed.answered is False
    assert parsed.answer == "Not found"


def test_compute_usage_and_cached_discount() -> None:
    usage = compute_usage(
        {
            "prompt_tokens": 1_000_000,
            "completion_tokens": 10_000,
            "prompt_tokens_details": {"cached_tokens": 800_000},
        },
        latency_ms=1234.5,
    )
    # 200k uncached * $0.10/M ($0.02) + 800k cached * $0.01/M ($0.008) + 10k out * $0.50/M ($0.005)
    assert usage.cost_usd == pytest.approx(0.033, rel=1e-5)
    assert usage.latency_ms == 1234.5
