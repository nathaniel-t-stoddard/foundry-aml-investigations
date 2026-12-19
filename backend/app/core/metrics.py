from __future__ import annotations

from prometheus_client import Counter, Histogram

REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)
ACTIONS = Counter("ontology_actions_total", "Action submissions", ["action_type", "outcome"])
SAR_DRAFTS = Counter("sar_drafts_total", "SAR narrative drafts", ["source", "valid"])
LLM_TOKENS = Counter("llm_tokens_total", "Model token usage for SAR drafting", ["kind"])
