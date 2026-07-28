from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

from myloop.errors import ValidationError


def _validate(value: Any, path: str = "$") -> None:
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        raise ValidationError(
            f"floating-point values are not allowed in canonical data at {path}"
        )
    if isinstance(value, list):
        for index, item in enumerate(value):
            _validate(item, f"{path}[{index}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValidationError(f"object key at {path} must be a string")
            _validate(item, f"{path}.{key}")
        return
    raise ValidationError(
        f"unsupported canonical value {type(value).__name__} at {path}"
    )


def canonical_json_bytes(value: Any) -> bytes:
    """Return deterministic UTF-8 JSON for the documented JSON subset."""

    _validate(value)
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def content_digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def file_digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return "sha256:" + hasher.hexdigest()


def bundle_digest(base: Path, paths: Iterable[Path]) -> str:
    manifest: list[dict[str, str]] = []
    for path in sorted(paths, key=lambda candidate: candidate.as_posix()):
        resolved = path.resolve()
        try:
            relative = resolved.relative_to(base.resolve())
        except ValueError as exc:
            raise ValidationError(f"bundle path escapes base: {path}") from exc
        if resolved.is_symlink() or not resolved.is_file():
            raise ValidationError(f"bundle member must be a regular file: {path}")
        manifest.append(
            {"path": relative.as_posix(), "content_digest": file_digest(resolved)}
        )
    return content_digest(manifest)
