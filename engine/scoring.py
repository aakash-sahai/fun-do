"""Normalized vote scoring; abstentions are excluded from the denominator."""
def normalized_score(mode, up, neutral, down, eligible):
    if mode not in ('Truth', 'Dare'):
        raise ValueError('Unknown scoring mode')
    if any(type(n) is not int or n < 0 for n in (up, neutral, down, eligible)):
        raise ValueError('Vote counts and eligibility must be nonnegative integers')
    total = up + neutral + down
    if total > eligible:
        raise ValueError('Votes exceed eligible voters')
    if not total:
        raise ValueError('No votes; skip scoring instead')
    # Exact integer arithmetic: nearest integer, ties away from zero.
    numerator = 100 * up + 50 * neutral if mode == 'Truth' else 100 * (up - down)
    magnitude = (2 * abs(numerator) + total) // (2 * total)
    return -magnitude if numerator < 0 else magnitude
