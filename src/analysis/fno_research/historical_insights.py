"""Historical Insights Engine — learns from 234K+ feature rows to predict large moves.

This module distils the one-time historical analysis into actionable probability
estimates that the live ranking system can use in real time.

Key findings from 182 symbols × 5 years of daily data:
  1. Composite score 80+ → 21.7% hit rate for +5% in 5d (vs 15% baseline)
  2. HV20 is the strongest single predictor (corr=0.035 with 5d return)
  3. BB Width Q5 (>16.7%) → 21.8% hit rate
  4. RSI Q1 (<37, oversold) → 16.8% hit rate (best for bull bounce)
  5. ROC-5 Q1 (<-2.8%, recent drop) → 19.9% hit rate (mean-reversion)
  6. Monthly POC Q1 (far below, <-3.7%) → 19.3% hit rate (value bounce)
  7. Vol regime 0.7-0.9 → cheap options + breakout potential (best risk/reward)
  8. Vol regime >1.3 → highest raw hit rate (17.6%) but expensive options

Usage:
    from src.analysis.fno_research.historical_insights import (
        compute_move_probability,
        classify_setup,
        get_historical_context,
    )

    prob = compute_move_probability(features)
    setup = classify_setup(features)
    context = get_historical_context(features)
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from src.utils.logger import get_logger

logger = get_logger(__name__)


# ── Probability calibration tables (from historical analysis) ────────────────
# Derived from: GET /historical/probability, GET /historical/factor quintiles

# Composite score bucket → P(+5% in 5d)
_PROB_BY_COMPOSITE: dict[int, float] = {
    20: 0.154,
    30: 0.165,
    40: 0.168,
    50: 0.153,
    60: 0.153,
    70: 0.151,
    80: 0.217,  # genuine edge — 40% above baseline
}

# Factor quintile → P(+5% in 5d)
# Indexed by factor name → list of (threshold, probability) breakpoints
_FACTOR_PROB: dict[str, list[tuple[float, float]]] = {
    # BB Width: monotonically increasing (wider = more moves)
    "bb_width": [
        (7.1, 0.103),    # Q1: tight bands, low probability
        (9.6, 0.137),    # Q2
        (12.4, 0.157),   # Q3
        (16.7, 0.175),   # Q4
        (999, 0.218),     # Q5: wide bands, highest probability
    ],
    # RSI: mean-reversion (lower = better for bulls)
    "rsi_14": [
        (37, 0.168),      # Q1: oversold, best bounce probability
        (47.5, 0.160),    # Q2
        (57, 0.163),      # Q3
        (67.6, 0.153),    # Q4
        (999, 0.147),     # Q5: overbought, lowest upside probability
    ],
    # ROC-5: recent drop = best bounce (mean-reversion dominant)
    "roc_5": [
        (-2.8, 0.199),   # Q1: big recent drop → strongest bounce
        (-0.6, 0.143),   # Q2
        (1.2, 0.135),    # Q3: flat → worst
        (3.5, 0.139),    # Q4
        (999, 0.174),     # Q5: big recent rip → momentum continuation
    ],
    # Monthly POC distance: far below POC = value bounce
    "monthly_poc_pct": [
        (-3.7, 0.193),   # Q1: far below POC → value bounce
        (-0.7, 0.143),   # Q2
        (0.7, 0.153),    # Q3: at POC → neutral
        (3.4, 0.140),    # Q4
        (999, 0.160),     # Q5: far above POC
    ],
    # Volume ratio: higher = more conviction
    "vol_ratio": [
        (0.5, 0.142),    # Q1: low volume → weak signal
        (0.7, 0.144),    # Q2
        (0.9, 0.152),    # Q3
        (1.3, 0.166),    # Q4
        (999, 0.186),     # Q5: high volume → strong conviction
    ],
    # ADX: trend strength (weak monotonic)
    "adx_14": [
        (15, 0.156),     # Q1: no trend
        (21.4, 0.156),   # Q2
        (29.4, 0.156),   # Q3
        (41.7, 0.159),   # Q4
        (999, 0.162),     # Q5: strong trend
    ],
}

# Vol regime → hit rate and strategy recommendation
_VOL_REGIME_PROFILES: dict[str, dict[str, Any]] = {
    "deep_contraction": {
        "range": (0, 0.7),
        "hit_rate_5pct": 0.141,
        "avg_ret_5d": 0.23,
        "option_cost": "very_cheap",
        "strategy": "Buy options on breakout confirmation. Tight stop, let winners run.",
        "risk_reward": "excellent",  # cheap premium, big potential
    },
    "mild_contraction": {
        "range": (0.7, 0.9),
        "hit_rate_5pct": 0.145,
        "avg_ret_5d": 0.29,
        "option_cost": "cheap",
        "strategy": "Prime swing zone. Buy ATM options, 2-3 week expiry. Best risk/reward.",
        "risk_reward": "very_good",
    },
    "neutral": {
        "range": (0.9, 1.1),
        "hit_rate_5pct": 0.160,
        "avg_ret_5d": 0.46,
        "option_cost": "fair",
        "strategy": "Standard directional trades. OTM options viable if conviction high.",
        "risk_reward": "good",
    },
    "mild_expansion": {
        "range": (1.1, 1.3),
        "hit_rate_5pct": 0.173,
        "avg_ret_5d": 0.45,
        "option_cost": "expensive",
        "strategy": "Momentum trades. Use spreads to cap premium cost.",
        "risk_reward": "moderate",
    },
    "high_expansion": {
        "range": (1.3, 999),
        "hit_rate_5pct": 0.176,
        "avg_ret_5d": 0.54,
        "option_cost": "very_expensive",
        "strategy": "Highest hit rate but expensive options. Use bull put spreads or stock futures.",
        "risk_reward": "poor",  # high premium offsets the edge
    },
}


# ── Setup archetypes (pattern matching) ──────────────────────────────────────

@dataclass
class SetupArchetype:
    """Named setup pattern with historical edge statistics."""
    name: str
    description: str
    conditions: dict[str, tuple[str, float]]  # factor → (operator, threshold)
    historical_hit_rate: float     # P(+5% in 5d) when ALL conditions met
    historical_avg_ret_5d: float   # Average 5d return
    historical_avg_mfe_5d: float   # Average MFE (max favorable excursion)
    option_strategy: str           # Recommended option strategy
    risk_level: str                # low / medium / high


# Top-performing setup archetypes identified from factor analysis
SETUP_ARCHETYPES: list[SetupArchetype] = [
    SetupArchetype(
        name="Volatility Breakout",
        description="Wide Bollinger + high volume surge after contraction period",
        conditions={
            "bb_width": (">=", 16.7),
            "vol_ratio": (">=", 1.3),
            "vol_regime": ("<=", 0.9),  # was contracting, now breaking out
        },
        historical_hit_rate=0.22,
        historical_avg_ret_5d=0.55,
        historical_avg_mfe_5d=4.20,
        option_strategy="Buy ATM CE, 2-week expiry. Cheap premium due to prior contraction.",
        risk_level="medium",
    ),
    SetupArchetype(
        name="Oversold Bounce",
        description="Low RSI + price far below monthly POC + recent sharp drop",
        conditions={
            "rsi_14": ("<=", 37),
            "monthly_poc_pct": ("<=", -3.7),
            "roc_5": ("<=", -2.8),
        },
        historical_hit_rate=0.20,
        historical_avg_ret_5d=0.65,
        historical_avg_mfe_5d=4.01,
        option_strategy="Buy ATM/slight-OTM CE. Mean-reversion setup — quick 3-5 day hold.",
        risk_level="medium",
    ),
    SetupArchetype(
        name="Momentum Continuation",
        description="Strong trend (ADX>30) + expanding vol + high RS",
        conditions={
            "adx_14": (">=", 30),
            "vol_regime": (">=", 1.1),
            "roc_20": (">=", 3.0),
        },
        historical_hit_rate=0.17,
        historical_avg_ret_5d=0.50,
        historical_avg_mfe_5d=3.90,
        option_strategy="Bull call spread to cap premium cost. Ride the trend.",
        risk_level="medium",
    ),
    SetupArchetype(
        name="Value Area Retest",
        description="Price at monthly VAL with contraction → bounce to POC",
        conditions={
            "monthly_poc_pct": ("<=", -2.0),
            "bb_width": ("<=", 9.6),
            "rsi_14": ("<=", 47.5),
        },
        historical_hit_rate=0.16,
        historical_avg_ret_5d=0.40,
        historical_avg_mfe_5d=3.50,
        option_strategy="Buy slightly OTM CE with tight stop below VAL.",
        risk_level="low",
    ),
    SetupArchetype(
        name="High-Conviction Composite",
        description="Composite score 75+ (extremely rare but highest edge)",
        conditions={
            "composite_score": (">=", 75),
        },
        historical_hit_rate=0.22,
        historical_avg_ret_5d=0.58,
        historical_avg_mfe_5d=4.69,
        option_strategy="Size up. ATM CE with 2+ week expiry. Highest conviction setup.",
        risk_level="high",  # high conviction = larger size → higher absolute risk
    ),
]


# ── Core functions ───────────────────────────────────────────────────────────

def _lookup_factor_prob(factor: str, value: float) -> float:
    """Look up the historical probability for a factor value using quintile breakpoints."""
    breakpoints = _FACTOR_PROB.get(factor)
    if not breakpoints:
        return 0.155  # baseline probability
    for threshold, prob in breakpoints:
        if value <= threshold:
            return prob
    return breakpoints[-1][1]


def compute_move_probability(features: dict[str, float]) -> dict[str, Any]:
    """Compute probability estimates for a symbol based on current live features.

    Combines factor-level probabilities using a Bayesian-like approach:
    each factor's deviation from baseline adjusts the overall probability.

    Args:
        features: Dict with keys like rsi_14, bb_width, vol_ratio, etc.
                  Can come from live ranking or historical features.

    Returns:
        Dict with probability estimates and contributing factors.
    """
    baseline = 0.155  # overall baseline P(+5% in 5d) across all data

    # Composite score probability (strongest single signal)
    composite = features.get("composite_score", 50)
    bucket = min(80, max(20, int(composite // 10) * 10))
    composite_prob = _PROB_BY_COMPOSITE.get(bucket, baseline)

    # Factor-level probabilities
    factor_probs: dict[str, float] = {}
    for factor in _FACTOR_PROB:
        val = features.get(factor)
        if val is not None:
            factor_probs[factor] = _lookup_factor_prob(factor, val)

    # Bayesian combination: each factor adjusts the prior multiplicatively
    # P_combined = baseline × Π(factor_prob / baseline)
    # This rewards convergence (multiple factors agreeing) and penalises divergence
    combined = baseline
    if factor_probs:
        for fprob in factor_probs.values():
            # Likelihood ratio: how much this factor shifts us from baseline
            lr = fprob / baseline if baseline > 0 else 1.0
            combined *= lr
        # Blend with composite (50% composite, 50% factor-combined)
        combined = 0.5 * composite_prob + 0.5 * combined

    # Cap at reasonable bounds
    combined = min(0.40, max(0.05, combined))

    # Identify top contributing factors (sorted by how much they deviate from baseline)
    factor_contributions = []
    for factor, fprob in factor_probs.items():
        edge = (fprob - baseline) / baseline * 100  # % edge over baseline
        factor_contributions.append({
            "factor": factor,
            "value": features.get(factor, 0),
            "probability": round(fprob * 100, 1),
            "edge_pct": round(edge, 1),
            "signal": "bullish" if fprob > baseline else "bearish" if fprob < baseline else "neutral",
        })
    factor_contributions.sort(key=lambda x: abs(x["edge_pct"]), reverse=True)

    return {
        "probability_5pct_5d": round(combined * 100, 1),
        "baseline_probability": round(baseline * 100, 1),
        "edge_over_baseline": round((combined - baseline) / baseline * 100, 1),
        "composite_score": composite,
        "composite_bucket_prob": round(composite_prob * 100, 1),
        "factor_contributions": factor_contributions[:5],  # top 5 factors
        "confidence": _confidence_level(combined, len(factor_probs)),
    }


def _confidence_level(prob: float, n_factors: int) -> str:
    """Rate confidence based on probability and number of agreeing factors."""
    if prob >= 0.20 and n_factors >= 4:
        return "high"
    if prob >= 0.17 and n_factors >= 3:
        return "medium"
    if prob >= 0.15:
        return "low"
    return "no_edge"


def classify_vol_regime(vol_regime: float) -> dict[str, Any]:
    """Classify volatility regime and return trading guidance.

    Args:
        vol_regime: hv_20 / hv_60 ratio

    Returns:
        Regime classification with strategy guidance.
    """
    for name, profile in _VOL_REGIME_PROFILES.items():
        lo, hi = profile["range"]
        if lo <= vol_regime < hi:
            return {
                "regime": name,
                "vol_regime": round(vol_regime, 3),
                "hit_rate_5pct": round(profile["hit_rate_5pct"] * 100, 1),
                "avg_ret_5d": profile["avg_ret_5d"],
                "option_cost": profile["option_cost"],
                "strategy": profile["strategy"],
                "risk_reward": profile["risk_reward"],
            }
    # Default to neutral
    return {
        "regime": "neutral",
        "vol_regime": round(vol_regime, 3),
        "hit_rate_5pct": 16.0,
        "avg_ret_5d": 0.46,
        "option_cost": "fair",
        "strategy": "Standard directional trades.",
        "risk_reward": "good",
    }


def classify_setup(features: dict[str, float]) -> list[dict[str, Any]]:
    """Match current features against known setup archetypes.

    Returns list of matching setups with their historical edge, sorted by
    historical hit rate (best first).
    """
    matches: list[dict[str, Any]] = []

    for arch in SETUP_ARCHETYPES:
        all_match = True
        matched_conditions: list[str] = []

        for factor, (op, threshold) in arch.conditions.items():
            val = features.get(factor)
            if val is None:
                all_match = False
                break
            if op == ">=" and val < threshold:
                all_match = False
                break
            if op == "<=" and val > threshold:
                all_match = False
                break
            if op == ">" and val <= threshold:
                all_match = False
                break
            if op == "<" and val >= threshold:
                all_match = False
                break
            matched_conditions.append(f"{factor} {op} {threshold} (actual: {round(val, 2)})")

        if all_match:
            matches.append({
                "setup": arch.name,
                "description": arch.description,
                "conditions_met": matched_conditions,
                "historical_hit_rate": round(arch.historical_hit_rate * 100, 1),
                "historical_avg_ret_5d": arch.historical_avg_ret_5d,
                "historical_avg_mfe_5d": arch.historical_avg_mfe_5d,
                "option_strategy": arch.option_strategy,
                "risk_level": arch.risk_level,
            })

    matches.sort(key=lambda x: x["historical_hit_rate"], reverse=True)
    return matches


def get_historical_context(features: dict[str, float]) -> dict[str, Any]:
    """Complete historical context for a live symbol — combines probability,
    vol regime, and setup matching into a single analysis.

    This is the main entry point the live system should call for each candidate.
    """
    prob = compute_move_probability(features)
    vol_regime_val = features.get("vol_regime", 1.0)
    regime = classify_vol_regime(vol_regime_val)
    setups = classify_setup(features)

    # Overall assessment
    prob_5d = prob["probability_5pct_5d"]
    if prob_5d >= 20 and setups:
        assessment = "STRONG_SETUP"
        action = "Size up — multiple historical edges converge. Follow option strategy from setup."
    elif prob_5d >= 17:
        assessment = "MODERATE_EDGE"
        action = "Standard position size. Use the vol regime guidance for option selection."
    elif prob_5d >= 15:
        assessment = "MARGINAL"
        action = "Reduce size or pass. Edge is thin — only trade with additional confirmation."
    else:
        assessment = "NO_EDGE"
        action = "Skip. Historical data shows no positive expectancy at these factor levels."

    return {
        "assessment": assessment,
        "action": action,
        "probability": prob,
        "vol_regime": regime,
        "matching_setups": setups,
        "n_setups_matched": len(setups),
    }


def enrich_candidates_with_history(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Enrich a list of live candidate dicts with historical probability context.

    Called by the /candidates endpoint to add prediction data to each candidate.
    """
    for c in candidates:
        # Build features dict from candidate's factor scores + raw indicators
        features: dict[str, float] = {}

        # From factors sub-dict
        factors = c.get("factors", {})

        # Map live factor names to historical feature names
        if "composite_score" in c:
            features["composite_score"] = float(c["composite_score"])
        if "short_swing_score" in c:
            features["short_swing_score"] = float(c["short_swing_score"])

        # Raw indicators (set from the ranking engine's intermediate values)
        for key in ["rsi_14", "bb_width", "vol_ratio", "adx_14", "roc_5",
                     "roc_20", "monthly_poc_pct", "weekly_poc_pct", "hv_20",
                     "hv_60", "vol_regime", "atr_pct"]:
            if key in c:
                features[key] = float(c[key])

        if features:
            ctx = get_historical_context(features)
            c["historical_context"] = {
                "assessment": ctx["assessment"],
                "probability_5pct_5d": ctx["probability"]["probability_5pct_5d"],
                "edge_over_baseline": ctx["probability"]["edge_over_baseline"],
                "confidence": ctx["probability"]["confidence"],
                "vol_regime": ctx["vol_regime"]["regime"],
                "option_cost": ctx["vol_regime"]["option_cost"],
                "strategy_hint": ctx["vol_regime"]["strategy"],
                "matching_setups": [s["setup"] for s in ctx["matching_setups"]],
                "top_factor": (ctx["probability"]["factor_contributions"][0]
                               if ctx["probability"]["factor_contributions"] else None),
            }
        else:
            c["historical_context"] = None

    return candidates
