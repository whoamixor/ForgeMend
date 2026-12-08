"""Validated APK build options."""
import re
import uuid
from dataclasses import dataclass, field

ORIENTATIONS = {"auto": "unspecified", "portrait": "portrait", "landscape": "landscape"}
PERMISSIONS = {
    "CAMERA": "android.permission.CAMERA",
    "RECORD_AUDIO": "android.permission.RECORD_AUDIO",
    "ACCESS_FINE_LOCATION": "android.permission.ACCESS_FINE_LOCATION",
    "VIBRATE": "android.permission.VIBRATE",
    "POST_NOTIFICATIONS": "android.permission.POST_NOTIFICATIONS",
}
PERMISSION_LABELS = {
    "CAMERA": "Camera", "RECORD_AUDIO": "Microphone", "ACCESS_FINE_LOCATION": "Location",
    "VIBRATE": "Vibration", "POST_NOTIFICATIONS": "Notifications",
}
_JAVA_KEYWORDS = {
    "abstract", "assert", "boolean", "break", "byte", "case", "catch", "char", "class", "const",
    "continue", "default", "do", "double", "else", "enum", "extends", "final", "finally", "float",
    "for", "goto", "if", "implements", "import", "instanceof", "int", "interface", "long", "native",
    "new", "package", "private", "protected", "public", "return", "short", "static", "strictfp",
    "super", "switch", "synchronized", "this", "throw", "throws", "transient", "try", "void",
    "volatile", "while", "true", "false", "null",
}
PACKAGE_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
VERSION_RE = re.compile(r"^\d{1,4}(\.\d{1,4}){0,3}$")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _\-]{0,29}$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class OptionError(ValueError):
    """Message is safe to show to the user."""


def validate_app_name(name: str) -> str:
    name = re.sub(r"\s+", " ", (name or "").strip())
    if not NAME_RE.fullmatch(name):
        raise OptionError("App name must be 1-30 characters: letters, digits, spaces, '-' or '_'.")
    return name


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]", "", name.lower())
    if not slug or not slug[0].isalpha():
        slug = "app" + slug
    return slug[:30]


def default_package(name: str) -> str:
    slug = slugify(name)
    return f"com.forgemend.{'app' + slug if slug in _JAVA_KEYWORDS else slug}"


def validate_package(pkg: str) -> str:
    pkg = (pkg or "").strip().lower()
    if not PACKAGE_RE.fullmatch(pkg) or len(pkg) > 100:
        raise OptionError("Package name must look like <code>com.example.myapp</code> "
                          "(lowercase letters, digits, underscores; at least two segments; each starting with a letter).")
    bad = [s for s in pkg.split(".") if s in _JAVA_KEYWORDS]
    if bad:
        raise OptionError(f"'{bad[0]}' is a reserved Java word and can't be a package segment.")
    return pkg


def validate_version(name: str, code=None) -> tuple[str, int]:
    name = (name or "").strip()
    if not VERSION_RE.fullmatch(name):
        raise OptionError("Version must look like <code>1.0.0</code>.")
    if code is None:
        parts = [int(p) for p in name.split(".")] + [0, 0, 0]
        code = parts[0] * 10000 + parts[1] * 100 + parts[2]
    try:
        code = int(code)
    except (TypeError, ValueError):
        raise OptionError("Version code must be a whole number.")
    if not 1 <= code <= 2_100_000_000:
        raise OptionError("Version code must be between 1 and 2100000000.")
    return name, code


@dataclass
class BuildOptions:
    app_name: str = "MyApp"
    package_name: str = ""
    version_name: str = "1.0.0"
    version_code: int = 10000
    orientation: str = "auto"
    theme_color: str = "#0f172a"
    permissions: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.app_name = validate_app_name(self.app_name)
        self.package_name = validate_package(self.package_name or default_package(self.app_name))
        self.version_name, self.version_code = validate_version(self.version_name, self.version_code)
        if self.orientation not in ORIENTATIONS:
            raise OptionError("Orientation must be auto, portrait or landscape.")
        if not COLOR_RE.fullmatch(self.theme_color):
            raise OptionError("Theme color must look like #0f172a.")
        self.permissions = [p for p in PERMISSIONS if p in self.permissions]

    def set_name(self, name: str) -> None:
        """Rename and re-derive the package when it was still the auto-generated one."""
        auto = self.package_name == default_package(self.app_name)
        self.app_name = validate_app_name(name)
        if auto:
            self.package_name = default_package(self.app_name)

    def workflow_inputs(self, build_id: str, zip_path: str) -> dict[str, str]:
        return {
            "build_id": build_id, "zip_path": zip_path, "app_name": self.app_name,
            "package_name": self.package_name, "version_name": self.version_name,
            "version_code": str(self.version_code), "orientation": self.orientation,
            "theme_color": self.theme_color, "permissions": ",".join(self.permissions),
        }

    def summary(self) -> str:
        perms = ", ".join(PERMISSION_LABELS[p] for p in self.permissions) or "Internet only"
        return (f"<code>{self.package_name}</code> · v{self.version_name} ({self.version_code}) · "
                f"{self.orientation} · {perms}")


def new_build_id() -> str:
    return uuid.uuid4().hex[:10]
