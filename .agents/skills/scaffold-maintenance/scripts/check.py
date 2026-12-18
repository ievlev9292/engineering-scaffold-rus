"""Изолированные пробы пакетов текущего Python. Выводит только наблюдения."""
import importlib
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

PACKAGES = {
    "lxml": "lxml", "openpyxl": "openpyxl", "pdfplumber": "pdfplumber",
    "ReportLab": "reportlab", "NumPy": "numpy", "Matplotlib": "matplotlib",
    "ezdxf": "ezdxf", "Shapely": "shapely", "PyMuPDF": "pymupdf",
    "Pillow": "PIL", "pypdfium2": "pypdfium2", "RapidOCR": "rapidocr",
    "ONNX Runtime": "onnxruntime",
}
SCRIPT = Path(__file__).resolve()
SAMPLE = SCRIPT.parents[2] / "reference-documents" / "references" / "ocr-test.pdf"


def offline(event, args):
    if event in {"socket.connect", "socket.getaddrinfo"}:
        raise PermissionError("Проба пакета выполняется без сети")


def exercise(name, module):
    from io import BytesIO
    if name in ("pdfplumber", "pymupdf", "pypdfium2") and SAMPLE.resolve(strict=True) != SAMPLE:
        raise ValueError("Проверьте перенаправление пути к контрольной странице")
    if name == "lxml":
        from lxml import etree
        return etree.fromstring(b"<p>TA5</p>").text == "TA5"
    if name == "openpyxl":
        book, buf = module.Workbook(), BytesIO()
        book.active["B1"] = "=2+3"
        book.save(buf)
        return module.load_workbook(buf).active["B1"].value == "=2+3"
    if name == "reportlab":
        from reportlab.pdfgen.canvas import Canvas
        buf = BytesIO()
        page = Canvas(buf)
        page.drawString(10, 10, "TA5")
        page.save()
        return buf.getvalue().startswith(b"%PDF")
    if name == "pdfplumber":
        with module.open(SAMPLE) as doc:
            return doc.pages[0].width > 0
    if name == "pymupdf":
        with module.open(str(SAMPLE)) as doc:
            return doc[0].get_pixmap().width > 0
    if name == "pypdfium2":
        doc = module.PdfDocument(str(SAMPLE))
        try:
            return doc[0].render().width > 0
        finally:
            doc.close()
    if name == "PIL":
        from PIL import Image
        return Image.new("L", (1, 1), 17).getpixel((0, 0)) == 17
    if name == "numpy":
        return module.dot([2, 3], [4, 5]) == 23
    if name == "matplotlib":
        from matplotlib.figure import Figure
        fig, buf = Figure(figsize=(1, 1)), BytesIO()
        fig.subplots().plot([1, 2])
        fig.savefig(buf, format="png")
        return buf.getvalue().startswith(b"\x89PNG")
    if name == "ezdxf":
        return module.new().modelspace().add_line((0, 0), (1, 1)).dxftype() == "LINE"
    if name == "shapely":
        from shapely.geometry import Point
        return Point(0, 0).distance(Point(3, 4)) == 5
    return None  # Recognition is exercised separately by ocr.py.


def probe(package):
    name = PACKAGES[package]
    if importlib.util.find_spec(name) is None:
        return {"status": "not_found"}
    module = importlib.import_module(name)
    try:
        version = importlib.metadata.version("onnxruntime" if name == "onnxruntime" else package)
    except importlib.metadata.PackageNotFoundError:
        version = getattr(module, "__version__", None)
    row = {"status": "imported", "version": version, "path": module.__file__}
    try:
        result = exercise(name, module)
        if result is not None:
            row["status"] = "tested" if result else "unexpected_result"
    except Exception as error:
        row.update(status="test_error", error=f"{type(error).__name__}: {error}"[:400])
    return row


def isolated(package, folder):
    env = dict(os.environ, MPLBACKEND="Agg", MPLCONFIGDIR=folder,
               TMPDIR=folder, TEMP=folder, TMP=folder, XDG_CACHE_HOME=folder)
    try:
        proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(SCRIPT), package],
                              cwd=folder, env=env, timeout=25, capture_output=True,
                              encoding="utf-8", errors="replace")
        if proc.returncode:
            return {"status": "process_error", "code": proc.returncode, "error": proc.stderr[-400:]}
        row = json.loads(proc.stdout.splitlines()[-1])
        if not isinstance(row, dict) or not isinstance(row.get("status"), str):
            raise ValueError("Проба пакета не вернула результат")
        return row
    except subprocess.TimeoutExpired:
        return {"status": "timeout"}
    except (OSError, ValueError, IndexError) as error:
        return {"status": "probe_error", "error": str(error)[:400]}



def scan_data():
    """Report files independently of OCR success. Do not fetch missing resources."""
    prefix = Path(sys.prefix)
    roots = [prefix / "share/tessdata", prefix / "Library/share/tessdata", prefix / "tessdata"]
    custom = os.getenv("TESSDATA_PREFIX")
    if custom and Path(custom).is_absolute():
        roots.insert(0, Path(custom))
    data = {lang: [str(d) for d in roots if (d / (lang + ".traineddata")).is_file()]
            for lang in ("rus", "eng")}
    try:
        spec = importlib.util.find_spec("rapidocr")
        if spec and spec.origin:
            folder = Path(spec.origin).parent / "models"
            data["models"] = [p.name for p in folder.glob("*.onnx")][:30]
    except (OSError, ValueError, ImportError):
        pass
    return data


def run_all(session, *, python=sys.executable, records=None):
    """Run the existing probes independently. Each keeps its own output and exit code."""
    if not session.strip() or session == "*" or len(session) > 128 or not session.isprintable() or session.startswith("-"):
        raise SystemExit("Задайте короткий ключ сеанса.")
    here = SCRIPT.parent
    refs = SCRIPT.parents[2] / "reference-documents" / "scripts"
    probes = [
        (here / "audit.py",),
        (refs / "sources.py", "check"),
        (here / "reminders.py",),
        (here / "reminders.py", "cad", "due", "maintenance", session),
        (SCRIPT,),
        (refs / "ocr.py", "tesseract"),
        (refs / "ocr.py", "rapid", "--upright"),
    ]
    outcomes = {}
    for path, *args in probes:
        label = " ".join([path.name, *args[:1]])
        if records is None:
            print("\n---", path.name, *args, flush=True)
        try:
            if path.resolve(strict=True) != path:
                raise ValueError("Перенаправление пути к сценарию")
            if path.name == "ocr.py" and SAMPLE.resolve(strict=True) != SAMPLE:
                raise ValueError("Перенаправление пути к образцу")
            cmd = [python, "-I", "-B", "-X", "utf8", str(path), *args]
            result = subprocess.run(cmd, timeout=360 if path == SCRIPT else 90,
                                    capture_output=records is not None,
                                    encoding="utf-8", errors="replace")
            if records is None:
                print("exit", result.returncode, flush=True)
            else:
                records[label] = dict(code=result.returncode, out=result.stdout, err=result.stderr)
            outcomes[label] = result.returncode
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
            outcomes[label] = type(error).__name__
            if records is None:
                print(type(error).__name__, str(error)[:300], flush=True)
            else:
                records[label] = dict(code=outcomes[label], out="", err=str(error)[:300])
    if records is None:
        print(json.dumps({"probe_exits": outcomes}), flush=True)
    return 2 if any(outcomes.values()) else 0

if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--all":
        raise SystemExit(run_all(sys.argv[2]))
    if len(sys.argv) == 2 and sys.argv[1] in PACKAGES:
        try:
            sys.addaudithook(offline)
            observation = probe(sys.argv[1])
        except Exception as error:
            observation = {"status": "import_error", "error": f"{type(error).__name__}: {error}"[:400]}
        print(json.dumps(observation))
    elif len(sys.argv) == 1:
        print(json.dumps({"python": sys.executable, "version": sys.version.split()[0],
                          "prefix": sys.prefix, "base": sys.base_prefix,
                          "scan_data": scan_data(),
                          "modules": {k: importlib.util.find_spec(k) is not None
                                      for k in ("pip", "venv", "ensurepip")}}, ensure_ascii=False), flush=True)
        with tempfile.TemporaryDirectory(prefix="codex_packages_") as folder:
            for package in PACKAGES:
                print(json.dumps({"package": package, **isolated(package, folder)}, ensure_ascii=False), flush=True)
    else:
        raise SystemExit("Запустите check.py без параметров, с именем пакета или с --all и ключом сеанса.")

