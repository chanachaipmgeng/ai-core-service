"""Read text, a PDF, and PNG/JPEG pixels.

PNG and JPEG are read with RapidOCR (ONNX, CPU). The recognized text is the
model output. Undecodable images and other formats return empty pages.
``live_model`` stays false: this is in-process, not Triton or a remote server.
A PDF text layer is read with ``pypdf``. When that layer is empty, pages are
rasterized with ``pypdfium2`` (CPU) and read with RapidOCR. No text is invented.
"""

from __future__ import annotations

import io
import threading
from typing import Any

from app.core.settings import Settings
from app.jobs.models import Execution, Job
from app.services.documents import DocumentError, has_document_source, load_document

_IMAGE_PREFIX = "image/"
_IMAGE_MAGIC = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a", b"BM")
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"
_RASTER_TYPES = {"image/png", "image/jpeg", "image/jpg"}
_RASTER_SUFFIXES = {".png", ".jpg", ".jpeg"}
_TEXT_SUFFIXES = {".txt", ".md", ".csv", ".json", ".html", ".log", ".text"}
_PAGE_CHAR_CAP = 100_000
_PDF_RASTER_PAGE_CAP = 8
_PDF_RASTER_SCALE = 2
_engine: Any = None
_engine_lock = threading.Lock()


class OcrEngineUnavailable(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def require_image_ocr() -> None:
    """Fail closed when the CPU OCR packages are missing. Do not invent text."""
    try:
        import PIL  # noqa: F401
        import pypdfium2  # noqa: F401
        import rapidocr_onnxruntime  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "Image OCR requires pillow, pypdfium2, and rapidocr-onnxruntime. "
            "Install the mgmt requirements. Refusing to start rather than invent text."
        ) from exc


def extract_bytes(data: bytes, media_type: str | None, filename: str | None) -> dict[str, Any]:
    if data.startswith(b"%PDF"):
        return _extract_pdf(data)
    if _is_png_or_jpeg(data, media_type, filename):
        return _extract_raster(data)
    if _is_image(data, media_type, filename):
        return _none("This image is not PNG or JPEG, so pixels were not read. No text was invented.")
    if _is_pdf(data, media_type, filename):
        return _extract_pdf(data)
    if _is_text(data, media_type, filename):
        return _extract_text(data)
    return _none("Unrecognized bytes. No text was invented.")


def document_specs(payload: dict[str, Any] | None) -> list[dict[str, Any]] | None:
    """Return specs, or None when the payload has no document (status-only job)."""
    body = payload or {}
    documents = body.get("documents")
    if documents is not None:
        if not isinstance(documents, list) or not documents:
            raise DocumentError("documents must be a non-empty list")
        specs: list[dict[str, Any]] = []
        for item in documents:
            if not isinstance(item, dict) or not has_document_source(item):
                raise DocumentError("Each document needs text, base64, or an http(s) url")
            specs.append(item)
        return specs
    if has_document_source(body):
        return [body]
    return None


async def execute_ocr_job(job: Job, settings: Settings) -> Execution:
    try:
        specs = document_specs(job.payload)
    except DocumentError as exc:
        return _failed(job, exc.message)
    if not specs:
        return Execution(
            status="succeeded",
            result={
                "executor": "stub",
                "engine": None,
                "live_model": False,
                "pixel_ocr": False,
                "type": "ocr",
                "project_id": job.project_id,
                "message": "Tracked only. No document was attached, so no OCR engine ran.",
            },
        )
    documents: list[dict[str, Any]] = []
    engines: set[str] = set()
    for index, spec in enumerate(specs):
        try:
            loaded = await load_document(spec, max_bytes=settings.job_max_body_bytes)
            extracted = extract_bytes(loaded.data, loaded.media_type, loaded.filename)
        except DocumentError as exc:
            return _failed(job, exc.message)
        except OcrEngineUnavailable as exc:
            return _failed(job, exc.message)
        engines.add(str(extracted["engine"]))
        documents.append(
            {
                "index": index,
                "source": loaded.source,
                "filename": loaded.filename,
                **extracted,
            }
        )
    engine: str | None = next(iter(engines)) if len(engines) == 1 else "mixed"
    return Execution(
        status="succeeded",
        result={
            "executor": "ocr",
            "engine": engine,
            "live_model": False,
            "pixel_ocr": any(bool(item.get("pixel_ocr")) for item in documents),
            "project_id": job.project_id,
            "documents": documents,
            "message": documents[0]["message"] if len(documents) == 1 else "Batch extraction finished.",
        },
    )


def _failed(job: Job, message: str) -> Execution:
    return Execution(
        status="failed",
        result={
            "executor": "ocr",
            "engine": None,
            "live_model": False,
            "pixel_ocr": False,
            "project_id": job.project_id,
        },
        error=message,
    )


def _is_png_or_jpeg(data: bytes, media_type: str | None, filename: str | None) -> bool:
    if data.startswith(_PNG_MAGIC) or data.startswith(_JPEG_MAGIC):
        return True
    if _is_other_image_magic(data):
        return False
    if _media(media_type) in _RASTER_TYPES:
        return True
    return _suffix(filename) in _RASTER_SUFFIXES


def _is_other_image_magic(data: bytes) -> bool:
    if data.startswith((b"GIF87a", b"GIF89a", b"BM")):
        return True
    return len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP"


def _is_image(data: bytes, media_type: str | None, filename: str | None) -> bool:
    if data.startswith(_IMAGE_MAGIC):
        return True
    if len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return True
    if (media_type or "").startswith(_IMAGE_PREFIX):
        return True
    suffix = _suffix(filename)
    return suffix in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff"}


def _is_pdf(data: bytes, media_type: str | None, filename: str | None) -> bool:
    if data.startswith(b"%PDF"):
        return True
    if (media_type or "") == "application/pdf":
        return True
    return _suffix(filename) == ".pdf"


def _is_text(data: bytes, media_type: str | None, filename: str | None) -> bool:
    if (media_type or "").startswith("text/") or (media_type or "") in {"application/json", "application/csv"}:
        return True
    if _suffix(filename) in _TEXT_SUFFIXES:
        return True
    if not data or b"\x00" in data[:1024]:
        return False
    sample = data[:4096]
    try:
        text = sample.decode("utf-8")
    except UnicodeDecodeError:
        return False
    printable = sum(1 for char in text if char.isprintable() or char in "\n\r\t")
    return printable / max(1, len(text)) > 0.9


def _extract_text(data: bytes) -> dict[str, Any]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return _none("Bytes are not UTF-8 text. No text was invented.")
    clipped, truncated = _clip(text)
    message = "Decoded UTF-8 text."
    if truncated:
        message = "Decoded UTF-8 text (truncated)."
    return _result("text", [{"page": 1, "text": clipped}], message)


def _extract_pdf(data: bytes) -> dict[str, Any]:
    try:
        from pypdf import PdfReader
    except ImportError:
        return _none("pypdf is not installed. The PDF text layer was not read.")
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = []
        truncated = False
        for index, page in enumerate(reader.pages, start=1):
            raw = page.extract_text() or ""
            clipped, cut = _clip(raw)
            truncated = truncated or cut
            pages.append({"page": index, "text": clipped})
    except Exception as exc:
        return _none(f"PDF could not be read ({exc.__class__.__name__}). No text was invented.")
    if not any(page["text"].strip() for page in pages):
        return _extract_scanned_pdf(data, page_count=len(pages))
    message = "Extracted the PDF text layer with pypdf."
    if truncated:
        message = "Extracted the PDF text layer with pypdf (truncated)."
    return _result("pypdf", pages, message)


def _extract_scanned_pdf(data: bytes, page_count: int) -> dict[str, Any]:
    rendered, error = _render_pdf_pages(data)
    if error:
        return _none(error)
    if not rendered:
        return _none("No text layer in this PDF, and no pages were rendered. No text was invented.")
    ocr_pages: list[dict[str, Any]] = []
    truncated = False
    try:
        for index, png in enumerate(rendered, start=1):
            clipped, cut = _clip("\n".join(_recognize(png)))
            truncated = truncated or cut
            ocr_pages.append({"page": index, "text": clipped})
    except OcrEngineUnavailable:
        raise
    except Exception as exc:
        raise OcrEngineUnavailable(
            f"Scanned PDF OCR failed ({exc.__class__.__name__}). No text was invented."
        ) from exc
    extra = ""
    if page_count > len(rendered):
        extra = f" {page_count - len(rendered)} page(s) were not rendered."
    if not any(page["text"].strip() for page in ocr_pages):
        message = (
            "No text layer. Rasterized pages with pypdfium2 and read them with RapidOCR. "
            "No text was recognized." + extra
        )
    elif truncated:
        message = (
            "No text layer. Rasterized pages with pypdfium2 and read them with RapidOCR (truncated)."
            + extra
        )
    else:
        message = "No text layer. Rasterized pages with pypdfium2 and read them with RapidOCR." + extra
    return _result("rapidocr", ocr_pages, message, pixel_ocr=True)


def _render_pdf_pages(data: bytes) -> tuple[list[bytes] | None, str | None]:
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return None, (
            "No text layer in this PDF. pypdfium2 is not installed, so pages were not "
            "rasterized. No text was invented."
        )
    pdf = None
    try:
        pdf = pdfium.PdfDocument(data)
        total = len(pdf)
        if total <= 0:
            return [], None
        limit = min(total, _PDF_RASTER_PAGE_CAP)
        pages: list[bytes] = []
        for index in range(limit):
            page = pdf[index]
            bitmap = page.render(scale=_PDF_RASTER_SCALE)
            try:
                image = bitmap.to_pil()
                buffer = io.BytesIO()
                image.save(buffer, format="PNG")
                pages.append(buffer.getvalue())
            finally:
                _close(bitmap)
                _close(page)
        return pages, None
    except Exception as exc:
        return None, (
            f"No text layer in this PDF. Pages could not be rasterized ({exc.__class__.__name__}). "
            "No text was invented."
        )
    finally:
        _close(pdf)


def _close(resource: Any) -> None:
    close = getattr(resource, "close", None)
    if callable(close):
        close()


def _extract_raster(data: bytes) -> dict[str, Any]:
    if not _decodes(data):
        return _none("PNG or JPEG bytes could not be decoded. No text was invented.")
    try:
        lines = _recognize(data)
    except OcrEngineUnavailable:
        raise
    except Exception as exc:
        raise OcrEngineUnavailable(
            f"Image OCR failed ({exc.__class__.__name__}). No text was invented."
        ) from exc
    text = "\n".join(lines)
    clipped, truncated = _clip(text)
    if not clipped.strip():
        message = "Read PNG/JPEG pixels with RapidOCR. The image had no recognized text."
    elif truncated:
        message = "Read PNG/JPEG pixels with RapidOCR (truncated)."
    else:
        message = "Read PNG/JPEG pixels with RapidOCR."
    return _result("rapidocr", [{"page": 1, "text": clipped}], message, pixel_ocr=True)


def _decodes(data: bytes) -> bool:
    try:
        from PIL import Image
    except ImportError as exc:
        raise OcrEngineUnavailable(
            "pillow is not installed, so image pixels were not read. No text was invented."
        ) from exc
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
    except Exception:
        return False
    return True


def _recognize(data: bytes) -> list[str]:
    global _engine
    with _engine_lock:
        if _engine is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
            except ImportError as exc:
                raise OcrEngineUnavailable(
                    "rapidocr-onnxruntime is not installed, so image pixels were not read. "
                    "No text was invented."
                ) from exc
            _engine = RapidOCR()
        result, _elapsed = _engine(data)
    if not result:
        return []
    lines: list[str] = []
    for item in result:
        if not item or len(item) < 2:
            continue
        text = str(item[1]).strip()
        if text:
            lines.append(text)
    return lines


def _clip(text: str) -> tuple[str, bool]:
    if len(text) <= _PAGE_CHAR_CAP:
        return text, False
    return text[:_PAGE_CHAR_CAP], True


def _media(media_type: str | None) -> str:
    return (media_type or "").split(";", 1)[0].strip().lower()


def _suffix(filename: str | None) -> str:
    if not filename or "." not in filename:
        return ""
    return "." + filename.rsplit(".", 1)[-1].lower()


def _result(engine: str, pages: list[dict[str, Any]], message: str, *, pixel_ocr: bool = False) -> dict[str, Any]:
    return {
        "engine": engine,
        "live_model": False,
        "pixel_ocr": pixel_ocr,
        "pages": pages,
        "message": message,
    }


def _none(message: str) -> dict[str, Any]:
    return _result("none", [], message)
