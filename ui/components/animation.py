"""Pure wheel geometry; angles are counterclockwise radians from +x."""
import math

TAU = math.tau
POINTER = math.pi / 2


def sector_width(count):
    if not isinstance(count, int) or count < 2:
        raise ValueError('At least two sectors required')
    return TAU / count


def selected_index(count, rotation):
    return min(count - 1, int(((POINTER - rotation) % TAU) / sector_width(count)))


def target_rotation(count, index, start=0.0, turns=4):
    width = sector_width(count)
    if not 0 <= index < count or turns < 1:
        raise ValueError('Invalid sector or turns')
    desired = POINTER - (index + 0.5) * width
    return start + turns * TAU + (desired - start) % TAU


def rotation_at(start, end, progress):
    """Cubic ease-out, clamped to exact endpoints."""
    if progress <= 0:
        return start
    if progress >= 1:
        return end
    return start + (end - start) * (1 - (1 - progress)**3)
