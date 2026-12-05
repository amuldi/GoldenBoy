"""Type checks for values read from JSON config and state files, so a wrong
type becomes a named error or a skipped line instead of a traceback."""
import math
from typing import Any, Iterable, Mapping


def is_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value)


def is_string_list(value: Any) -> bool:
    return isinstance(value, (list, tuple)) and all(isinstance(item, str) for item in value)


def require_types(
    data: Mapping[str, Any],
    numbers: Iterable[str] = (),
    optional_numbers: Iterable[str] = (),
    strings: Iterable[str] = (),
) -> None:
    """Raises ValueError naming the first field with the wrong type."""
    if not isinstance(data, Mapping):
        raise ValueError(f"expected a JSON object, got {type(data).__name__}")
    for name in numbers:
        if not is_number(data.get(name)):
            raise ValueError(f"field '{name}' must be a finite number")
    for name in optional_numbers:
        if data.get(name) is not None and not is_number(data[name]):
            raise ValueError(f"field '{name}' must be a finite number or null")
    for name in strings:
        if not isinstance(data.get(name), str):
            raise ValueError(f"field '{name}' must be a string")
