from config.config import config, PILL_TRANSITION_MS_RANGE

DEFAULT_TRANSITION_MS = 150
SPRING_BACK_PER_TRANSITION = 350 / DEFAULT_TRANSITION_MS
MAX_OVERSHOOT = 0.20


def get_pill_transition() -> dict[str, float]:
    transition_ms = get_transition_ms()
    return {
        "transition_duration": transition_ms,
        "bounce_duration": transition_ms * SPRING_BACK_PER_TRANSITION / 1000,
        "overshoot": get_overshoot(transition_ms),
    }


def get_transition_ms() -> int:
    low, high = PILL_TRANSITION_MS_RANGE
    return max(low, min(high, int(config.get("pill.TRANSITION_MS"))))


def get_overshoot(transition_ms: int) -> float:
    # bounciest at the default, calmer the further you go either way
    ratio = transition_ms / DEFAULT_TRANSITION_MS
    return MAX_OVERSHOOT * min(ratio, 1 / ratio)
