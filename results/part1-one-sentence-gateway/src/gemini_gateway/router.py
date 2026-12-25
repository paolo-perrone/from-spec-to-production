"""Request routing logic between fast and strong Gemini models."""

from __future__ import annotations

import math
import re
from collections.abc import Callable

from gemini_gateway.config import GatewayConfig
from gemini_gateway.models import GatewayRequest, RoutingDecision

_COMPLEX_PATTERN = re.compile(
    r"\b("
    r"architect|architecture|design pattern|refactor|debug|root cause|"
    r"trade-?off|prove|proof|theorem|derive|algorithm|time complexity|big-o|"
    r"concurrency|deadlock|race condition|security|vulnerability|audit|"
    r"migration|distributed|consensus|optimize|benchmark|compare and contrast|"
    r"step by step|deep dive|system design|in-depth|analyze thoroughly"
    r")\b",
    re.IGNORECASE,
)

_SIMPLE_PATTERN = re.compile(
    r"\b("
    r"translate|summarize briefly|tl;?dr|extract|classify|sentiment|"
    r"yes or no|one sentence|define|what is|who is|capital of|hello|hi"
    r")\b",
    re.IGNORECASE,
)

_DEBUG_ARTIFACT_PATTERN = re.compile(r"(```|Traceback|Exception|Error:|Stack trace)", re.IGNORECASE)
_NUMBERED_LIST_PATTERN = re.compile(r"(?m)^\s*\d+[\.\)]\s+")


def estimate_token_count(text: str) -> int:
    """Estimate token count cheaply without calling an external tokenizer."""
    if not text:
        return 0
    return max(math.ceil(len(text) / 4), len(text.split()))


class ModelRouter:
    """Routes requests between configured fast and strong Gemini models."""

    def __init__(
        self,
        config: GatewayConfig,
        llm_classifier: Callable[[str], str] | None = None,
    ) -> None:
        self._config = config
        self._llm_classifier = llm_classifier

    def route(self, request: GatewayRequest) -> RoutingDecision:
        """Select the target Gemini model and explain the routing rationale."""
        requested_model = request.model.strip()
        lowered = requested_model.lower()

        if lowered == "fast":
            return RoutingDecision(
                tier="fast",
                model=self._config.fast_model,
                reason="Explicit fast tier requested.",
                score=0.0,
                signals=["explicit:fast"],
            )
        if lowered == "strong":
            return RoutingDecision(
                tier="strong",
                model=self._config.strong_model,
                reason="Explicit strong tier requested.",
                score=1.0,
                signals=["explicit:strong"],
            )
        if lowered != "auto":
            return RoutingDecision(
                tier="explicit",
                model=requested_model,
                reason=f"Explicit model {requested_model!r} requested.",
                score=0.5,
                signals=[f"explicit:model:{requested_model}"],
            )

        strategy = request.routing_strategy or self._config.routing_strategy
        if strategy == "fast_only":
            return RoutingDecision(
                tier="fast",
                model=self._config.fast_model,
                reason="Routing strategy set to fast_only.",
                score=0.0,
                signals=["strategy:fast_only"],
            )
        if strategy == "strong_only":
            return RoutingDecision(
                tier="strong",
                model=self._config.strong_model,
                reason="Routing strategy set to strong_only.",
                score=1.0,
                signals=["strategy:strong_only"],
            )

        combined_text = request.combined_user_text()
        est_tokens = estimate_token_count(combined_text)

        if strategy == "length":
            if est_tokens >= self._config.long_prompt_tokens:
                return RoutingDecision(
                    tier="strong",
                    model=self._config.strong_model,
                    reason=f"Estimated prompt length ({est_tokens} tokens) reached threshold.",
                    score=1.0,
                    signals=[f"length:{est_tokens}>={self._config.long_prompt_tokens}"],
                )
            return RoutingDecision(
                tier="fast",
                model=self._config.fast_model,
                reason=f"Estimated prompt length ({est_tokens} tokens) below strong threshold.",
                score=0.0,
                signals=[f"length:{est_tokens}<{self._config.long_prompt_tokens}"],
            )

        decision = self._route_heuristic(request, combined_text, est_tokens)
        if strategy == "llm_hybrid" and self._llm_classifier is not None:
            margin = 0.15
            if abs(decision.score - self._config.complexity_threshold) <= margin:
                return self._consult_llm_classifier(combined_text, decision)
        return decision

    def _route_heuristic(
        self,
        request: GatewayRequest,
        combined_text: str,
        est_tokens: int,
    ) -> RoutingDecision:
        score = 0.10
        signals: list[str] = []

        if est_tokens >= self._config.long_prompt_tokens:
            score += 0.45
            signals.append(f"long_prompt:{est_tokens}_tokens")
        elif est_tokens >= max(1, self._config.long_prompt_tokens // 2):
            score += 0.20
            signals.append(f"medium_prompt:{est_tokens}_tokens")

        _, turns = request.normalized_turns()
        if len(turns) >= self._config.long_conversation_turns:
            score += 0.20
            signals.append(f"multi_turn:{len(turns)}")

        if request.thinking_level in {"high", "xhigh"}:
            score += 0.45
            signals.append(f"thinking_level:{request.thinking_level}")
        elif request.thinking_level == "medium":
            score += 0.30
            signals.append("thinking_level:medium")

        if _DEBUG_ARTIFACT_PATTERN.search(combined_text):
            score += 0.22
            signals.append("code_or_debug_context")

        complex_matches = sorted({m.group(0).lower() for m in _COMPLEX_PATTERN.finditer(combined_text)})
        if complex_matches:
            score += min(0.55, 0.28 + 0.14 * (len(complex_matches) - 1))
            signals.append(f"complex_keywords:{','.join(complex_matches[:4])}")

        numbered_items = len(_NUMBERED_LIST_PATTERN.findall(combined_text))
        question_marks = combined_text.count("?")
        if numbered_items >= 3 or question_marks >= 3:
            score += 0.18
            signals.append("multi_part_query")

        if request.response_mime_type == "application/json" and est_tokens > 300:
            score += 0.12
            signals.append("structured_large_json")

        if not complex_matches and not _DEBUG_ARTIFACT_PATTERN.search(combined_text) and est_tokens < 120:
            if _SIMPLE_PATTERN.search(combined_text):
                score -= 0.10
                signals.append("simple_task_pattern")

        score = round(max(0.0, min(1.0, score)), 4)
        if score >= self._config.complexity_threshold:
            return RoutingDecision(
                tier="strong",
                model=self._config.strong_model,
                reason=f"Complexity score {score:.2f} >= {self._config.complexity_threshold:.2f} ({', '.join(signals) or 'default'}).",
                score=score,
                signals=signals,
            )

        return RoutingDecision(
            tier="fast",
            model=self._config.fast_model,
            reason=f"Complexity score {score:.2f} < {self._config.complexity_threshold:.2f} ({', '.join(signals) or 'lightweight_request'}).",
            score=score,
            signals=signals or ["lightweight_request"],
        )

    def _consult_llm_classifier(
        self,
        combined_text: str,
        heuristic_decision: RoutingDecision,
    ) -> RoutingDecision:
        try:
            verdict = self._llm_classifier(combined_text).strip().upper()
        except Exception as exc:
            return RoutingDecision(
                tier=heuristic_decision.tier,
                model=heuristic_decision.model,
                reason=f"{heuristic_decision.reason} [hybrid classifier fallback: {exc}]",
                score=heuristic_decision.score,
                signals=[*heuristic_decision.signals, "llm_classifier:error_fallback"],
            )

        if "STRONG" in verdict:
            return RoutingDecision(
                tier="strong",
                model=self._config.strong_model,
                reason=f"Borderline score {heuristic_decision.score:.2f}; hybrid classifier selected STRONG.",
                score=heuristic_decision.score,
                signals=[*heuristic_decision.signals, "llm_classifier:strong"],
            )
        return RoutingDecision(
            tier="fast",
            model=self._config.fast_model,
            reason=f"Borderline score {heuristic_decision.score:.2f}; hybrid classifier selected FAST.",
            score=heuristic_decision.score,
            signals=[*heuristic_decision.signals, "llm_classifier:fast"],
        )
