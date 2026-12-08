import io
import re
import zipfile
from dataclasses import dataclass, field


@dataclass
class ValidationResult:
    valid: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def validate_html_content(html_content: str) -> ValidationResult:
    errors: list[str] = []
    warnings: list[str] = []

    stripped = html_content.strip()
    if not stripped:
        errors.append("HTML content is empty.")
        return ValidationResult(valid=False, errors=errors, warnings=warnings)

    lowered = stripped.lower()
    if "<html" not in lowered and "<body" not in lowered and "<div" not in lowered:
        errors.append("Content does not appear to contain valid HTML markup.")

    if "viewport" not in lowered:
        warnings.append("Missing responsive <meta name='viewport'> tag.")

    if re.search(r"<script[^>]*>\s*console\.error\(", lowered):
        warnings.append("Detected console.error call inside inline script.")

    return ValidationResult(valid=len(errors) == 0, errors=errors, warnings=warnings)


def validate_zip_archive(zip_bytes: bytes) -> ValidationResult:
    errors: list[str] = []
    warnings: list[str] = []

    if not zip_bytes:
        return ValidationResult(valid=False, errors=["Uploaded ZIP file is empty."])

    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            names = [n for n in zf.namelist() if not n.endswith("/")]
            if not names:
                return ValidationResult(valid=False, errors=["ZIP archive contains no files."])

            has_index = any(n.endswith("index.html") for n in names)
            if not has_index:
                errors.append("ZIP archive must contain an index.html file.")
                return ValidationResult(valid=False, errors=errors, warnings=warnings)

            index_name = next(n for n in names if n.endswith("index.html"))
            html_data = zf.read(index_name).decode("utf-8", errors="ignore")
            html_res = validate_html_content(html_data)
            errors.extend(html_res.errors)
            warnings.extend(html_res.warnings)
    except zipfile.BadZipFile:
        errors.append("Invalid or corrupted ZIP archive.")

    return ValidationResult(valid=len(errors) == 0, errors=errors, warnings=warnings)


def wrap_html_in_zip(html_content: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("index.html", html_content)
    return buf.getvalue()
