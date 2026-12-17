"""Local project register and versioned page cache. Python 3.10+, standard library except PDF."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime
from urllib.parse import quote

HERE = Path(__file__).resolve()
ROOT = HERE.parents[4]
WORK = ROOT / "work"
AUTO = ROOT / "input" / "Основные документы"
CACHE = WORK / "refs"
CAT = CACHE / "catalog.json"
REG = WORK / "SOURCES.md"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def safe(path):
    """Reject traversal, symlinks and junctions even for paths read back from project data."""
    cur = ROOT
    for part in path.relative_to(ROOT).parts:
        require(part != ".." and ":" not in part and not (os.name == "nt" and part.endswith((" ", "."))) and not any(ord(c) < 32 for c in part),
                f"Недопустимый путь {path}")
        cur /= part
        try:
            info = cur.lstat()
        except FileNotFoundError:
            continue
        require(not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 1024,
                f"Перенаправление {cur}")
        require(stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode), f"Особый файл {cur}")
    require(path.resolve().is_relative_to(ROOT), f"Вне проекта {path}")
    return path


def source(s):
    p = safe(ROOT / s)
    require(p.is_relative_to(ROOT) and not any(p.is_relative_to(x) for x in
            (CACHE, REG, ROOT / ".git", ROOT / ".agents")), "Служебный путь")
    return p


def digest(p):
    h = hashlib.sha256()
    before = p.stat()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    after = p.stat()
    require((before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns),
            f"Файл меняется {p}")
    return h.hexdigest()


def read(p):
    return json.loads(safe(p).read_text(encoding="utf-8"))


def write(p, data):
    safe(p)
    if not isinstance(data, str):
        data = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    raw = data.encode()
    if p.exists() and p.read_bytes() == raw:
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=p.parent, delete=False, prefix=".pending-") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, p)


@contextmanager
def writer():
    # OS releases the advisory lock after a crash. Only one registry/cache writer per copy.
    safe(CACHE).mkdir(exist_ok=True)
    lock = safe(CACHE / "write.lock")
    with lock.open("a+b") as f:
        require(os.fstat(f.fileno()).st_nlink == 1, "Проверьте файл блокировки")
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def version(h):
    require(re.fullmatch("[0-9a-f]{64}", h), "Некорректная версия")
    folder = safe(CACHE / h[:20])
    meta = safe(folder / "meta.json")
    if meta.exists():
        require(read(meta)["sha256"] == h, "Конфликт версий")
    return folder


def clean(v):
    return " ".join(v.split()).replace("|", "¦").replace("<", "‹").replace(">", "›").replace("[", "［").replace("]", "］")


def registry(rows):
    lines = ["# Основные документы проекта", "", "Формируется командой scan. Назначение и редакцию меняй через register.",
             "", "| Файл | Назначение | Редакция | Состояние | Кэш |", "|---|---|---|---|---|"]
    for name, r in sorted(rows.items()):
        p = source(name)
        link = quote(Path(os.path.relpath(p, WORK)).as_posix())
        h = r["sha256"]
        idx = version(h) / "INDEX.md"
        short = h[:12]
        index = f"[{short}](refs/{h[:20]}/INDEX.md)" if safe(idx).is_file() else short
        label = clean(name)
        item = f"[{label}]({link})" if r["active"] else label
        state = "в наличии" if r["active"] else "проверить путь"
        role = ("Уточнить прежнее назначение – " if r.get("pending") else "") + r["role"]
        lines.append(f"| {item} | {clean(role)} | {clean(r['edition'])} | {state} | {index} |")
    return "\n".join(lines) + "\n"


def catalog():
    return read(CAT) if safe(CAT).exists() else {"files": {}, "history": [], "views": []}


def viewhash():
    if not safe(REG).exists():
        return None
    return hashlib.sha256(REG.read_text(encoding="utf-8-sig").encode()).hexdigest()


def publish(c):
    # Preserve manual changes. Both old and new views are valid during a crash recovery.
    old = viewhash()
    require(old is None or old in c["views"], "Ручные изменения SOURCES.md. Сохраните и согласуйте их перед обновлением.")
    text = registry(c["files"])
    latest = hashlib.sha256(text.encode()).hexdigest()
    c["views"] = sorted({latest, old or latest})
    write(CAT, c)
    write(REG, text)
    if old != latest:
        c["views"] = [latest]
        write(CAT, c)


def discover(omitted):
    pending = [safe(AUTO)] if safe(AUTO).exists() else []
    while pending:
        base = pending.pop()
        try:
            for p in base.iterdir():
                try:
                    safe(p)
                    if p.is_dir():
                        pending.append(p)
                    elif p.name != ".gitkeep" or p.stat().st_size:
                        yield p
                except (ValueError, OSError):
                    omitted.append(p.relative_to(ROOT).as_posix())
        except OSError:
            omitted.append(base.relative_to(ROOT).as_posix())


def pathkey(p):
    # Ask the filesystem for existing path spelling. Do not fold case on case-sensitive volumes.
    return p.resolve(strict=True).relative_to(ROOT).as_posix()


def reconcile(c, args):
    original = c["files"]
    rows = {}
    manual = args.cmd == "register"
    target = source(args.file) if manual else None
    if manual:
        require(target.is_file() and args.role.strip(), "Укажите существующий файл и его роль")
    # Reconcile older catalogs where chat and directory discovery registered different spellings.
    for key, item in original.items():
        existing = source(key)
        name = pathkey(existing) if existing.is_file() else key
        if name != key or name in rows:
            c["history"].append(dict(item, path=key, time=now()))
        if name in rows:
            previous = rows[name]
            if previous != item:
                c["history"].append(dict(previous, path=name, time=now()))
                roles = list(dict.fromkeys([previous["role"], item["role"]]))
                item = dict(previous, chat=previous["chat"] or item["chat"], pending=True,
                            role=" / ".join(roles), edition="—")
        rows[name] = item
    omitted = []
    found = {pathkey(p): p for p in discover(omitted)}
    if manual:
        found[pathkey(target)] = target
    for name, r in rows.items():
        p = source(name)
        if r["chat"] and p.is_file():
            found[pathkey(p)] = p
    sums = {}
    for name, p in found.items():
        try:
            sums[name] = digest(p)
        except OSError:
            if manual and p == target:
                raise
            omitted.append(name)
    for name in omitted:
        print("Пропущено, неполная сверка", name, file=sys.stderr)
    found = sums
    new = {}
    for name, h in sums.items():
        prev = rows.get(name)
        if prev and prev["sha256"] == h:
            r = dict(prev)
        else:
            moves = [v for k, v in rows.items() if k not in found and v["sha256"] == h]
            if prev:
                r = dict(prev, pending=True, edition="—")
            elif len(moves) == 1 and list(sums.values()).count(h) == 1:
                r = dict(moves[0])
            else:
                r = dict(role="Уточнить назначение", edition="—", chat=bool(prev and prev["chat"]))
            print("Новая версия" if prev else "Добавлен", name, h[:12])
        r.update(sha256=h, active=True)
        if manual and name == pathkey(target):
            r.update(role=args.role.strip(), edition=args.edition or r["edition"], chat=True)
            r.pop("pending", None)
        if r.get("pending"):
            print("Подтвердите назначение и редакцию через register", name, r["role"])
        new[name] = r
    for name, r in rows.items():
        if name not in found:
            h = r["sha256"]
            moved = [k for k, v in sums.items() if v == h and k not in rows]
            absent = [k for k, v in rows.items() if v["sha256"] == h and k not in found]
            if len(moved) != 1 or len(absent) != 1 or list(sums.values()).count(h) != 1:
                new[name] = dict(r, active=False)
                print("Проверьте путь", name)
            else:
                print("Перенос", name, "->", moved[0])
        if new.get(name) != r:
            c["history"].append(dict(r, path=name, time=now()))
    c["files"] = new
    print("В перечне", len(new))
    if args.cmd != "check" and (new or safe(CAT).exists() or safe(REG).exists()):
        publish(c)
    return bool(omitted) or original != new or bool(new and (not safe(REG).is_file() or
           REG.read_text(encoding="utf-8") != registry(new))) or any(not r["active"] for r in new.values())


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def pagefile(folder, n):
    return safe(folder / f"{n:06d}.json")


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def savepage(path, row):
    write(path, dict(row, checksum=fingerprint(row)))


def loadpage(folder, meta, n):
    require(1 <= n <= meta["count"], "Номер за пределами документа")
    p = pagefile(folder, n)
    if p.exists():
        row = read(p)
        check = row.pop("checksum")
        require(check == fingerprint(row), f"Повреждена запись страницы {n}")
        require(row["sha256"] == meta["sha256"] and row["page"] == n, "Неверная привязка страницы")
        return row


def page_revision(row):
    """Each replacement archives one attempt. Pages with edits cannot be reindexed."""
    return len(row["attempts"]) + len(row["edits"])


def effective(row):
    values = dict(row["raw"])
    for e in row["edits"]:
        require(values[e["field"]] == e["before"], "Конфликт исправлений")
        values[e["field"]] = e["after"]
    # Also handle old records that were marked ready before all contents were cleared.
    if not (values["text"].strip() or values["note"].strip()):
        values["status"] = "неполно"
    return values


def render(folder, meta):
    lines = ["# Указатель", "", "SHA-256 " + meta["sha256"], "",
             "| Страница / позиция | Метка | Охват | Начало текста | Содержание и ориентиры |",
             "|---|---|---|---|---|"]
    done = 0
    for n in range(1, meta["count"] + 1):
        row = loadpage(folder, meta, n)
        if not row:
            lines.append(f"| {n} | | ожидает | | |")
            continue
        v = effective(row)
        done += v["status"] == "готово"
        lines.append(f"| [{n}]({n:06d}.json) | {clean(v['label'])} | {clean(v['status'])} | "
                     f"{clean(v['text'][:100])} | {clean(v['note'])} |")
    lines.insert(3, f"\nОбработано {done} из {meta['count']}. Значимые данные сверяй с оригиналом.")
    return "\n".join(lines) + "\n", done


def pdf_tools():
    import runpy
    return runpy.run_path(str(safe(HERE.with_name("ocr.py"))))


def index(p, h, folder, args):
    meta_path = folder / "meta.json"
    if args.manual is not None:
        require(args.manual > 0, "Укажите число позиций")
        count, mode, doc = args.manual, "manual", None
    else:
        require(p.suffix.lower() == ".pdf", "Для других форматов задайте --manual ЧИСЛО")
        tools = pdf_tools()
        sys.addaudithook(tools["offline"])
        doc, pdfium = tools["open_pdf"](p)
        require(len(doc) > 0, "Проверьте доступ к PDF")
        count, mode = len(doc), "pdf"
    meta = dict(sha256=h, count=count, mode=mode)
    if safe(meta_path).exists():
        require(read(meta_path) == meta, "Проверьте режим и количество страниц")
    require(1 <= args.start <= count and 1 <= args.limit <= 100 and (args.dpi is None or 72 <= args.dpi <= 400), "Проверьте диапазон")
    if args.redo_page is not None:
        require(doc is not None and 1 <= args.redo_page <= count, "Нужна страница PDF")
        previous = loadpage(folder, meta, args.redo_page)
        require(previous and not previous["edits"], "Нужна обработанная страница без ручных исправлений")
        args.start = args.redo_page
        args.limit = 1
    write(meta_path, meta)
    processed = 0
    staged = []
    for n in range(args.start, count + 1):
        if processed >= args.limit:
            break
        path = pagefile(folder, n)
        row = loadpage(folder, meta, n)
        if row and args.redo_page is None and (row["edits"] or effective(row)["status"] == "готово" or not args.retry):
            continue
        dpi = None
        if doc is None:
            raw, method, problem = dict(label="", text="", note="", status="неполно"), "manual", ""
        else:
            page = tools["PdfiumPage"](doc[n-1], n-1) if pdfium else doc[n-1]
            dpi = tools["resolution"](page, args.dpi)
            raw, method, problem = tools["extract"](page, args, dpi)
            if pdfium:
                page.page.close()
            if row and row["raw"]["status"] == "готово" and raw["status"] != "готово":
                raise ValueError("Повтор не удался. Предыдущий результат сохранён")
        prior = [] if not row else row["attempts"] + [{k:v for k,v in row.items() if k != "attempts"}]
        staged.append((path, dict(sha256=h, page=n, raw=raw, method=method, issue=problem,
                         lang="cyrillic" if "RapidOCR" in method else args.lang,
                         upright=args.upright, dpi=dpi, time=now(), edits=[], attempts=prior)))
        processed += 1
    if doc is not None:
        doc.close()
    require(digest(p) == h, "Файл изменён при обработке. Повторите scan")
    for path, data in staged:
        savepage(path, data)
    print("Обработано за запуск", processed)
    return meta


def correct(folder, meta, args):
    row = loadpage(folder, meta, args.number)
    require(row and args.where.strip() and args.reason.strip(), "Нужны страница, место и основание")
    v = effective(row)
    old = v[args.field]
    require(page_revision(row) == args.rev, "Конфликт версий. Перечитайте страницу")
    if args.old is not None:
        require(args.old and old.count(args.old) == 1, "Нужен один точный фрагмент")
        new = old.replace(args.old, args.value)
    else:
        new = args.value
    require(new != old, "Нет изменений")
    if args.field == "status":
        require(new in ("готово", "неполно"), "Проверьте состояние")
        require(new != "готово" or v["text"].strip() or v["note"].strip(), "Сначала добавьте текст или описание")
    # Legacy empty rows can carry a stored "ready" even when effective() reports incomplete.
    saved = next((e["after"] for e in reversed(row["edits"]) if e["field"] == "status"),
                 row["raw"]["status"])
    if saved != v["status"]:
        row["edits"].append(dict(field="status", before=saved, after=v["status"],
                                 location=args.where, reason="Пустая позиция", time=now()))
    row["edits"].append(dict(field=args.field, before=old, after=new, location=args.where,
                             reason=args.reason, time=now()))
    result = effective(row)
    if args.field != "status" and result["status"] != v["status"]:
        row["edits"].append(dict(field="status", before=v["status"], after=result["status"],
                                 location=args.where, reason="Удалено последнее содержание", time=now()))
    effective(row)
    savepage(pagefile(folder, args.number), row)


def run(args):
    c = catalog()
    if args.cmd in ("scan", "check", "register"):
        require(safe(CAT).exists() or not safe(REG).exists(), "Отсутствует каталог при существующем SOURCES.md")
        changes = reconcile(c, args)
        if args.cmd == "check":
            bad = changes
            for h in {r["sha256"] for r in c["files"].values()}:
                f = version(h)
                if f.exists():
                    meta = read(f / "meta.json")
                    data, done = render(f, meta)
                    idx = safe(f / "INDEX.md")
                    print(h[:12], done, "/", meta["count"])
                    if not idx.is_file() or idx.read_text(encoding="utf-8") != data:
                        print("Устаревший указатель", h[:12])
                        bad = True
            if bad:
                print("Проверьте перечень и указатели")
                return 2
        return 0
    p = source(args.file)
    require(p.is_file(), "Проверьте регистрацию файла")
    r = c["files"].get(pathkey(p))
    require(r and r["active"] and p.is_file(), "Проверьте регистрацию файла")
    h = r["sha256"]
    require(digest(p) == h, "Документ изменён. Сначала обновите перечень")
    folder = version(h)
    if args.cmd in ("index", "correct"):
        require(viewhash() in c["views"] or not REG.exists(), "Сначала согласуйте правки SOURCES.md")
    if args.cmd == "index":
        meta = index(p, h, folder, args)
    else:
        meta = read(folder / "meta.json")
    if args.cmd == "correct":
        require(args.sha == h, "Версия источника изменилась")
        correct(folder, meta, args)
    if args.cmd in ("index", "correct"):
        require(digest(p) == h, "Документ изменён в процессе. Перепроверьте кэш")
        body, done = render(folder, meta)
        write(folder / "INDEX.md", body)
        publish(c)
        print(h, done, "/", meta["count"])
        if done < meta["count"]:
            print("Охват неполный")
    elif args.cmd == "page":
        row = loadpage(folder, meta, args.number)
        require(row, "Страница ещё не обработана")
        print(json.dumps(dict(sha=h, rev=page_revision(row), method=row["method"],
                              issue=row["issue"], **effective(row)), ensure_ascii=False))
    elif args.cmd == "find":
        missed, hits = 0, 0
        for n in range(1, meta["count"]+1):
            row = loadpage(folder, meta, n)
            v = effective(row) if row else {}
            missed += v.get("status") != "готово"
            for key in ("label", "note", "text"):
                text = v.get(key, "")
                i = text.casefold().find(args.query.casefold())
                if i >= 0:
                    hits += 1
                    if hits <= 50:
                        print(n, key, clean(text[max(i-35,0):i+100]))
        print("Совпадений по полям", hits, "выведено", min(50,hits), "неполных страниц", missed)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for command in ("scan", "check", "register", "index", "correct", "find", "page"):
        op = sub.add_parser(command)
        if command not in {"scan", "check"}:
            op.add_argument("file")
        if command in {"correct", "page"}:
            op.add_argument("number", type=int)
        if command == "register":
            op.add_argument("--role", required=True)
            op.add_argument("--edition")
        if command == "find":
            op.add_argument("query")
        if command == "index":
            op.add_argument("--lang", default="rus+eng")
            op.add_argument("--dpi", type=int)
            op.add_argument("--models")
            op.add_argument("--tessdata")
            op.add_argument("--upright", action="store_true")
            op.add_argument("--ocr", choices=("auto", "tesseract", "rapid"), default="auto")
            op.add_argument("--redo-page", type=int)
            op.add_argument("--start", type=int, default=1)
            op.add_argument("--limit", type=int, default=25)
            op.add_argument("--retry", action="store_true")
            op.add_argument("--manual", type=int)
        if command == "correct":
            op.add_argument("field", choices=["label","note","text","status"])
            op.add_argument("--rev", type=int, required=True)
            for name in ("sha","value","where","reason"):
                op.add_argument("--"+name, required=True)
            op.add_argument("--old")
    args = parser.parse_args()
    require(safe(ROOT/"AGENTS.md").is_file() and safe(WORK).is_dir(), "Проверьте корень проекта")
    if args.cmd in ("check", "page", "find"):
        return run(args)
    with writer():
        return run(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)
