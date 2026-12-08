from dataclasses import dataclass, field

from utils.validators import (
    ORIENTATIONS,
    PERMISSIONS,
    clean_app_name,
    default_package,
    normalize_color,
    validate_package,
    validate_version_code,
    validate_version_name,
)


@dataclass
class Session:
    mode: str | None = None
    app_name: str = "MyApp"
    package: str = ""  # empty -> derived from app name
    version_name: str = "1.0.0"
    version_code: int = 1
    orientation: str = "auto"
    theme_color: str = "#4F46E5"
    permissions: set = field(default_factory=set)
    last_code: str = ""
    last_prompt: str = ""
    building: bool = False

    @property
    def effective_package(self) -> str:
        return self.package or default_package(self.app_name)

    def set_name(self, raw: str) -> str | None:
        name = clean_app_name(raw)
        if not name:
            return "App name must contain letters or digits (max 30 characters)."
        self.app_name = name
        return None

    def set_package(self, raw: str) -> str | None:
        pkg = (raw or "").strip().lower()
        err = validate_package(pkg)
        if err:
            return err
        self.package = pkg
        return None

    def set_version(self, raw: str) -> str | None:
        parts = (raw or "").split()
        if not parts or len(parts) > 2:
            return "Usage: /version 1.2.3 [code]"
        err = validate_version_name(parts[0])
        if err:
            return err
        code = self.version_code
        if len(parts) == 2:
            if not parts[1].isdigit():
                return "Version code must be a whole number."
            code = int(parts[1])
        else:
            code = self.version_code + 1 if parts[0] != self.version_name else self.version_code
        err = validate_version_code(code)
        if err:
            return err
        self.version_name, self.version_code = parts[0], code
        return None

    def set_theme(self, raw: str) -> str | None:
        color = normalize_color(raw)
        if not color:
            return "Theme must be a hex color like #4F46E5."
        self.theme_color = color
        return None

    def set_orientation(self, raw: str) -> str | None:
        o = (raw or "").strip().lower()
        if o not in ORIENTATIONS:
            return "Orientation must be one of: " + ", ".join(ORIENTATIONS) + "."
        self.orientation = o
        return None

    def set_permissions(self, raw: str) -> str | None:
        items = [p for p in (raw or "").lower().replace(",", " ").split() if p]
        if items == ["none"]:
            items = []
        bad = [p for p in items if p not in PERMISSIONS]
        if bad:
            return f"Unknown permission '{bad[0]}'. Available: " + ", ".join(PERMISSIONS) + " (or 'none')."
        self.permissions = set(items)
        return None


class SessionStore:
    def __init__(self, max_size: int = 2000) -> None:
        self._data: dict[int, Session] = {}
        self._max = max_size

    def get(self, user_id: int) -> Session:
        s = self._data.get(user_id)
        if s is None:
            if len(self._data) >= self._max:
                self._data.pop(next(iter(self._data)))
            s = self._data[user_id] = Session()
        return s

    def reset(self, user_id: int) -> Session:
        old = self._data.get(user_id)
        s = Session()
        if old:  # keep build settings, drop transient state
            for f in ("app_name", "package", "version_name", "version_code", "orientation", "theme_color", "permissions"):
                setattr(s, f, getattr(old, f))
        self._data[user_id] = s
        return s
