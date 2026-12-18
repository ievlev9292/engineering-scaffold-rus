"""Read-only scaffold, local link and release integrity checks."""
import hashlib
import re
from urllib.parse import unquote
import argparse
import os
from pathlib import Path
import stat


ROOT = Path(__file__).resolve().parents[4]
LOG = ROOT / "logs"
SKILL = ".agents/skills/scaffold-maintenance"
REF = ".agents/skills/reference-documents"
LIMIT = 10000
SAMPLE_HASH = "17b52d617e2f278346fd227b23077fcef826bc3add40a6e7a9e5912a43f2e4a7"
FILES = ["AGENTS.md", "PREFERENCES.md", "README.md", "templates/TASK.md", "templates/RELEASE.md",
         SKILL+"/SKILL.md", SKILL+"/checks.md", SKILL+"/agents/openai.yaml", SKILL+"/scripts/check.py",
         SKILL+"/scripts/audit.py", SKILL+"/scripts/reminders.py", SKILL+"/report-template.md",
         SKILL+"/references/omnicad.md", SKILL+"/references/setup.md",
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
                if tag(folder) in {SKILL, REF} and field[1] != folder.name:
                    issues.append(f"{tag(md)} – проверьте имя навыка, ожидается {folder.name}")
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
        prose = re.sub(r"`[^`\n]*`", "", body)
        for val in re.findall(r"\]\((<[^>\n]+>|(?:[^()\s]|\([^()\s]*\))+)\)", prose):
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
        lines = body.splitlines()
        marks = [line.strip() for line in lines if line.strip() in ("Выпуск начат", "Выпуск завершён")]
        if marks and (marks[-1] == "Выпуск начат" or marks.count("Выпуск начат") > marks.count("Выпуск завершён")):
            notes.append(f"{tag(p)} – проверьте незавершённый выпуск")
        for line in lines:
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
            elif p.suffix == ".pdf":
                if p.stat().st_size > 1024**2 or hashlib.sha256(p.read_bytes()).hexdigest() != SAMPLE_HASH:
                    notes.append(f"{name} – изменена контрольная страница распознавания")
            elif p.suffix == ".py" and not p.stat().st_size:
                notes.append(f"{name} – пустой сценарий")
            elif name.endswith("openai.yaml"):
                if p.read_text(encoding="utf-8-sig").split() != ["policy:", "allow_implicit_invocation:", "false"]:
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
                        if p.name.casefold() == ".git":
                            continue
                        local(p)
                        if p.is_dir():
                            pending.append(p)
                        elif p.name.casefold() in {"agents.md", "agents.override.md"} and p != ROOT / "AGENTS.md":
                            notes.append(f"{tag(p)} – проверьте вложенные инструкции")
                        elif (p.name.casefold() == "skill.md" and p.is_relative_to(ROOT/".agents"/"skills")
                              and p.parent.parent != ROOT/".agents"/"skills"):
                            notes.append(f"{tag(p)} – проверьте вложенную копию навыка")
                        elif (p.suffix.lower() == ".md" and not p.is_relative_to(ROOT/"work"/"refs")
                              and (p.is_relative_to(ROOT/"work") or p.is_relative_to(LOG))):
                            inspect(p)
                    except (OSError, ValueError) as e:
                        notes.append(f"{tag(p)} – пропущено ({type(e).__name__})")
            except (ValueError,OSError) as e:
                notes.append(f"{tag(base)} – неполный обход ({type(e).__name__})")
        if total >= LIMIT:
            notes.append("Достигнут лимит обхода, охват неполный")
    return notes, f"Объектов при расширенном обходе {total}, файлов Markdown {len(checked)}, ссылок {links}, хешей {hashes}."


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deep", action="store_true")
    findings, coverage = audit(parser.parse_args().deep)
    print(coverage)
    for finding in findings[:100]:
        print(finding)
    if len(findings) > 100:
        print("Осталось замечаний", len(findings) - 100)
    raise SystemExit(2 if findings else 0)
