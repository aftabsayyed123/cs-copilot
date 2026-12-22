"""Counts AI calls, tokens and cost for this process (used by live checks and logs)."""
PRICES = {"gpt-4o-mini": (0.15, 0.60), "gpt-4o": (2.50, 10.00)}      # USD per 1M input / output tokens
TOTALS = {"ai_calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}


def record(response, model: str) -> None:
    usage = getattr(response, "usage", None)
    if usage is None:
        return
    tokens_in, tokens_out = usage.prompt_tokens or 0, usage.completion_tokens or 0
    price_in, price_out = PRICES.get(model, (0.0, 0.0))
    TOTALS["ai_calls"] += 1
    TOTALS["input_tokens"] += tokens_in
    TOTALS["output_tokens"] += tokens_out
    TOTALS["cost_usd"] += (tokens_in * price_in + tokens_out * price_out) / 1_000_000
