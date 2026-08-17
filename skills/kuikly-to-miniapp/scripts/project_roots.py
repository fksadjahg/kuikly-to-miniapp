"""Portable project-root discovery for Kuikly and Taro conversion inputs."""

from __future__ import annotations

from pathlib import Path


def absolute_path(value: str | Path, label: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ValueError(f"{label} must be an absolute path: {value}")
    return path.resolve()


def ancestors_for(path: Path, *, path_is_file: bool) -> tuple[Path, ...]:
    start = path.parent if path_is_file else path
    return (start, *start.parents)


def infer_kuikly_root(source: Path) -> Path:
    """Find the nearest Gradle/KMP repository root, then fall back to Git."""
    ancestors = ancestors_for(source, path_is_file=True)
    for candidate in ancestors:
        has_settings = any(
            (candidate / name).is_file()
            for name in ("settings.gradle.kts", "settings.gradle")
        )
        if has_settings and (candidate / "gradlew").exists():
            return candidate
    for candidate in ancestors:
        if (candidate / ".git").exists():
            return candidate
    raise ValueError(
        "cannot infer Kuikly root from the source path; expected an ancestor with "
        "settings.gradle(.kts) + gradlew or .git, so pass --kuikly-root explicitly"
    )


def infer_miniapp_root(target: Path) -> Path:
    """Find the nearest Taro 2 project root from an existing or planned target."""
    for candidate in ancestors_for(target, path_is_file=False):
        if (
            (candidate / "package.json").is_file()
            and (candidate / "src" / "app.jsx").is_file()
        ):
            return candidate
    raise ValueError(
        "cannot infer Taro root from the target path; expected an ancestor containing "
        "package.json and src/app.jsx, so pass --miniapp-root explicitly"
    )


def resolve_kuikly_root(source: Path, override: str | Path | None = None) -> Path:
    root = absolute_path(override, "Kuikly root") if override else infer_kuikly_root(source)
    try:
        source.relative_to(root)
    except ValueError as error:
        raise ValueError(f"Kuikly source must be under the resolved root {root}: {source}") from error
    return root


def resolve_miniapp_root(target: Path, override: str | Path | None = None) -> Path:
    root = absolute_path(override, "Taro root") if override else infer_miniapp_root(target)
    if not (root / "package.json").is_file() or not (root / "src" / "app.jsx").is_file():
        raise ValueError(
            f"not a supported Taro project root (requires package.json and src/app.jsx): {root}"
        )
    try:
        target.relative_to(root / "src")
    except ValueError as error:
        raise ValueError(f"Taro target must be under {root / 'src'}: {target}") from error
    return root


def package_root_from_target(target: Path, miniapp_root: Path) -> str:
    try:
        relative = target.relative_to(miniapp_root / "src")
    except ValueError as error:
        raise ValueError(f"Taro target must be under {miniapp_root / 'src'}: {target}") from error
    if len(relative.parts) < 2:
        raise ValueError(
            "Taro target must include a package and page/component path after src: "
            f"{target}"
        )
    return relative.parts[0]
