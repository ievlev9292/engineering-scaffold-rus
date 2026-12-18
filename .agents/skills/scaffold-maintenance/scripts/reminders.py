"""Read existing reminder state or record an explicit decision in this project."""
from datetime import datetime, timedelta
import json
import tempfile
import argparse
import os
from pathlib import Path
import stat


ROOT = Path(__file__).resolve().parents[4]
LOG = ROOT / "logs"
STATE = LOG / "OMNICAD.json"
PREFS = LOG / "TOOLS.json"
OPTIONS = ['word', 'excel', 'pdf', 'create-pdf', 'arrays', 'plots', 'dxf', 'geometry', 'pymupdf', 'rapid', 'onnx', 'pillow', 'pdfium', 'rus', 'eng', 'models']
SETS = {"scans": ("pymupdf", "rus", "eng"), "backup": ("rapid", "onnx", "models")}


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


def read_decision(path):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError(f"Повтор ключа в {path.name}. Уточните решение по журналу.")
        return result

    if path.stat().st_size > 1024**2:
        raise ValueError("Слишком большой файл решений")
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def state():
    if not local(STATE).exists():
        return {}
    v = read_decision(STATE)
    if not isinstance(v, dict) or not isinstance(v.get("key"),str) or v.get("decision") not in {"later","stop","installed","offered","reset"}:
        raise ValueError("Проверьте запись OmniCAD")
    return v


def reminder(args, now):
    s = state()
    if s.get("decision") == "offered":
        # Old versions recorded a message, not an answer. Ignore its seen list and timeout.
        s = {}
    seen = s.get("seen", [])
    if not isinstance(seen, list) or any(not isinstance(k, str) for k in seen):
        raise ValueError("Проверьте ключи напоминаний")
    d = s.get("decision")
    if d == "later":
        # A lost second timer must never produce an early reminder.
        if (not seen or len(set(seen)) != len(seen) or seen[-1] != s["key"]
                or not all(k.strip() for k in seen) or not isinstance(s.get("time"), str)):
            raise ValueError("Проверьте историю отсрочек OmniCAD")
        recorded = datetime.fromisoformat(s["time"])
        deadline = s.get("next")
        if recorded.tzinfo is None or (len(seen) == 1 and deadline is not None):
            raise ValueError("Проверьте дату отсрочки OmniCAD")
        if len(seen) > 1 and (not isinstance(deadline, str) or
                              datetime.fromisoformat(deadline) != recorded + timedelta(days=7)):
            raise ValueError("Проверьте срок повторного напоминания OmniCAD")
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


def expand(keys):
    return list(dict.fromkeys(k for key in keys for k in SETS.get(key, (key,))))


def preferences():
    if not local(PREFS).exists():
        return {}
    prefs = read_decision(PREFS)
    if (not isinstance(prefs, dict) or any(k not in OPTIONS or not isinstance(v, str) or not v.strip() or not v.isprintable()
                                          for k, v in prefs.items())):
        raise ValueError("Проверьте запись о решениях по дополнениям")
    return prefs


def choice(args):
    """Store real answers only. '*' means stop, a session key suppresses a deferred item until the next visit."""
    if not args.session.strip() or args.session == "*" or len(args.session) > 128 or not args.session.isprintable():
        raise ValueError("Нужен короткий ключ сеанса без личных данных")
    prefs = preferences()
    for key in expand(args.items):
        if args.action == "reset":
            prefs.pop(key, None)
        elif args.action == "stop":
            prefs[key] = "*"
        else:
            if prefs.get(key) == "*":
                raise ValueError("Проверьте сеанс и предыдущее решение")
            prefs[key] = args.session
    save_decision(PREFS, prefs)
    if preferences() != prefs:
        raise ValueError("Не удалось подтвердить запись")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode")
    cad = modes.add_parser("cad")
    cad.add_argument("action", choices=["due", "later", "stop", "installed", "reset"])
    cad.add_argument("event", choices=["maintenance", "cad"])
    cad.add_argument("key")
    tools = modes.add_parser("choice")
    tools.add_argument("action", choices=["later", "stop", "reset"])
    tools.add_argument("session")
    tools.add_argument("items", choices=[*OPTIONS, *SETS], nargs="+")
    args = parser.parse_args()
    try:
        if args.mode == "cad":
            if not args.key.strip() or not args.key.isprintable() or len(args.key) > 128:
                raise ValueError("Нужен короткий ключ сеанса")
            print(reminder(args, datetime.now().astimezone()))
        else:
            if args.mode == "choice":
                choice(args)
            print(json.dumps(preferences(), ensure_ascii=False))
    except (OSError, ValueError, TypeError) as error:
        raise SystemExit(str(error)) from None
