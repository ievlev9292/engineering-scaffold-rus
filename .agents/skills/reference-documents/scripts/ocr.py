"""Offline PDF text and OCR routes. Run this file directly for an isolated self-test."""
import argparse
import hashlib
import json
import os
import sys
from functools import lru_cache
from pathlib import Path

SAMPLE = Path(__file__).resolve().parents[1] / "references" / "ocr-test.pdf"
EXPECTED = ("Проверка защиты", "Circuit breaker QF12", "Ток 12,5 А", "1000/5", "TA5")
MODELS = {
    "Det": ("ch_PP-OCRv5_det_mobile.onnx", "4d97c44a20d30a81aad087d6a396b08f786c4635742afc391f6621f5c6ae78ae"),
    "Rec": ("cyrillic_PP-OCRv5_rec_mobile.onnx", "90f761b4bfcce0c8c561c0cb5c887b0971d3ec01c32164bdf7374a35b0982711"),
    "Cls": ("ch_ppocr_mobile_v2.0_cls_mobile.onnx", "e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c"),
}


def offline(event, args):
    if event in {"socket.connect", "socket.getaddrinfo"}:
        raise RuntimeError("Работа без сети. Проверьте локальные модели OCR")


def languages(args):
    import pymupdf
    supplied = getattr(args, "tessdata", None)
    if supplied:
        roots = [supplied]
    else:
        prefix = Path(sys.prefix)
        roots = [os.getenv("TESSDATA_PREFIX"), prefix / "share/tessdata",
                 prefix / "Library/share/tessdata", prefix / "tessdata"]
        try:
            roots.append(pymupdf.get_tessdata())
        except (RuntimeError, OSError, AttributeError):
            pass
    codes = args.lang.split("+")
    for root in filter(None, roots):
        folder = Path(root)
        if folder.is_absolute() and all((folder / (code + ".traineddata")).is_file() for code in codes):
            return str(folder)
    raise RuntimeError("Не найдены данные Tesseract для " + args.lang)


@lru_cache(maxsize=4)
def rapid_engine(upright, directory, prepare=False):
    import rapidocr
    from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
    folder = Path(directory) if directory else Path(rapidocr.__file__).parent / "models"
    params = {
        "Det.ocr_version": OCRVersion.PPOCRV5, "Det.model_type": ModelType.MOBILE,
        "Rec.ocr_version": OCRVersion.PPOCRV5, "Rec.model_type": ModelType.MOBILE,
        "Rec.lang_type": LangRec.CYRILLIC, "Global.use_cls": not upright,
        "Global.model_root_dir": str(folder),
        "EngineConfig.onnxruntime.intra_op_num_threads": min(4, os.cpu_count() or 1),
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
    }
    if not prepare:
        for stage, (name, sha) in MODELS.items():
            f = folder / name
            if not f.is_file() or hashlib.sha256(f.read_bytes()).hexdigest() != sha:
                raise RuntimeError("Отсутствует или изменена модель " + name)
            params[stage + ".model_path"] = str(f)
    return RapidOCR(params=params)


class PdfiumPage:
    """Local fallback if PyMuPDF cannot load."""
    def __init__(self, page, number):
        self.page, self.number = page, number
        self.width, self.height = page.get_size()

    def get_label(self):
        return self.page.get_label() if hasattr(self.page, "get_label") else ""

    def text(self):
        textpage = self.page.get_textpage()
        try:
            return textpage.get_text_bounded()
        finally:
            textpage.close()

    def has_images(self):
        import pypdfium2.raw as raw
        return any(True for _ in self.page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE]))

    def image(self, dpi):
        bmp = self.page.render(scale=dpi / 72)
        try:
            return bmp.to_pil().convert("RGB")
        finally:
            bmp.close()


def open_pdf(path):
    try:
        import pymupdf
    except (ImportError, OSError):
        import pypdfium2
        return pypdfium2.PdfDocument(path), True
    doc = pymupdf.open(path)
    if doc.needs_pass:
        doc.close()
        raise ValueError("Защищённый PDF")
    return doc, False


def native(page):
    return (page.text() if isinstance(page, PdfiumPage) else page.get_text(sort=True)).strip()


def dimensions(page):
    if isinstance(page, PdfiumPage):
        return page.width, page.height
    return page.rect.width, page.rect.height


def resolution(page, requested):
    if requested:
        return requested
    # Adapt to the page dimensions. Avoid allocating a full-size image for oversized sheets.
    return round(72 * max(2, min(4, 1600 / max(1, min(dimensions(page))))))


def recognize(page, args, dpi, mode):
    if mode == "tesseract":
        if isinstance(page, PdfiumPage):
            raise RuntimeError("PyMuPDF недоступен")
        tp = page.get_textpage_ocr(language=args.lang, full=True, dpi=dpi, tessdata=languages(args))
        return page.get_text(textpage=tp, sort=True).strip()
    engine = rapid_engine(args.upright, args.models, getattr(args, "prepare_rapid", False))
    image = (page.image(dpi) if isinstance(page, PdfiumPage)
             else page.get_pixmap(dpi=dpi).tobytes("png"))
    result = engine(image, use_cls=not args.upright)
    return "\n".join(result.txts or ()).strip()


def extract(page, args, dpi):
    text = native(page)
    is_pdfium = isinstance(page, PdfiumPage)
    method = "PDFium" if is_pdfium else "PDF"
    problems = []
    needs = (getattr(args, "redo_page", None) is not None or not text or "\ufffd" in text
             or (page.has_images() if is_pdfium else bool(page.get_image_info())))
    complete = not needs
    if needs:
        order = ("tesseract", "rapid") if args.ocr == "auto" else (args.ocr,)
        for mode in order:
            try:
                if max(dimensions(page)) * dpi / 72 > 6500:
                    raise ValueError("Крупный лист. Проверьте по областям")
                recognized = recognize(page, args, dpi, mode)
                if not recognized or not any(c.isalnum() for c in recognized):
                    raise ValueError("Пустой результат OCR")
                name = "PyMuPDF OCR" if mode == "tesseract" else "RapidOCR Cyrillic"
                method = method + " + " + name if text else name
                text = text + "\n\n[OCR]\n" + recognized if text else recognized
                complete = True
                break
            except Exception as exc:
                problems.append(f"{mode} {type(exc).__name__}: {str(exc)[:180]}")
    warning = " | ".join(problems)
    if warning:
        print(page.number + 1, warning, file=sys.stderr)
    return dict(label=page.get_label() or "", text=text, note="",
                status="готово" if complete else "неполно"), method, warning


def options(parser):
    parser.add_argument("--lang", default="rus+eng")
    parser.add_argument("--tessdata", help="Абсолютный путь к данным Tesseract")
    parser.add_argument("--models", help="Каталог проверенных моделей RapidOCR")
    parser.add_argument("--upright", action="store_true", help="Все выбранные страницы ориентированы правильно")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ocr", choices=("tesseract", "rapid"))
    options(parser)
    parser.add_argument("--prepare-rapid", action="store_true",
                        help="Только с разрешения на загрузку моделей для пробы RapidOCR")
    args = parser.parse_args()
    if args.prepare_rapid and args.ocr != "rapid":
        parser.error("Укажите rapid")
    if not args.prepare_rapid:
        sys.addaudithook(offline)
    doc, pdfium = open_pdf(SAMPLE)
    try:
        page = PdfiumPage(doc[0], 0) if pdfium else doc[0]
        if native(page).strip():
            raise ValueError("В контрольном PDF есть готовый текст. Для пробы нужна исходная страница без текстового слоя.")
        values, method, issue = extract(page, args, resolution(page, None))
        text = values["text"]
        lines = tuple(s.strip() for s in text.splitlines() if s.strip())
        missing = [line for line in EXPECTED if line not in lines]
        # An identifier mismatch matters, even if the basic language checks pass.
        passed = not issue and all(s in text for s in ("Проверка", "Circuit", "12,5", "1000/5"))
        print(json.dumps(dict(python=sys.executable, method=method, issue=issue, text=text,
                              missing=missing, exact=lines == EXPECTED, functional=passed), ensure_ascii=False))
        return 0 if passed else 2
    finally:
        doc.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(type(exc).__name__, str(exc)[:240], file=sys.stderr)
        sys.exit(1)

