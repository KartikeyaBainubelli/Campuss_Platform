"""Pure grading logic (no DB) so it is easy to unit test."""


def grade_point(total: float) -> int:
    for cutoff, gp in ((90, 10), (80, 9), (70, 8), (60, 7), (50, 6), (40, 5)):
        if total >= cutoff:
            return gp
    return 0


def sgpa(items: list[tuple[int, float]]) -> float:
    """items = [(credits, total_out_of_100), ...]"""
    credits = sum(c for c, _ in items)
    if not credits:
        return 0.0
    return round(sum(c * grade_point(t) for c, t in items) / credits, 2)
