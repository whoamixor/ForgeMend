import re

JAVA_KEYWORDS = {
    "abstract", "assert", "boolean", "break", "byte", "case", "catch", "char", "class", "const",
    "continue", "default", "do", "double", "else", "enum", "extends", "final", "finally", "float",
    "for", "goto", "if", "implements", "import", "instanceof", "int", "interface", "long", "native",
    "new", "package", "private", "protected", "public", "return", "short", "static", "strictfp",
    "super", "switch", "synchronized", "this", "throw", "throws", "transient", "try", "void",
    "volatile", "while", "true", "false", "null",
}
PACKAGE_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
VERSION_RE = re.compile(r"^\d{1,4}(\.\d{1,4}){0,3}$")
COLOR_RE = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")

ORIENTATIONS = ("auto", "portrait", "landscape")
PERMISSIONS = ("camera", "microphone", "location", "vibration", "notification")


def clean_app_name(raw: str) -> str | None:
    name = re.sub(r"[^\w .\-]", "", raw or "", flags=re.UNICODE)
    name = re.sub(r"\s+", " ", name).strip()[:30]
    return name or None


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]", "", (name or "").lower().encode("ascii", "ignore").decode())
    if not slug or not slug[0].isalpha():
        slug = "app" + slug
    return slug[:30]


def default_package(app_name: str) -> str:
    return f"com.forgemend.{slugify(app_name)}"


def validate_package(pkg: str) -> str | None:
    """Return an error message, or None when valid."""
    if len(pkg) > 100:
        return "Package name is too long (max 100 characters)."
    if not PACKAGE_RE.match(pkg):
        return ("Invalid package name. Use lowercase letters, digits and underscores, at least two "
                "dot-separated parts, each starting with a letter (e.g. com.example.myapp).")
    bad = [p for p in pkg.split(".") if p in JAVA_KEYWORDS]
    if bad:
        return f"'{bad[0]}' is a reserved Java keyword and cannot be used in a package name."
    return None


def validate_version_name(v: str) -> str | None:
    return None if VERSION_RE.match(v) else "Version must look like 1.0 or 1.2.3 (digits and dots)."


def validate_version_code(v: int) -> str | None:
    return None if 1 <= v <= 2_100_000_000 else "Version code must be between 1 and 2100000000."


def normalize_color(v: str) -> str | None:
    v = (v or "").strip()
    if not v.startswith("#"):
        v = "#" + v
    if not COLOR_RE.match(v):
        return None
    if len(v) == 4:
        v = "#" + "".join(c * 2 for c in v[1:])
    return v.upper()
