---
name: scaffold-maintenance
description: "Only on explicit $scaffold-maintenance. Run the complete first visit now. Welcome, inspect, recommend, get independent review and deliver the Russian report. Install only by consent."
---

## Welcome first

Read this file alone as UTF-8. Start the FINAL chat reply with the four paragraphs below even if every check fails. If unreadable, welcome the user in Russian. Explain the two desktop modes and recommend Codex for project files. If ChatGPT is in the upper left, select Codex there, open the same folder and send `$scaffold-maintenance` in a new chat. If already in Codex, no switch or repeat. Always suggest a specific next message in THIS chat. If interrupted, suggest Sol High if available, then ask in this chat to finish the checks and show the full report with recommendations.

**Добро пожаловать в инженерную папку!**

ChatGPT и Codex — два режима одного настольного приложения. Для работы с файлами проекта рекомендую **Codex**.

Если в левом верхнем углу окна написано **ChatGPT**, нажмите на это название и выберите **Codex**. Откройте ту же папку как проект и в новом чате отправьте `$scaffold-maintenance`.

Если уже выбран **Codex**, переключаться и повторять команду не нужно.

## Next step in this chat

If progress messages are available, send this short welcome immediately, before tool checks. Keep the full welcome in the final reply too.

Добро пожаловать! Для работы с файлами рекомендую Codex. Переключатель ChatGPT и Codex находится в левом верхнем углу. Сейчас проверю папку. Если проверка прервётся, напишите в этом чате «Заверши проверку и покажи полный отчёт с рекомендациями».

For every incomplete reply, including a follow-up, give the four paragraphs and this line. If access is missing, first name the one thing needed to restore it. Continue all feasible work yourself.

**Следующий шаг.** Если вы уже в Codex, рекомендую выбрать рядом с полем сообщения модель **Sol** и уровень рассуждений **«Высокий» (High)**, если они доступны. Затем напишите в этом чате «Заверши проверку и покажи полный отчёт с рекомендациями».

In a completed report put **Следующий шаг.** in the opening summary. Give a concrete message for this chat based on the results. Never ask to repeat work already done.

## Finish the job in this turn

Return the full user message yourself, even if another agent will relay it. A link or a status update alone fails the task. On resumption use the current draft and evidence.

1. Call load_workspace_dependencies({}) for the bundle Python path. Get CODEX_THREAD_ID from the shell. If nonempty, call read_thread({threadId: its actual value, includeTurns:false, includeOutputs:false}). Check returned folder and summary. Find the host Python even if PATH is empty. Check visible skill and reviewer names. Never infer the UI mode.
2. Use the trusted host Python, or the bundle if that is the only permitted Python. Run from the project root above .agents. Use actual values. Keep recommendations for a normal visit. Consent is needed to install. Add --only only for an explicit check without offers. With two environments include both paths. If only one, replace --also and its path with --single "reason".

```text
<Python> -I -B -X utf8 .agents/skills/scaffold-maintenance/scripts/report.py draft visit --also "<other Python>" --app "bundle, chat, summary results in Russian" --skills "names separated by commas"
```

3. In the resulting tmp/RUN folder, view scan.png and read draft.md and probe files. Complete [checks](checks.md) in small parts, investigate gaps, check download sizes, disk space and permissions. Correct the draft in Russian. Report honest limits when a measurement is unavailable. Use the same script with `ready RUN --visual "scan findings" --notes "diagnostics and sources"`.
4. From list_agent_models choose the named Terra or Luna at High. Use spawn_agent with fork_turns=none and the printed request, then wait. If all slots are busy, wait briefly and retry when a slot opens.
5. **BLOCKED means continue here.** If the reviewer skipped a file or scan, give the path and ask it to finish. For findings, investigate, correct and rerun `ready RUN`. Use followup_task on the same reviewer and wait for its decision on the exact draft. Repeat for remaining issues. If unavailable, try the other reviewer with the open findings.
6. After real PASS run `save RUN Terra SHA256` with the actual reviewer and hash. Copy its entire output verbatim to the final reply including recommendations and link. Make all edits before review. If cut off, read the saved file up to the divider in parts.

No Python, no writes or helper unavailable? First check README link targets, nested input documents, both registers and logs separately. Use [the same report form](report-template.md) and the manual route in checks.md. Finish and review it in memory. If review is genuinely unavailable see the last section of checks.md. Always give the welcome, Sol High and permission guidance. No installation.
