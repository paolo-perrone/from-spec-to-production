"""Command-line interface for running and inspecting the Gemini LLM gateway."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

import uvicorn

from gemini_gateway.api import create_app
from gemini_gateway.config import GatewayConfig
from gemini_gateway.gateway import GeminiGateway
from gemini_gateway.models import GatewayRequest


def _config_from_args(args: argparse.Namespace) -> GatewayConfig:
    cfg = GatewayConfig.from_env()
    updates: dict[str, object] = {}
    if getattr(args, "db_path", None):
        updates["db_path"] = args.db_path
        if cfg.jsonl_log_path is not None:
            updates["jsonl_log_path"] = str(Path(args.db_path).with_name("cost_log.jsonl"))
    if getattr(args, "fast_model", None):
        updates["fast_model"] = args.fast_model
    if getattr(args, "strong_model", None):
        updates["strong_model"] = args.strong_model
    if getattr(args, "strategy", None):
        updates["routing_strategy"] = args.strategy
    if getattr(args, "mock", False):
        updates["mock_mode"] = True
    return replace(cfg, **updates)  # type: ignore[arg-type]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gemini-gateway",
        description="LLM gateway for fast/strong Gemini routing, request caching, and cost logging.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    serve_p = sub.add_parser("serve", help="Start the FastAPI gateway server.")
    serve_p.add_argument("--host", default="127.0.0.1")
    serve_p.add_argument("--port", type=int, default=8000)
    serve_p.add_argument("--mock", action="store_true", help="Use offline mock provider instead of live Gemini API.")
    serve_p.add_argument("--fast-model", default=None)
    serve_p.add_argument("--strong-model", default=None)
    serve_p.add_argument(
        "--strategy",
        choices=["heuristic", "length", "fast_only", "strong_only", "llm_hybrid"],
        default=None,
    )
    serve_p.add_argument("--db-path", default=None)

    ask_p = sub.add_parser("ask", help="Send a prompt through the gateway directly.")
    ask_p.add_argument("prompt", help="Prompt text to send.")
    ask_p.add_argument("--model", default="auto", help="auto | fast | strong | explicit Gemini model ID")
    ask_p.add_argument("--system", default=None, help="Optional system instruction.")
    ask_p.add_argument("--no-cache", action="store_true", help="Bypass request cache.")
    ask_p.add_argument("--mock", action="store_true", help="Use offline mock provider.")
    ask_p.add_argument("--db-path", default=None)
    ask_p.add_argument("--json", action="store_true", help="Output full JSON response.")

    stats_p = sub.add_parser("stats", help="Display aggregated cost, routing, and cache stats.")
    stats_p.add_argument("--db-path", default=None)
    stats_p.add_argument("--json", action="store_true")

    logs_p = sub.add_parser("logs", help="Display recent request cost logs.")
    logs_p.add_argument("--limit", type=int, default=20)
    logs_p.add_argument("--db-path", default=None)
    logs_p.add_argument("--json", action="store_true")

    clear_p = sub.add_parser("cache-clear", help="Clear cached gateway responses.")
    clear_p.add_argument("--expired-only", action="store_true")
    clear_p.add_argument("--db-path", default=None)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    config = _config_from_args(args)

    if args.command == "serve":
        app = create_app(config=config)
        uvicorn.run(app, host=args.host, port=args.port)
        return 0

    gateway = GeminiGateway(config=config)
    try:
        if args.command == "ask":
            res = gateway.generate(
                GatewayRequest(
                    prompt=args.prompt,
                    system_instruction=args.system,
                    model=args.model,
                    use_cache=not args.no_cache,
                )
            )
            if args.json:
                print(res.model_dump_json(indent=2))
            else:
                print(f"[{res.route.tier}:{res.model} | cache={'HIT' if res.cache_hit else 'MISS'} | cost=${res.cost_usd:.6f}]")
                print(res.text)
            return 0

        if args.command == "stats":
            summary = gateway.stats().model_dump()
            summary["cache"] = gateway.cache_stats()
            if args.json:
                print(json.dumps(summary, indent=2))
            else:
                print(
                    f"Requests: {summary['total_requests']} "
                    f"(fast={summary['fast_requests']}, strong={summary['strong_requests']}, "
                    f"cache_hits={summary['cache_hits']} [{summary['cache_hit_rate'] * 100:.1f}%])"
                )
                print(
                    f"Tokens:   total={summary['total_tokens']} "
                    f"(prompt={summary['total_prompt_tokens']}, output={summary['total_output_tokens']}, "
                    f"thinking={summary['total_thinking_tokens']})"
                )
                print(
                    f"Spend:    ${summary['total_cost_usd']:.6f} | "
                    f"Cache savings: ${summary['total_cache_savings_usd']:.6f} | "
                    f"Routing savings: ${summary['total_routing_savings_usd']:.6f}"
                )
            return 0

        if args.command == "logs":
            items = gateway.logs(limit=args.limit)
            if args.json:
                print(json.dumps(items, indent=2))
            else:
                for item in items:
                    status_tag = "HIT" if item["cache_hit"] else "MISS"
                    print(
                        f"{item['created_at']} | {item['tier']}:{item['model']} | "
                        f"{status_tag} | tokens={item['total_tokens']} | "
                        f"cost=${item['cost_usd']:.6f} | saved=${item['saved_cost_usd']:.6f}"
                    )
            return 0

        if args.command == "cache-clear":
            removed = gateway.clear_cache(expired_only=args.expired_only)
            print(f"Removed {removed} cache entries.")
            return 0
    finally:
        gateway.close()

    return 1


if __name__ == "__main__":
    sys.exit(main())
