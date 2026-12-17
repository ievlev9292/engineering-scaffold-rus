"""Local checks, chat reports and explicit maintenance decisions. No installs, network or app calls."""
import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[4]
LOG = ROOT / "logs"
STATE = LOG / "OMNICAD.json"
SKILL = ".agents/skills/scaffold-maintenance"
REF = ".agents/skills/reference-documents"
LIMIT = 10000
FILES = ["AGENTS.md", "PREFERENCES.md", "README.md", "templates/TASK.md", "templates/RELEASE.md",
         SKILL+"/SKILL.md", SKILL+"/agents/openai.yaml", SKILL+"/scripts/maintenance.py",
         SKILL+"/references/without-python.md", SKILL+"/references/messages.md", SKILL+"/references/omnicad.md", SKILL+"/references/ocr.md", SKILL+"/references/diagnostics.md",
         REF+"/scripts/ocr.py", REF+"/references/ocr-test.pdf", REF+"/SKILL.md", REF+"/scripts/sources.py", REF+"/references/indexing.md"]


def local(p):
    current = ROOT
    for part in p.relative_to(ROOT).parts:
        if part == ".." or ":" in part or (os.name == "nt" and part.endswith((" ", "."))):
            raise ValueError("выход за границы проекта")
        current /= part
        try:
            s = current.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(s.st_mode) or getattr(s, "st_file_attributes", 0) & 1024:
            raise ValueError("ссылка или перенаправление")
        if not (stat.S_ISDIR(s.st_mode) or stat.S_ISREG(s.st_mode)):
            raise ValueError("особый файл")
    return p


def tag(p):
    return p.relative_to(ROOT).as_posix().replace("\n", " ").replace("\r", " ")


def state():
    if not local(STATE).exists():
        return {}
    v = json.loads(STATE.read_text(encoding="utf-8"))
    if not isinstance(v, dict) or not isinstance(v.get("key"),str) or v.get("decision") not in {"later","stop","installed","offered","reset"}:
        raise ValueError("Проверьте запись OmniCAD")
    return v


def reminder(args, now):
    # Compatibility with old callers. Sending or drafting an offer changes nothing.
    if args.action == "offered":
        return "unchanged"
    s = state()
    if s.get("decision") == "offered":
        # Old versions recorded a message, not an answer. Ignore its seen list and timeout.
        s = {}
    seen = s.get("seen", [])
    if not isinstance(seen, list) or any(not isinstance(k, str) for k in seen):
        raise ValueError("Проверьте ключи напоминаний")
    d = s.get("decision")
    if args.action == "due":
        if local(ROOT / ".agents/skills/omnicad-skill").exists():
            return "silent"
        if d in ("stop", "installed") or args.key in seen:
            return "silent"
        if not d or d == "reset":
            return "offer" if args.event == "maintenance" else "silent"
        if s.get("next") and now < datetime.fromisoformat(s["next"]):
            return "silent"
        return "remind"
    if args.action == "later":
        if d == "stop":
            raise ValueError("Пользователь отключил напоминания")
        if args.key in seen:
            return "unchanged"
        seen.append(args.key)
    else:
        seen = []
    # Only a second or later explicit deferral starts the seven-day interval.
    after = now + timedelta(days=7) if args.action == "later" and d == "later" else None
    record = dict(seen=seen, decision=args.action, key=args.key, time=now.isoformat(),
                  next=after.isoformat() if after else None)
    save_decision(STATE, record)
    if state() != record:
        raise ValueError("Не удалось подтвердить запись")
    return args.action


def save_decision(path, record):
    local(path)
    with tempfile.NamedTemporaryFile(dir=local(LOG), delete=False, mode="w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False)
    os.replace(f.name, local(path))


MODES = (
    "**Режим работы.** ChatGPT и Codex – два режима одного и того же приложения на компьютере. "
    "Для работы с инженерной папкой рекомендую Codex. Переключатель обычно находится "
    "в левом верхнем углу окна. "
)
SWITCH = {
    "unknown": ("Если там написано **ChatGPT**, нажмите на эту надпись, выберите **Codex** "
                "и откройте там эту же инженерную папку как проект. "
                "Если уже выбран Codex, ничего менять не нужно."),
    "chatgpt": ("Сейчас у вас открыт **ChatGPT**. Нажмите на эту надпись, выберите **Codex** "
                "и откройте там эту же инженерную папку как проект. "
                "Для проверки в Codex напишите в новом чате `$scaffold-maintenance`."),
    "codex": "У вас уже выбран **Codex**. Переключаться и повторять команду не нужно.",
}
MODEL = """**Модель и уровень рассуждений.** Для инженерных задач рекомендую выбрать модель **Sol** (например, **GPT-6.2 Sol**) и уровень рассуждений **«Высокий» (High)**. Откройте меню выбора модели в поле сообщения. Если видите ползунок «Мощность», нажмите «Дополнительно». Высокий уровень полезен для подробного анализа, но лимит использования может расходоваться быстрее. Если такого варианта нет, можно продолжить с доступными настройками."""
PERMISSIONS = {
    "unknown": ("Под полем сообщения обычно есть меню разрешений. Если в нём доступен пункт "
                "«Подтверждать за меня» (Approve for me), рекомендую выбрать его для обычной работы. "
                "Часть запросов проверит другой ИИ. Вопросов будет меньше, но он может по ошибке "
                "разрешить нежелательное действие или отклонить нужное. Если хотите решать сами, "
                "оставьте ручное подтверждение, если оно доступно."),
    "enabled": ("В меню под полем сообщения уже выбрано «Подтверждать за меня» (Approve for me). "
                "Рекомендую оставить этот вариант. Другой ИИ проверяет часть запросов и реже отвлекает вас, "
                "но может по ошибке разрешить лишнее или отклонить нужное действие. Если хотите решать сами, выберите ручное подтверждение, если оно доступно."),
    "manual": ("Сейчас вы сами решаете, что разрешить. Чтобы получать меньше вопросов, в меню разрешений "
               "под полем сообщения рекомендую выбрать «Подтверждать за меня» (Approve for me). Тогда часть "
               "запросов проверит другой ИИ. Он может ошибиться, поэтому ручное подтверждение тоже можно оставить."),
    "unavailable": ("В меню под полем сообщения сейчас нет пункта «Подтверждать за меня» (Approve for me). "
                    "При таком выборе часть запросов проверял бы другой ИИ. Это экономит время, но возможны ошибки. "
                    "Оставьте текущие настройки и проверяйте запросы по мере их появления."),
}
REMINDERS = {
    "unknown": "Если в меню разрешений есть «Подтверждать за меня» (Approve for me), рекомендую этот вариант.",
    "enabled": "Уже выбрано «Подтверждать за меня» (Approve for me). Ничего менять не нужно.",
    "manual": "У вас ручное подтверждение. Чтобы получать меньше вопросов, можно выбрать «Подтверждать за меня» (Approve for me).",
    "unavailable": "Вариант «Подтверждать за меня» (Approve for me) сейчас недоступен. Оставьте текущие настройки.",
}
INTRO = "Я могу самостоятельно скачать, установить, настроить и проверить все необходимые дополнения. Для этого достаточно вашего согласия в этом чате. Вам не придётся самостоятельно разбираться в установке программ."
BASIC = "Основной комплект инструментов для инженерной работы"
TITLE = "## Результаты обслуживания инженерной папки"
SETTINGS = "### Рекомендуемые настройки приложения"
CAD_OFFER = (
    "Если вы работаете с AutoCAD, рекомендую установить навык OmniCAD. "
    "Навык – это набор инструкций и инструментов для Codex. OmniCAD помогает готовить чертежи "
    "и находить ошибки в размерах, слоях и надписях. Проверки могут занимать больше времени "
    "и расходовать больше токенов, поэтому доступный лимит работы с ИИ будет исчерпываться быстрее. "
    "Работать с документами и расчётами можно и без OmniCAD."
)
LOCATIONS = {
    "separate": "Для дополнительных программ создам отдельную рабочую среду на этом компьютере. Файлы приложения останутся без изменений.",
    "existing": "Добавлю программы в рабочую среду проекта. Если потребуется изменить уже установленные программы, сначала объясню последствия и согласую изменения с вами.",
}
# IDs describe components, not test outcomes. Only the caller has the evidence.
SKILLS = {
    "maintenance": ("Scaffold Maintenance", "Проверка инженерной папки и инструментов"),
    "refs": ("Reference Documents", "Учёт основных документов и поиск по ним"),
    "documents": ("Documents", "Подготовка документов Word"),
    "sheets": ("Spreadsheets", "Работа с электронными таблицами"),
    "pdf-skill": ("PDF", "Работа с документами PDF"),
    "cad": ("OmniCAD", "Подготовка и проверка чертежей AutoCAD"),
}
PACKAGES = {
    "word": ("lxml", "Точечная правка документов Word с сохранением оформления"),
    "excel": ("openpyxl", "Чтение и проверка таблиц и формул Excel"),
    "pdf": ("pdfplumber", "Извлечение текста и таблиц из PDF"),
    "create-pdf": ("ReportLab", "Создание PDF из текста и таблиц"),
    "arrays": ("NumPy", "Численные расчёты"),
    "plots": ("Matplotlib", "Построение графиков по результатам расчётов"),
    "dxf": ("ezdxf", "Чтение, создание и правка чертежей DXF"),
    "geometry": ("Shapely", "Проверка расстояний и пересечений на чертеже"),
    "pymupdf": ("PyMuPDF", "Чтение PDF и подготовка страниц к распознаванию"),
    "rapid": ("RapidOCR", "Запасной способ распознавания текста"),
    "onnx": ("ONNX Runtime", "Запуск моделей распознавания на компьютере"),
    "pillow": ("Pillow", "Обработка изображений"),
    "pdfium": ("pypdfium2", "Преобразование страницы PDF в изображение"),
}
OTHER = {
    "rus": ("Русский язык для Tesseract", "Распознавание русского текста"),
    "eng": ("Английский язык для Tesseract", "Распознавание английского текста"),
    "models": ("Модели RapidOCR с кириллицей", "Поиск и чтение текста на сканах"),
    "tesseract": ("Tesseract через PyMuPDF", "Основное распознавание сканов"),
    "rapid-test": ("RapidOCR с кириллицей", "Запасное распознавание сканов"),
    "visual": ("Визуальная проверка в Codex", "Сверка чисел и обозначений с оригиналом"),
    "terra": ("Terra", "Независимая проверка перед выпуском"),
    "luna": ("Luna", "Независимая проверка перед выпуском"),
}
COMPONENTS = {**SKILLS, **PACKAGES, **OTHER}
OPTIONS = [*PACKAGES, "rus", "eng", "models"]
SETS = {"scans": ("pymupdf", "rus", "eng"), "backup": ("rapid", "onnx", "models")}
GROUPS = ("basic", "backup", "cad")
STATES = {
    "tested": "Проверено на примере", "builtin": "Проверено во встроенном Python",
    "loaded": "Загружено во встроенном Python", "available": "Доступно", "missing": "Отсутствует", "failed": "Проверка выявила проблему",
    "unknown": "Не удалось проверить",
}
PREFS = LOG / "TOOLS.json"


def expand(keys):
    return list(dict.fromkeys(k for key in keys for k in SETS.get(key, (key,))))


def preferences():
    if not local(PREFS).exists():
        return {}
    if PREFS.stat().st_size > 65536:
        raise ValueError("Слишком большой файл решений")
    prefs = json.loads(PREFS.read_text(encoding="utf-8"))
    if (not isinstance(prefs, dict) or any(k not in OPTIONS or not isinstance(v, str) or not v
                                          for k, v in prefs.items())):
        raise ValueError("Проверьте запись о решениях по дополнениям")
    return prefs


def choice(args):
    """Store real answers only. '*' means stop, a session key suppresses a deferred item until the next visit."""
    if not args.session or len(args.session) > 128 or not args.session.isprintable():
        raise ValueError("Нужен короткий ключ сеанса без личных данных")
    prefs = preferences()
    for key in expand(args.items):
        if args.action == "reset":
            prefs.pop(key, None)
        elif args.action == "stop":
            prefs[key] = "*"
        else:
            if not args.session or args.session == "*" or prefs.get(key) == "*":
                raise ValueError("Проверьте сеанс и предыдущее решение")
            prefs[key] = args.session
    save_decision(PREFS, prefs)
    if preferences() != prefs:
        raise ValueError("Не удалось подтвердить запись")


def rounded_mb(value):
    # Decimal megabytes. Always round the group's raw byte sum upwards.
    mb = (value + 999_999) // 1_000_000
    step = 1 if mb <= 10 else 10 if mb <= 100 else 50 if mb <= 1000 else 100
    return (mb + step - 1) // step * step


def sizes(parts, groups):
    """Shared components appear once, e.g. --size basic+backup 20000000 50000000."""
    chunks = []
    for spec, download, disk in parts:
        keys = set(spec.split("+"))
        if not keys.issubset(GROUPS):
            raise ValueError("Проверьте группы для оценки объёма")
        values = tuple(None if s == "?" else int(s) for s in (download, disk))
        if any(v is not None and v < 0 for v in values):
            raise ValueError("Объём в байтах должен быть неотрицательным")
        chunks.append((keys, values))

    def estimate(wanted):
        relevant = [v for keys, v in chunks if wanted & keys]
        covered = all(any(g in keys for keys, _ in chunks) for g in wanted)
        def amount(i):
            if not covered or any(v[i] is None for v in relevant):
                return "пока нет надёжной оценки"
            amount_mb = rounded_mb(sum(v[i] for v in relevant))
            return f"около {amount_mb} МБ" if amount_mb else "0 МБ"
        return "Загрузка из интернета – " + amount(0) + ". Место на диске после установки – " + amount(1) + "."
    return {g: estimate({g}) for g in groups} | {"total": estimate(set(groups))}


def settings(args):
    if args.repeat:
        mode = MODES + SWITCH[args.mode] if args.mode == "chatgpt" else (
            "**Рекомендуемые настройки.** Для работы с инженерной папкой рекомендую режим Codex.")
        return mode + " " + REMINDERS[args.permissions]
    return SETTINGS + "\n\n" + MODES + SWITCH[args.mode] + "\n\n" + MODEL + "\n\n**Разрешения.** " + PERMISSIONS[args.permissions]


def group_for(key):
    if key == "cad":
        return "cad"
    return "backup" if key in SETS["backup"] else "basic"


def describe(group, keys, supports_scans):
    if group == "cad":
        return "Навык OmniCAD для работы с AutoCAD", CAD_OFFER
    if group == "backup":
        missing = ", ".join("модели с кириллицей" if key == "models" else COMPONENTS[key][0] for key in keys)
        return ("Дополнительное распознавание текста RapidOCR",
                "RapidOCR может разобрать текст, если основной способ распознавания ошибается. "
                f"Добавлю {missing}. Рекомендую этот вариант, если вы часто работаете со сканами. "
                "Если сканы встречаются редко, настройку можно отложить.")
    if keys == ["dxf"]:
        return (BASIC, "Рекомендую добавить **пакет Python `ezdxf` для чертежей DXF**. "
                "С ним я смогу читать, создавать и редактировать чертежи, извлекать размеры, координаты "
                "и надписи. Если вы пока не работаете с DXF, установку можно отложить.")
    lines = []
    for key in keys:
        if key not in SETS["scans"] or not supports_scans:
            name, purpose = COMPONENTS[key]
            lines.append(f"- `{name}` – {purpose[0].lower() + purpose[1:]}.")
    scan_names = {"pymupdf": "PyMuPDF", "rus": "файл русского языка", "eng": "файл английского языка"}
    scans = [scan_names[key] for key in keys if key in scan_names]
    if scans and supports_scans:
        lines.append("- PyMuPDF и Tesseract – поиск по сканам на русском и английском языках. "
                     "Важные числа и обозначения я сверю с оригиналом. "
                     f"Для этого добавлю {', '.join(scans)}.")
    return (BASIC,
            "Рекомендую установить недостающие инструменты для работы с файлами проекта.\n\n"
            + "\n".join(lines) + "\n\nЕсли эти возможности пока не нужны, установку можно отложить.")


def explain_offers(pending, where, parts, supports_scans, size_note, shared_reader):
    groups = {key: [k for k in pending if group_for(k) == key] for key in GROUPS}
    groups = {key: value for key, value in groups.items() if value}
    if not groups:
        return []
    if not where:
        raise ValueError("Укажите проверенное место установки через --where separate или --where existing")
    costs = sizes(parts, groups)
    # Give a single explanation if every size is unknown.
    any_estimate = any(k != "total" and " МБ" in value for k, value in costs.items())
    lines = ["### Что рекомендую установить дополнительно", INTRO]
    labels = {"basic": "основной комплект", "backup": "RapidOCR", "cad": "OmniCAD"}
    if groups.get("basic") == ["dxf"]:
        labels["basic"] = "ezdxf"
    for n, (group, keys) in enumerate(groups.items(), 1):
        title, body = describe(group, keys, supports_scans)
        if group == "backup" and shared_reader:
            body += (f" Для чтения страниц PDF я добавлю также {shared_reader} из основного комплекта. "
                     "Если выберете оба варианта, общие программы установлю один раз.")
        if group == "cad":
            location = "отдельную рабочую среду" if where == "separate" else "рабочую среду проекта"
            body += ("\n\nНавык и его файлы размещу в этой инженерной папке. "
                     f"Программу OmniCAD и необходимые ей пакеты установлю в {location}.")
            if "dxf" in pending:
                body += " Для работы OmniCAD понадобится и пакет `ezdxf`. Если выберете оба дополнения, я установлю этот пакет один раз."
        lines.extend([f"**{n}. {title}**", body])
        if any_estimate:
            lines.append(costs[group])
    if "cad" not in groups:
        lines.append(LOCATIONS[where])
    else:
        shared = "Остальные программы добавлю туда же. " if len(groups) > 1 else ""
        lines.append(shared + ("Если потребуется изменить уже установленные программы, сначала объясню последствия и согласую изменения с вами."
                               if where == "existing" else "Файлы приложения останутся без изменений."))
    names = [labels[g] for g in groups]
    if len(groups) > 1 and any_estimate:
        total = "**Все предложенные дополнения вместе.** " + costs["total"]
        if " МБ" in costs["total"]:
            total += " Общие компоненты учтены один раз. Итог округлён отдельно."
        lines.append(total)
    if size_note:
        lines.append(size_note)
    if any_estimate and "пока нет надёжной оценки" in costs["total"]:
        lines.append("Перед установкой я уточню недостающие сведения об объёме файлов и проверю свободное место на диске.")
    elif not any_estimate and not (size_note and "МБ" in size_note):
        lines.append("Объём загрузки и место на диске в МБ пока оценить не удалось. "
                     "Перед установкой я проверю объём загрузки и свободное место на диске.")
    lines.append("**Как поступить?**")
    if len(groups) > 1:
        reply = ("Напишите в чате «Установи всё, что рекомендуешь» или выберите нужное дополнение, "
                 "например «Установи только " + names[0] + "».")
    else:
        reply = f"Если хотите, напишите в чате «Установи {names[0]}»."
    reply += " Можно ответить «Напомни позже» или «Больше не предлагай " + names[-1] + "»."
    return lines + [reply]


def technical(status, details, compact):
    sections = ["### Технические подробности"]
    for title, category in (("Навыки Codex", SKILLS), ("Пакеты Python", PACKAGES),
                            ("Распознавание и независимая проверка", OTHER)):
        names = [k for k in category if k in status]
        if not names:
            continue
        if compact:
            rows = [f"**{title}**"]
            for state, label in STATES.items():
                subset = [category[k][0] for k in names if status[k] == state]
                if subset:
                    rows.append(f"- {label} – " + ", ".join(subset) + ".")
            sections.append("\n".join(rows))
            continue
        intro = {"Навыки Codex": "Навыки подсказывают Codex, как выполнять определённые задачи.",
                 "Пакеты Python": "Это готовые инструменты, которые я использую для обработки файлов и расчётов."}
        rows = [f"**{title}**" + ("\n\n" + intro[title] if title in intro else ""), "", "| Название | Для чего нужно | Результат |", "|---|---|---|"]
        for key in names:
            name, purpose = category[key]
            rows.append(f"| {name} | {purpose} | {STATES[status[key]]} |")
        sections.append("\n".join(rows))
    return sections + list(details)


def chat_report(args, now):
    """Render the same user message for stdout, the saved report and read-only use."""
    status = {"maintenance": "available"}
    observed = {}
    for state in STATES:
        for key in getattr(args, state) or []:
            if key in observed and observed[key] != state:
                raise ValueError("Уточните результат для " + key)
            observed[key] = state
    status.update(observed)
    if args.session and args.cad_key and args.session != args.cad_key:
        raise ValueError("Укажите один ключ сеанса")
    session = args.session or args.cad_key or now.isoformat()
    requested = expand(args.add or [])
    # Both commands use the same checks for a full message. A fragment without
    # --result is useful for previewing settings and individual groups only.
    if args.result is not None:
        if not args.result.strip():
            raise ValueError("Передайте краткий вывод в --result")
        accounted = set(observed).union(requested)
        if args.cad_key:
            accounted.add("cad")
        if not {"cad", "dxf"} <= accounted:
            raise ValueError("Укажите результаты проверки dxf и cad. Для непроверенных используйте --unknown.")
    skip = set(args.skip or ())
    if not args.check_only and status.get("dxf") == "missing" and "dxf" not in skip and "dxf" not in requested:
        requested.append("dxf")
    prefs = preferences() if (requested or args.cad_key or "cad" in status) and not args.check_only else {}
    for key in requested:
        status.setdefault(key, "missing")
    if args.cad_key and (args.result or "cad" in skip):
        status.setdefault("cad", "missing")
    # A component outside --add may be declined, unavailable or unverified.
    # Only rely on components already verified or included in this offer.
    def held(key):
        if key in prefs and prefs[key] != "*" and not session:
            raise ValueError("Укажите ключ сеанса для напоминания")
        return key in prefs and prefs[key] in ("*", session)

    pending = [] if args.check_only else [key for key in requested
                                         if status[key] == "missing" and key not in skip and not held(key)]
    ready = {k for k, v in status.items() if v in ("available", "tested", "builtin", "loaded")}
    for stack in SETS.values():
        if not set(stack).issubset(ready.union(pending)):
            # PyMuPDF can also be offered on its own for PDF work, without promising OCR.
            if stack == SETS["scans"] and set(requested).intersection(stack) == {"pymupdf"}:
                continue
            pending = [k for k in pending if k not in stack]
    # Follow the PDF input routes in reference-documents/scripts/ocr.py.
    shared_reader = ""
    if set(pending).intersection(SETS["backup"]):
        readers = (("pymupdf",), ("pdfium", "pillow"))
        if not any(set(r) <= ready for r in readers):
            route = next((r for r in readers if set(r) <= ready.union(pending)), None)
            if route:
                shared_reader = " и ".join(PACKAGES[k][0] for k in route if k in pending)
            else:
                pending = [k for k in pending if k not in SETS["backup"]]
    withheld = {k for k in requested if k not in pending and status[k] == "missing"}
    check_cad = args.cad_key or status.get("cad") == "missing"
    if (check_cad and not args.check_only and "cad" not in skip
            and "dxf" in ready.union(pending) and status.get("cad", "missing") == "missing"):
        action = reminder(argparse.Namespace(action="due", event="maintenance", key=session), now)
        if action in ("offer", "remind"):
            pending.append("cad")
            status["cad"] = "missing"
    sections = [TITLE]
    if args.result:
        sections.append(args.result.strip())
    sections.append(settings(args))
    if args.size and set(map(group_for, withheld)) & set(map(group_for, pending)):
        raise ValueError("Исключите недоступные, отложенные и отклонённые варианты из --add и заново оцените объёмы")
    supports_scans = set(SETS["scans"]).issubset(ready.union(pending))
    sections += explain_offers(pending, args.where, args.size, supports_scans, args.size_note, shared_reader)
    sections += technical(status, args.detail, args.repeat)
    return "\n\n".join(sections)


def skill_duplicates():
    """Read declaration names only. Never import code from an extra skill copy."""
    issues, names = [], {}
    base = ROOT / ".agents" / "skills"
    try:
        directories = local(base).iterdir()
        for i, folder in enumerate(directories):
            if i >= 500:
                issues.append("Сверено только 500 папок навыков")
                break
            try:
                if not local(folder).is_dir():
                    continue
                md = local(folder / "SKILL.md")
                if not md.is_file():
                    continue
                with md.open("rb") as f:
                    head = f.read(16384).decode("utf-8-sig", errors="replace")
                lines = head.splitlines()
                if not lines or lines[0].strip() != "---" or "---" not in lines[1:]:
                    issues.append(f"{tag(md)} – проверьте заголовок навыка")
                    continue
                field = re.search(r"""(?m)^name:\s*['"]?([a-zA-Z0-9_-]+)['"]?[ \t]*(?:#.*)?$""",
                                  "\n".join(lines[1:lines.index("---",1)]))
                if not field:
                    issues.append(f"{tag(md)} – имя навыка не установлено")
                    continue
                names.setdefault(field[1], []).append(tag(folder))
            except (ValueError, OSError) as exc:
                issues.append(f"{tag(folder)} – навык пропущен ({type(exc).__name__})")
    except (ValueError, OSError) as exc:
        issues.append(f"Неполная сверка навыков ({type(exc).__name__})")
    for name, folders in sorted(names.items()):
        if len(folders) > 1:
            issues.append(f"Повтор имени навыка {name} в папках " + ", ".join(sorted(folders)))
    return issues


def destination(base, value):
    path = Path(os.path.normpath(base / unquote(value)))
    if not path.is_relative_to(ROOT) or path.is_relative_to(ROOT/".git"):
        raise ValueError("внешний или служебный путь, не проверен")
    return local(path)


def audit(deep):
    notes, checked = skill_duplicates(), set()
    total = links = hashes = 0
    budget = 512 * 1024**2
    text_budget = 16 * 1024**2

    def inspect(p):
        nonlocal links, hashes, budget, text_budget
        if p in checked:
            return
        checked.add(p)
        size = p.stat().st_size
        if size > min(1024**2, text_budget):
            notes.append(f"{tag(p)} – пропущен по лимиту текста")
            return
        text_budget -= size
        raw = p.read_text(encoding="utf-8-sig")
        if not raw.strip():
            notes.append(f"{tag(p)} – пустой файл")
        body = re.sub(r"(?ms)^" + chr(96)*3 + ".*?^" + chr(96)*3, "", raw)
        for val in re.findall(r"\]\((<[^>]+>|[^)\s]+)\)", body):
            name = val.strip("<>").split("#")[0]
            if not name or re.match("https?://|mailto:", name, re.I):
                continue
            try:
                target = destination(p.parent, name)
                links += 1
                if not target.exists():
                    notes.append(f"{tag(p)} – проверьте ссылку на {tag(target)}")
            except (ValueError, OSError) as e:
                notes.append(f"{tag(p)} – ссылка не проверена ({type(e).__name__})")
        if not p.is_relative_to(LOG):
            return
        if "Выпуск начат" in body and "Выпуск завершён" not in body:
            notes.append(f"{tag(p)} – проверьте незавершённый выпуск")
        for line in body.splitlines():
            if not line.startswith("SHA256 "):
                continue
            m = re.fullmatch(r"SHA256 ([a-fA-F0-9]{64})  (.+)", line)
            if not m:
                notes.append(f"{tag(p)} – неверная строка SHA256")
                continue
            try:
                target = destination(p.parent, m[2])
                if target.stat().st_size > budget:
                    notes.append(f"{tag(target)} – хеш пропущен по лимиту")
                    continue
                h = hashlib.sha256()
                with target.open("rb") as f:
                    for chunk in iter(lambda:f.read(1024**2), b""):
                        budget -= len(chunk)
                        h.update(chunk)
                hashes += 1
                if h.hexdigest() != m[1].lower():
                    notes.append(f"{tag(target)} – не совпадает SHA-256 из {tag(p)}")
            except (OSError,ValueError) as e:
                notes.append(f"{tag(p)} – SHA-256 не проверен ({type(e).__name__})")

    for name in FILES + ["input", "work", "tmp", "logs", "output"]:
        try:
            p = local(ROOT/name)
            if name not in FILES:
                if not p.is_dir():
                    notes.append(name + " – отсутствует папка")
            elif not p.is_file():
                notes.append(name + " – отсутствует файл")
            elif p.suffix == ".md":
                inspect(p)
            elif name.endswith("openai.yaml"):
                if p.read_text(encoding="utf-8").split() != ["policy:", "allow_implicit_invocation:", "false"]:
                    notes.append("Проверьте политику явного вызова обслуживания")
        except (ValueError, OSError) as e:
            notes.append(f"{name} – недоступно ({type(e).__name__})")
    if deep:
        pending = [ROOT]
        while pending and total < LIMIT:
            base = pending.pop()
            try:
                for p in local(base).iterdir():
                    if total >= LIMIT:
                        break
                    total += 1
                    try:
                        if p.name == ".git":
                            continue
                        local(p)
                        if p.is_dir():
                            pending.append(p)
                        elif p.name == "AGENTS.md" and p.parent != ROOT:
                            notes.append(f"{tag(p)} – проверьте вложенные инструкции")
                        elif (p.suffix.lower() == ".md" and not p.is_relative_to(ROOT/"work"/"refs")
                              and (p.is_relative_to(ROOT/"work") or p.is_relative_to(LOG))
                              and not re.fullmatch(r"\d{8}_\d{4}_(аудит|проверка)(_\d+)?\.md", p.name)):
                            inspect(p)
                    except (OSError, ValueError) as e:
                        notes.append(f"{tag(p)} – пропущено ({type(e).__name__})")
            except (ValueError,OSError) as e:
                notes.append(f"{tag(base)} – неполный обход ({type(e).__name__})")
        if total >= LIMIT:
            notes.append("Достигнут лимит обхода, охват неполный")
    return notes, f"Объектов при расширенном обходе {total}, файлов Markdown {len(checked)}, ссылок {links}, хешей {hashes}."


def report(args, now):
    if args.structure_only:
        if args.result or args.add or args.skip or args.where or args.cad_key or args.detail or args.size or args.size_note or any(getattr(args, k) for k in STATES):
            raise ValueError("Для ответа в чате уберите --structure-only")
        message = ""
    else:
        if not args.result or not args.result.strip():
            raise ValueError("Для отчёта с сообщением укажите --result с кратким выводом и передайте результаты проверок по references/messages.md")
        message = chat_report(args, now)
    notes, coverage = audit(args.deep)
    mode = "аудит" if args.deep else "проверка"
    rows = [f"# Инженерная папка – технический отчёт ({mode})", "", now.isoformat(timespec="seconds"), "",
            "## Структура", "", coverage, "",
            "Проверены основные файлы, простые локальные ссылки и совпадения имён навыков в папках первого уровня. "
            "Расширенный режим дополнительно читает рабочие заметки и журналы. "
            "Лимиты – 10 000 объектов, 16 МиБ текста, 1 МиБ на запись, 512 МиБ на сверку файлов. "
            "Внешние пути, перенаправления и содержимое .git исключены.", ""]
    rows += ["- "+item for item in notes[:100]] or ["В пределах этой проверки замечаний нет."]
    if len(notes)>100:
        rows.append(f"Ещё замечаний {len(notes)-100}. Уточните охват.")
    rows += ["", "## Проверки агента, ограничения и следующие действия", ""]
    rows += ["- "+item for item in args.note] or ["Данные о среде и проверках агента не переданы."]
    body = "\n".join(rows) + "\n"
    if message:
        body = message + "\n\n---\n\n" + body
    prefix = now.strftime("%Y%m%d_%H%M_")+mode
    for i in range(1,10000):
        path = local(LOG / (prefix + ("" if i == 1 else f"_{i:02d}") + ".md"))
        try:
            with path.open("x", encoding="utf-8") as f:
                f.write(body)
        except FileExistsError:
            continue
        if path.read_text(encoding="utf-8") != body:
            raise OSError("Не удалось подтвердить отчёт")
        print(path)
        print(coverage, "Замечаний", len(notes))
        if message:
            print("Текст для чата целиком, включая таблицы и ссылку")
            print(message)
            print(f"\n[Подробный технический отчёт](<{path.as_posix()}>)")
        return
    raise FileExistsError("Имена отчётов заняты")


def add_chat_arguments(draft):
    draft.add_argument("--result", help="Проверенный вывод о готовности и ограничениях")
    draft.add_argument("--repeat", action="store_true", help="Краткий вариант для повторной проверки")
    draft.add_argument("--permissions", choices=PERMISSIONS, default="unknown")
    draft.add_argument("--add", nargs="+", action="extend", choices=[*OPTIONS, *SETS])
    draft.add_argument("--where", choices=LOCATIONS)
    draft.add_argument("--mode", choices=SWITCH, default="unknown", help="Подтверждённый режим приложения")
    draft.add_argument("--skip", nargs="+", action="extend", choices=("cad", "dxf"),
                       help="Недоступная сейчас установка. Сохранить результат проверки без предложения")
    draft.add_argument("--cad-key", help="Сеанс обслуживания, если нет проектной копии OmniCAD")
    draft.add_argument("--session", help="Ключ сеанса, если нет --cad-key")
    draft.add_argument("--check-only", action="store_true")
    draft.add_argument("--size", nargs=3, action="append", default=[],
                       metavar=("GROUPS", "DOWNLOAD", "DISK"), help="Группы через + и два объёма в байтах")
    draft.add_argument("--detail", action="append", default=[], help="Дополнение к технической части")
    for state, label in STATES.items():
        draft.add_argument("--" + state, nargs="+", action="extend", choices=COMPONENTS, help=label)
    draft.add_argument("--size-note", help="Основание частичной оценки объёма или объяснение неопределённости")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd",required=True)
    check = sub.add_parser("report")
    check.add_argument("--deep",action="store_true")
    check.add_argument("--note",action="append",default=[])
    draft = sub.add_parser("brief", help="Подготовить текст для чата без записи и установки")
    add_chat_arguments(draft)
    add_chat_arguments(check)
    check.add_argument("--structure-only", action="store_true", help="Только внутренняя проверка файлов без сообщения")
    response = sub.add_parser("choice", help="Только явное решение по пакетам и языковым файлам")
    response.add_argument("action", choices=("later", "stop", "reset"))
    response.add_argument("session")
    response.add_argument("items", nargs="+", choices=[*OPTIONS, *SETS])
    cad = sub.add_parser("cad")
    cad.add_argument("action",choices=("due","offered","later","stop","reset","installed"))
    cad.add_argument("event",choices=("cad","maintenance"))
    cad.add_argument("key",help="Идентификатор задачи или сеанса")
    args = parser.parse_args()
    now = datetime.now().astimezone()
    if args.cmd == "report":
        report(args, now)
    elif args.cmd == "brief":
        print(chat_report(args, now))
    elif args.cmd == "choice":
        choice(args)
    else:
        result = reminder(args, now)
        print(result)
        if args.action == "due" and result in ("offer", "remind"):
            if args.event == "maintenance":
                print("OmniCAD. " + INTRO)
            else:
                print("Напоминаю об OmniCAD. Я могу установить его за вас. Для настройки напишите в чате $scaffold-maintenance.")
            print(CAD_OFFER)
            print("Можно выбрать установку, попросить напомнить позже или больше не предлагать OmniCAD.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError) as e:
        print(f"{type(e).__name__}: {e}",file=sys.stderr)
        sys.exit(1)
