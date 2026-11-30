import re
from collections.abc import Iterator


def chunks(text: str, size: int = 2000, overlap: int = 200) -> Iterator[tuple[int, int, str]]:
    """Return exact character spans; no normalization that could invalidate later citations."""
    if not 0 <= overlap < size:
        raise ValueError("require 0 <= overlap < size")
    boundaries = [m.start() for m in re.finditer(r"(?m)^#{1,6} |\n\n", text)]
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            candidates = [b for b in boundaries if start + size // 2 <= b <= end]
            if candidates:
                end = candidates[-1]
        yield start, end, text[start:end]
        if end == len(text):
            break
        start = max(start + 1, end - overlap)
