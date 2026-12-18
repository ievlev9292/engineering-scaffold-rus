"""Build an editable report from the existing probes. The reviewer decides approval."""
import argparse
import hashlib
import json
import platform
import re
import runpy
import shutil
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).absolute().parent
ROOT = HERE.parents[3]
SKILL = HERE.parent
if HERE.resolve(strict=True) != HERE:
    raise SystemExit("Проверьте путь к папке навыка.")
for filename in ("audit.py", "check.py"):
    if (HERE / filename).resolve(strict=True) != HERE / filename:
        raise SystemExit("Проверьте путь к " + filename)
audit = runpy.run_path(str(HERE / "audit.py"))
checks = runpy.run_path(str(HERE / "check.py"))
local = audit["local"]
DIV = "\n\n---\n\n"
LINK = "[Подробный отчёт о проверке]"
STATUS = {"tested": "проверено на примере", "imported": "загружается",
          "not_found": "не найдено", "import_error": "сбой загрузки", "test_error": "сбой пробы",
          "unexpected_result": "неожиданный результат", "process_error": "сбой процесса",
          "probe_error": "нет результата", "timeout": "превышено время"}


def read(p):
    return local(p).read_text(encoding="utf-8-sig")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write(p, data):
    with local(p).open("xb") as f:
        f.write(data)
    if local(p).read_bytes() != data:
        raise OSError(f"Не совпало при чтении {p}")


def texts():
    entry = read(SKILL / "SKILL.md")
    welcome = entry[entry.index("**Добро пожаловать"):].split("\n## ", 1)[0].strip()
    form = read(SKILL / "report-template.md")
    return welcome, form


def link(path):
    return LINK + "(<" + path.as_posix().replace("%", "%25").replace("#", "%23") + ">)"


def free_path(stamp):
    for n in range(1, 1000):
        name = stamp + "_проверка" + (f"_{n:02}" if n > 1 else "") + ".md"
        p = local(ROOT / "logs" / name)
        if not p.exists():
            return p
    raise ValueError("Выберите свободное имя отчёта вручную.")


def objects(record):
    for line in record["out"].splitlines():
        if line.startswith("{"):
            try:
                value = json.loads(line)
            except ValueError:
                continue
            if isinstance(value, dict):
                yield value


def results(record):
    values = {}
    for row in objects(record["check.py"]):
        name = row.get("package")
        if name in checks["PACKAGES"]:
            values[name] = STATUS.get(row.get("status"), "нет результата")
            if row.get("version"):
                values[name] += ", версия " + str(row["version"]).replace("|", " ")
    for mode, name in (("tesseract", "Tesseract через PyMuPDF"), ("rapid", "RapidOCR с кириллицей")):
        item = record["ocr.py " + mode]
        ocr = next(objects(item), {})
        if item["code"] == 0 and ocr.get("functional") is True:
            values[name] = "все строки совпали" if ocr.get("exact") else "работает с расхождениями"
            if mode == "tesseract":
                for lang in ("Русский", "Английский"):
                    values[lang + " язык для Tesseract"] = "использован в пробе"
            else:
                values["Модели RapidOCR с кириллицей"] = "использованы в пробе распознавания"
        else:
            values[name] = "проба не прошла"
    data = next(objects(record["check.py"]), {}).get("scan_data", {})
    for key, title in (("rus", "Русский язык для Tesseract"), ("eng", "Английский язык для Tesseract"),
                       ("models", "Модели RapidOCR с кириллицей")):
        if title not in values:
            found = data.get(key)
            values[title] = ("в стандартных папках не найдено" if found == [] else
                             "файлы есть, работа не подтверждена" if found else "не подтверждено")
    return values


def preview(folder):
    sample = local(checks["SAMPLE"])
    if sample.stat().st_size > 1024**2 or digest(sample.read_bytes()) != audit["SAMPLE_HASH"]:
        raise ValueError("Образец изменён")
    try:
        import pymupdf
    except (ImportError, OSError):
        from io import BytesIO
        import pypdfium2
        buf = BytesIO()
        with pypdfium2.PdfDocument(str(sample)) as doc:
            doc[0].render(scale=2).to_pil().save(buf, format="PNG")
        image = buf.getvalue()
    else:
        with pymupdf.open(str(sample)) as doc:
            image = doc[0].get_pixmap(matrix=pymupdf.Matrix(2, 2)).tobytes("png")
    write(folder / "scan.png", image)


def offers(form, runs, key):
    """Choose provisional paragraphs only for observed gaps. Human review checks context and costs."""
    first = runs[0]
    prefs = next(objects(first["reminders.py"]), None)
    due = first["reminders.py cad"]["out"].strip()
    status = [results(r) for r in runs]
    def absent(name):
        return all(env.get(name) == STATUS["not_found"] for env in status)
    def allowed(*keys):
        return prefs is not None and all(prefs.get(k) not in ("*", key) for k in keys)

    titles = re.findall(r"^\*\*\d+\. (.+)\*\*$", form, re.M)
    groups = []
    reference = (sys.platform == "win32" and sys.maxsize > 2**32 and
                 platform.machine().lower() in {"amd64", "x86_64"} and sys.version_info[:2] == (3, 12))
    core = []
    labels = ("word", "excel", "pdf", "create-pdf", "arrays", "plots", "dxf", "geometry")
    for pkg, flag in zip(checks["PACKAGES"], labels):
        if absent(pkg) and allowed(flag):
            use = next(s.split("|")[2].strip() for s in form.splitlines() if s.startswith("| " + pkg + " |"))
            core.append(f"{pkg} — {use[0].lower() + use[1:]}")
    if absent("PyMuPDF") and allowed("pymupdf"):
        core.append("PyMuPDF — чтение PDF и подготовка сканов")
    missing = []
    for lang, name in (("rus", "русский"), ("eng", "английский")):
        if allowed(lang) and all(next(objects(r["check.py"]), {}).get("scan_data", {}).get(lang) == []
                                 and not next(objects(r["ocr.py tesseract"]), {}).get("functional") for r in runs):
            missing.append(name)
    if missing and allowed("pymupdf", "rus", "eng"):
        core.append("Tesseract — проверю языковые данные для поиска по сканам и при необходимости добавлю " +
                    " и ".join(missing) +
                    (" языки" if len(missing) > 1 else " язык"))
    target = ("В отдельной среде Python вне проекта и приложения" if len(runs) == 1
              else "В согласованной среде Python вне комплекта приложения")
    cost = "Загрузку, место на диске и временные файлы в МБ уточню по совместимым версиям до установки."
    estimates = []
    if reference and absent("ezdxf") and allowed("dxf"):
        estimates.append("Для сравнения, [архив ezdxf 1.4.2](https://pypi.org/project/ezdxf/1.4.2/) "
                         "для Python 3.12 под Windows x64 на PyPI — 3 МБ с округлением вверх без зависимостей.")
    if reference and len(missing) == 2 and absent("PyMuPDF") and allowed("pymupdf", "rus", "eng", "onnx"):
        estimates.append("В пробной установке PyMuPDF версии 2.2 с ONNX Runtime версии 1.32.0 и двумя языками Tesseract "
                         "потребовалось около 100 МБ загрузки и 200 МБ на диске.")
    if core:
        groups.append((titles[0], target + " предлагаю добавить следующие средства.\n\n" +
                       "\n".join("- " + p for p in core) + "\n\nМожно отложить до первой задачи с этими файлами. " + " ".join(estimates + [cost])))
    comparison = ''
    rapid_ok = any(next(objects(r["ocr.py rapid"]), {}).get("functional") for r in runs)
    if (not rapid_ok and (absent("RapidOCR") or absent("ONNX Runtime"))
            and allowed("rapid", "onnx", "models") and
            any(allowed(*deps) for deps in (("pymupdf",), ("pdfium", "pillow")))):
        comparison = ("В пробе после установки PyMuPDF с ONNX Runtime добавление RapidOCR версии 3.10.1 с кириллицей "
                      "и Shapely 2.2.0 потребовало ещё около 100 МБ загрузки и 200 МБ на диске. "
                      if reference and absent("Shapely") and allowed("geometry") and len(missing) == 2
                      and absent("PyMuPDF") and allowed("pymupdf", "rus", "eng") else "")
        groups.append((titles[1], "Для сложных сканов пригодится второй способ распознавания. " +
                       target + " проверю RapidOCR, ONNX Runtime для процессора, модели с кириллицей и чтение PDF "
                       "через PyMuPDF или pypdfium2 с Pillow. Добавлю только недостающие части. "
                       "Результат нужно сверять с оригиналом. Этот пункт можно отложить. " + comparison + cost))
    cad = due in ("offer", "remind") and (allowed("dxf") or any(
        s.get("ezdxf", "").startswith(STATUS["tested"]) for s in status))
    if cad:
        cad_text = next(s for s in form.split("\n\n") if s.startswith("Если вы работаете с AutoCAD,")).split("{")[0]
        groups.append((titles[2], cad_text.strip() + "\n\nИнструкции и ресурсы размещу в "
                       "\u0060.agents/skills/omnicad-skill/\u0060, программу и недостающие зависимости, включая ezdxf, "
                       "в согласованной среде Python. [Архив версии 1.3.0](https://github.com/Haruhi764/OmniCAD-Skill/releases/expanded_assets/v1.3.0) "
                       "для ориентира — 3 МБ с округлением вверх без зависимостей. "
                       "Совместимость с вашей версией AutoCAD проверю отдельно. " + cost))
    if not groups:
        return []
    intro = next(p for p in form.split("\n\n") if p.startswith("Я могу взять настройку"))
    out = ["### Что рекомендую установить дополнительно", intro]
    for n, (title, text) in enumerate(groups, 1):
        out.extend([f"**{n}. {title}**", text])
    estimate = ("Приведённые размеры архивов не учитывают общие зависимости. " if cad else "")
    if comparison:
        estimate += "Вместе оба этапа распознавания в пробе заняли около 200 МБ загрузки и 400 МБ на диске. "
    out.append(estimate + "Полный объём загрузки и место на диске в МБ уточню по плану установки. Общие файлы учту один раз.")
    call = next(p for p in form.split("\n\n") if p.startswith("Напишите в этом чате"))
    example = "OmniCAD" if cad else ("основной комплект" if core else "RapidOCR")
    out.extend(["**Как поступить?**", call.replace("{Дай пример по фактическому составу.}",
                "Например, «Установи только " + example + "».").replace("{название}", example)])
    return out


def project_info(first):
    folders = ["input", "work", "tmp", "logs", "output", "templates"]
    files = audit["FILES"]
    def found(name, directory=False):
        try:
            p = local(ROOT / name)
            return p.is_dir() if directory else p.is_file()
        except (OSError, ValueError):
            return False
    facts = [f"Проверены папки ({sum(found(n, True) for n in folders)} из {len(folders)}) "
             f"и обязательные файлы ({sum(map(found, files))} из {len(files)})."]
    audit_result = first["audit.py"]
    coverage, *notes = audit_result["out"].splitlines() or [""]
    links = re.search(r"ссылок (\d+)", coverage)
    facts.append(f"Проверено ссылок — {links[1]}." if links else "Подсчёт ссылок не подтверждён.")
    if audit_result["code"] and not notes:
        notes.append("Сверка структуры папки неполна")
    for name in ("work/SOURCES.md", "work/refs/catalog.json"):
        facts.append(f"`{name}`" + (" найден." if found(name) else " не найден."))
    source = first["sources.py check"]
    for line in source["out"].splitlines():
        if line.startswith("В перечне "):
            facts.append("Документов при сверке — " + line.split()[-1] + ".")
        elif line.startswith("Добавлен "):
            notes.append("В перечне нет документа " + line[9:].rsplit(" ", 1)[0])
        elif source["code"] and line != "Проверьте перечень и указатели":
            notes.append(line)
    if source["code"]:
        facts.append("Сверка перечня требует внимания.")
    if not notes and source["code"]:
        notes.append("Проверка перечня документов не завершена")
    notes = [re.sub(r"^(.+) – проверьте ссылку на (.+)$", r"В \1 ссылка ведёт к отсутствующему файлу \2", s)
             for s in notes]
    reports = sorted(p.name for p in local(ROOT / "logs").iterdir()
                     if re.fullmatch(r"\d{8}_\d{4}_(проверка|аудит)(_\d+)?\.md", p.name) and found("logs/" + p.name))
    facts.append("Последняя запись — " + reports[-1] + "." if reports else "Прежних отчётов со штатным именем не найдено.")
    return " ".join(facts), ". ".join(notes[:6])


def scan_info(runs):
    lines = []
    for i, run in enumerate(runs, 1):
        for mode, name in (("tesseract", "Tesseract"), ("rapid", "RapidOCR")):
            info = next(objects(run["ocr.py " + mode]), {})
            if info.get("functional") and not info["exact"]:
                observed = [line.strip() for line in info["text"].splitlines() if line.strip()]
                expected = ["Проверка защиты", "Circuit breaker QF12", "Ток 12,5 А", "1000/5", "TA5"]
                if len(observed) == len(expected):
                    delta = ", ".join(f"«{a}» → «{b}»" for a, b in zip(expected, observed) if a != b)
                    lines.append(f"№{i}, {name} — {delta}.")
                else:
                    lines.append(f"№{i}, {name} — проверьте строки по оригиналу. Получено «{' / '.join(observed)}».")
    return " ".join(lines)

def body(runs, args):
    welcome, form = texts()
    main = form.split("\n## Результаты обслуживания инженерной папки\n", 1)[1].split(DIV, 1)[0]
    settings = main[main.index("### Рекомендуемые"):main.index("{При просьбе")].strip()
    settings = re.sub(r" *\{[^}]+\}", "", settings)
    results_by_env = [results(run) for run in runs]
    facts, issues = project_info(runs[0])
    tested = [use for pkg, use in (("lxml", "обработка XML"), ("openpyxl", "чтение таблиц Excel"),
              ("pdfplumber", "чтение PDF"), ("NumPy", "расчёты"), ("ezdxf", "работа с DXF"))
              if any(s.get(pkg, "").startswith(STATUS["tested"]) for s in results_by_env)]
    opening = "Для работы с документами и расчётами проверены отдельные операции (" + ", ".join(tested) + ")" + "." if tested else "Возможности программ требуют уточнения."
    if issues:
        opening += " " + issues + "."
    if any(next(objects(run["ocr.py " + key]), {}).get("functional") for key in ("tesseract", "rapid") for run in runs):
        opening += " На сканах доступен поиск по распознанному тексту. Важные числа и обозначения нужно сверять с оригиналом."
    else:
        opening += " Автоматическое распознавание сканов пока не подтверждено."
    choices = [] if args.only else offers(form, runs, args.key)
    if choices:
        opening += " Ниже можно выбрать дополнения. Установку начну только с вашего согласия."
    elif not issues and all(v["code"] == 0 for r in runs for v in r.values()):
        opening += " Для проверенных операций дополнительных действий сейчас не требуется."
    if issues:
        action = "Рекомендую написать в этом чате «Объясни, как найденные расхождения повлияют на мою работу»."
    elif choices:
        action = "Рекомендую сначала написать в этом чате «Уточни объёмы без установки». Так вы узнаете, сколько места понадобится, до принятия решения."
    else:
        action = "Рекомендую описать в этом чате первую задачу. Можно начать с вопроса «Какие документы понадобятся для моей задачи?»"
    parts = [welcome, "## Результаты обслуживания инженерной папки", opening,
             "**Следующий шаг.** " + action, settings, *choices]
    summary = []
    for i, run in enumerate(runs, 1):
        info = next(objects(run["check.py"]), {})
        summary.append(f"№{i} — " + ("Python " + str(info["version"]) if "version" in info else "запуск не подтверждён"))
    parts.extend(["### Технические подробности", facts, args.app.rstrip().rstrip(".") + ".",
                  ("Среда " if len(summary) == 1 else "Среды в таблицах. ") + ". ".join(summary) + "."])
    visible = {s.strip().lower() for s in args.skills.split(",")}
    special = {"Scaffold Maintenance": "Выполнены местные пробы, результаты ниже",
               "Reference Documents": "Перечень сверен без записи" if not runs[0]["sources.py check"]["code"]
                                      else "Сверка требует внимания",
               "Визуальная проверка в Codex": "⟦скан⟧", args.reviewer: "Рецензент этого отчёта"}
    if runs[0]["reminders.py cad"]["out"].strip() in ("offer", "remind"):
        special["OmniCAD"] = "Проектной копии нет"
    for table in main.split("\n\n"):
        if not table.startswith("|"):
            continue
        lines = []
        for row in table.splitlines():
            if "{результат}" in row:
                label = row.split("|")[1].strip()
                text = "Доступно в списке" if label.lower() in visible else "Доступность не подтверждена"
                if label in checks["PACKAGES"] or any(label in r for r in results_by_env):
                    text = ". ".join(f"№{i} — " + r.get(label, "нет результата")
                                     for i, r in enumerate(results_by_env, 1))
                row = row.replace("{результат}", special.get(label, text))
            lines.append(row)
        parts.append("\n".join(lines))
    parts.append((scan_info(runs) + " Важные числа, единицы и обозначения сверяйте с оригиналом.").strip())
    return "\n\n".join(parts)


def diagnostic(record):
    info = next(objects(record["check.py"]), {})
    packages = list(objects(record["check.py"]))[1:]
    parts = ["Проверка среды. " + ", ".join(k + (" доступен" if v else " не найден")
                                           for k, v in info.get("modules", {}).items()) + "."]
    gaps = [p["package"] for p in packages if p.get("status") == "not_found"]
    if gaps:
        parts.append("В этой среде не найдены модули " + ", ".join(gaps) +
                     ". Проверка ограничена путями изолированного интерпретатора.")
    if len(packages) != len(checks["PACKAGES"]):
        parts.append("Не все пробы пакетов вернули результат.")
    for mode in ("tesseract", "rapid"):
        item = record["ocr.py " + mode]
        row = next(objects(item), {})
        if row.get("functional"):
            status = "строки совпали" if row["exact"] else "есть расхождения, нужна сверка по изображению"
        else:
            status = row.get("issue") or "запуск не подтверждён, код " + str(item["code"])
        parts.append(mode + " — " + status + ".")
    return " ".join(parts)


def draft(args):
    now = datetime.now().astimezone()
    stamp = now.strftime("%Y%m%d_%H%M")
    if not re.fullmatch("[a-zA-Z0-9_-]{1,40}", args.key) or args.key.startswith("-"):
        raise ValueError("Используйте короткий ключ из букв и цифр.")
    folder = local(ROOT / "tmp" / (stamp + "_" + args.key))
    if not local(ROOT / "logs").is_dir():
        raise ValueError("Нет папки logs. Продолжите по форме без записи отчёта.")
    paths = list(dict.fromkeys([Path(sys.executable), *args.also]))
    for path in paths:
        if not path.is_absolute() or not re.fullmatch(r"python(?:3(?:\.\d+)?)?(?:\.exe)?", path.name, re.I):
            raise ValueError("Нужен полный проверенный путь к Python.")
    if len(paths) == 1 and not (args.single or "").strip():
        raise ValueError("Укажите вторую среду или причину проверки одной.")
    folder.mkdir()
    print(folder, flush=True)
    runs, appendix = [], [f"Проверка {now.isoformat(timespec='minutes')}. Папка {ROOT.as_posix()}.",
                          f"На диске свободно {shutil.disk_usage(folder).free // 1000000} МБ.",
                          "Пробы по порядку — папка, документы, выбор дополнений, напоминание OmniCAD, "
                          "пакеты, Tesseract и RapidOCR. Файлы проб находятся в tmp/" + folder.name + "/."]
    for i, python in enumerate(paths, 1):
        record = {}
        checks["run_all"](args.key, python=str(python), records=record)
        runs.append(record)
        raw = json.dumps(record, ensure_ascii=False, indent=2).encode()
        write(folder / f"probe{i}.json", raw)
        codes = [v["code"] for v in record.values()]
        evidence = f"№{i} — {python}. probe{i}.json, SHA-256 {digest(raw)}. Коды {codes}."
        appendix.append(evidence)
        appendix.append(diagnostic(record))
        print(evidence, flush=True)
        for name, data in record.items():
            if name != "check.py":
                print(name, (data["out"] + data["err"])[:700])
    try:
        preview(folder)
        print("Сверьте scan.png визуально.")
    except Exception as exc:
        print("Проверьте изображение другим способом.", type(exc).__name__, str(exc)[:200])
    path = free_path(stamp)
    if args.single:
        appendix.append("Проверена одна среда. " + args.single)
    message = body(runs, args) + "\n\n" + link(path)
    appendix.append(f"Система {sys.platform}. Ключ {args.key}. Пользователь запросил " +
                    ("только проверку." if args.only else "обычное обслуживание."))
    appendix.append("Подробности проб, решения о дополнениях и результаты распознавания сохранены в файлах проб.")
    if "### Что рекомендую установить дополнительно" in message:
        costs = ["Основания для ориентиров — references/setup.md. Размеры архивов без зависимостей округлены вверх до целых МБ."]
        if "pypi.org/project/ezdxf/" in message:
            costs.append("Архив ezdxf 1.4.2 на PyPI для cp312 win_amd64 — 2,9 МБ.")
        if "OmniCAD-Skill/releases/" in message:
            costs.append("Архив OmniCAD 1.3.0 на GitHub — 2,16 МБ.")
        appendix.append(" ".join(costs))
    appendix.append("⟦диагностика⟧")
    full = message + DIV + "### Приложение к журналу\n\n" + "\n\n".join(appendix) + "\n"
    write(folder / "draft.md", full.encode())
    print("Сейчас сверьте scan.png через view_image, draft.md и результаты каждой среды. "
          "Проверьте источники и объёмы по references/setup.md и references/omnicad.md. "
          "Следующий вызов report.py ready", folder.name,
          '--visual "результат сверки" --notes "диагностика и источники". После этого передайте текст рецензенту.')


def review(args):
    if not re.fullmatch(r"\d{8}_\d{4}_[a-zA-Z0-9_-]{1,40}", args.folder):
        raise ValueError("Укажите имя созданной папки внутри tmp.")
    folder = local(ROOT / "tmp" / args.folder)
    file = local(folder / "draft.md")
    raw = file.read_bytes()
    original = raw
    if args.action == "ready" and (args.visual or args.notes):
        if not (args.visual or "").strip() or not (args.notes or "").strip():
            raise ValueError("Укажите результат визуальной сверки и диагностику.")

        old = raw.decode("utf-8-sig")
        if "⟦скан⟧" not in old or "⟦диагностика⟧" not in old:
            raise ValueError("Данные уже внесены. Отредактируйте draft.md и повторите ready только с именем папки.")
        raw = old.replace("⟦скан⟧", args.visual).replace("⟦диагностика⟧", args.notes).encode()
    sha = digest(raw)
    full = raw.decode("utf-8-sig").replace("\r\n", "\n")
    public, appendix = full.split(DIV)
    welcome, form = texts()
    if any(x in full for x in ("⟦", "⟧")) or re.search(r"\{[^{}\n]+\}", public):
        raise ValueError("Заполните поля черновика, включая приложение.")
    required = ["## Результаты обслуживания инженерной папки", "### Рекомендуемые настройки приложения",
                "**Модель и уровень рассуждений.", "**Разрешения.", "### Технические подробности"]
    if re.search(r"\\n(?:\\n|[ *#|])", public):
        raise ValueError("Замените буквальные последовательности переноса строк настоящими переносами.")
    if not public.startswith(welcome + "\n\n") or not appendix.startswith("### Приложение к журналу\n"):
        raise ValueError("Проверьте приветствие и приложение.")
    intro = public.split(required[1], 1)[0]
    if not re.search(r"^\*\*Следующий шаг\.\*\* [^\n]+в этом чате[^\n]+", intro, re.M):
        raise ValueError("Предложите конкретный следующий шаг в этом чате до раздела настроек.")
    if any(public.count(x) != 1 for x in required) or sorted(required, key=public.index) != required:
        raise ValueError("Проверьте разделы по форме.")
    labels = [s.split("|")[1].strip() for s in form.splitlines() if "{результат}" in s]
    rows = [s for s in public.splitlines() if s.startswith("| ") and s.split("|")[1].strip() in labels]
    if public.count("|---|---|---|") != 3 or len(labels) != 27 or [s.split("|")[1].strip() for s in rows] != labels or any(
            len(s.split("|")) != 5 or not s.split("|")[3].strip() for s in rows):
        raise ValueError("Сверьте все 27 строк таблиц.")
    section = "### Что рекомендую установить дополнительно"
    headings = re.findall(r"^#{2,3} .+$", public, re.M)
    if headings != [required[0], required[1], *([section] if section in public else []), required[-1]]:
        raise ValueError("Сохраните заголовки и порядок разделов по форме.")
    if section in public:
        if "Пользователь запросил только проверку." in appendix:
            raise ValueError("При запросе только проверки уберите раздел установки.")
        offers = public.split(section)[1].split(required[-1])[0].strip()
        nums = re.findall(r"^\*\*(\d+)\. ", offers, re.M)
        if (not nums or nums != [str(n + 1) for n in range(len(nums))]
                or "**Как поступить?**" not in offers or "МБ" not in offers
                or offers.split("\n\n")[0] not in [p for p in form.split("\n\n") if p.startswith("Я могу ")]):
            raise ValueError("Сверьте вступление, нумерацию, объёмы и выбор в разделе установки.")
    reviewers = [row.split("|")[1].strip() for row in rows[-2:] if "Рецензент этого отчёта" in row]
    if len(reviewers) != 1:
        raise ValueError("Укажите одного рецензента в таблице.")
    path = free_path(args.folder[:13])
    if public.splitlines()[-1] != link(path):
        raise ValueError("Исправьте последнюю строку и повторите проверку. " + link(path))
    evidence = re.findall(r"(probe[0-9]+\.json), SHA-256 ([0-9a-f]{64})", appendix)
    if not evidence or {name for name, _ in evidence} != {p.name for p in folder.glob("probe*.json")}:
        raise ValueError("Проверьте комплект результатов.")
    for name, checksum in evidence:
        if digest(local(folder / name).read_bytes()) != checksum:
            raise ValueError("Изменились данные " + name)
    if args.action == "ready":
        if original != raw:
            if local(file).read_bytes() != original or file.stat().st_nlink != 1:
                raise ValueError("Проверьте ссылки на черновик.")
            local(file).write_bytes(raw)
            if file.read_bytes() != raw:
                raise OSError("Не удалось подтвердить запись черновика")
        print(f"Сейчас вызовите отдельного рецензента {reviewers[0]} и передайте запрос пользователя и этот текст.\n"
              f"«Вы независимый рецензент. Только чтение, без делегирования и нового запуска. Корень {ROOT}. "
              f"Проверьте {file}, SHA-256 {sha}. Прочитайте весь отчёт с приложением, затем по одному все probe*.json рядом. "
              + (f"Отдельно посмотрите {folder / 'scan.png'} через view_image. " if local(folder / 'scan.png').is_file() else "") +
              f"В {SKILL} сверьте checks.md, report-template.md, references/setup.md и правила OmniCAD. "
              "Обрезанный текст дочитайте по частям. Проверьте доказательства, решения, разрешения, состав и объёмы. "
              "Различайте ориентир и точную оценку. Верните PASS с хешем и охватом либо BLOCKED с конкретными замечаниями».\n"
              "Дождитесь ответа. При BLOCKED устраните замечания, повторите ready и вызовите followup_task для того же "
              "рецензента, в том числе если он не закончил чтение. Дождитесь решения. "
              f"После PASS выполните save {args.folder} {reviewers[0]} {sha}, если хеш не изменился. "
              "Ваш окончательный ответ — весь вывод save дословно с приветствием, следующим шагом, таблицами, рекомендациями и ссылкой.")
        return
    if args.approved != sha or args.reviewer != reviewers[0]:
        raise ValueError("Нужен PASS на точный текст от указанного рецензента.")
    if local(file).read_bytes() != original:
        raise ValueError("Во время проверки изменился черновик.")
    note = f"\n{datetime.now().astimezone().isoformat(timespec='seconds')} — {args.reviewer}, PASS. " \
           f"Текст, приложение и результаты проб. SHA-256 черновика {sha}.\n"
    write(path, raw + note.encode())
    print(public)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    start = commands.add_parser("draft")
    start.add_argument("key")
    scope = start.add_mutually_exclusive_group(required=True)
    scope.add_argument("--also", action="append", type=Path, default=[], help="Другой проверенный Python")
    scope.add_argument("--single", help="Причина проверки одной среды")
    start.add_argument("--only", action="store_true", help="Только проверка без предложений установки")
    start.add_argument("--reviewer", choices=("Terra", "Luna"), default="Terra")
    start.add_argument("--app", required=True, help="Комплект, проверка текущего чата и сводки, без личных данных")
    start.add_argument("--skills", required=True, help="Видимые навыки и модели через запятую")
    ready = commands.add_parser("ready")
    ready.add_argument("folder")
    ready.add_argument("--visual")
    ready.add_argument("--notes")
    finish = commands.add_parser("save", help="Только после независимой проверки")
    finish.add_argument("folder")
    finish.add_argument("reviewer", choices=("Terra", "Luna"))
    finish.add_argument("approved", help="SHA-256 одобренного черновика")
    args = parser.parse_args()
    try:
        draft(args) if args.action == "draft" else review(args)
    except (OSError, ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from None
