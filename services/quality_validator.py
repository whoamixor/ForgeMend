import io
import re
import zipfile
from dataclasses import dataclass, field

from ci.safe_extract import UnsafeZip, resolve_entry, safe_members

MAX_UPLOAD = 20 * 1024 * 1024  # Telegram bot download limit


@dataclass
class ValidationResult:
    valid: bool
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def validate_html_content(html_content: str) -> ValidationResult:
    errors: list[str] = []
    warnings: list[str] = []
    stripped = (html_content or "").strip()
    if not stripped:
        return ValidationResult(False, ["HTML content is empty."], warnings)
    lowered = stripped.lower()
    if not re.search(r"<(html|body|div|main|section|canvas)\b", lowered):
        errors.append("Content does not appear to contain valid HTML markup.")
    if "viewport" not in lowered:
        warnings.append("Missing responsive <meta name='viewport'> tag.")
    if len(stripped) > 5 * 1024 * 1024:
        errors.append("HTML is larger than 5 MB.")
    return ValidationResult(not errors, errors, warnings)


def validate_zip_archive(zip_bytes: bytes) -> ValidationResult:
    if not zip_bytes:
        return ValidationResult(False, ["Uploaded ZIP file is empty."])
    if len(zip_bytes) > MAX_UPLOAD:
        return ValidationResult(False, ["ZIP is larger than 20 MB (Telegram's bot download limit)."])
    errors: list[str] = []
    warnings: list[str] = []
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            members = safe_members(zf)
            names = [m.filename.replace("\\", "/") for m in members]
            root, entry = resolve_entry(names)
            by_name = {m.filename.replace("\\", "/"): m for m in members}
            html = zf.read(by_name[root + entry]).decode("utf-8", errors="ignore")
            res = validate_html_content(html)
            errors += res.errors
            warnings += res.warnings
            if root:
                warnings.append(f"Using the app inside folder '{root.rstrip('/')}' as the project root.")
            if entry != "index.html":
                warnings.append(f"Using {entry} as the entry page (renamed to index.html).")
            for opt in ("icon.png", "splash.png"):
                if root + opt in names:
                    warnings.append(f"Custom {opt} found and will be used.")
    except zipfile.BadZipFile:
        errors.append("Invalid or corrupted ZIP archive.")
    except UnsafeZip as exc:
        errors.append(str(exc))
    return ValidationResult(not errors, errors, warnings)


def wrap_html_in_zip(html_content: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("index.html", html_content)
    return buf.getvalue()
