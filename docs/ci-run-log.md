# Журнал запусков CI VISION AI

Правило: каждый запуск фиксируется здесь (id, попытка, итог, причина).
Лимиты автоматики (2026-12-14): auto-rerun — ≤3 попыток на ран;
scheduled-retry — ≤3 автодиспатча в сутки, 2 окна/сутки; ежедневный cron CI — 1/сутки.
Эксперименты с другими пулами раннеров — не более 2 подряд, затем остановка до лучших окон.

| # | Ран (id) | Попытка | Пул | Итог | Время (UTC) | Причина / заметки |
|---|---|---|---|---|---|---|
| 1 | 49294919554 | 1 | macos-26 | failure | 13:16–13:31 | Linux ✓1m3s; macOS cancelled 15m01, 0 шагов — «not acquired by Runner» |
| 2 | 49294919554 | 2 | macos-26 | failure | 13:36–13:51 | Linux ✓; macOS cancelled 15m01 (тот же дефицит) |
| 3 | 49303617074 | 1 | macos-26 | failure | 14:01–14:16 | Этап 2: Linux ✓55s (72/72); macOS cancelled 15m01 |
| 4 | 49303617074 | 2 | macos-26 | failure | 14:26–14:41 | auto-rerun #1; macOS cancelled 15m01 |
| 5 | 49303617074 | 3 | macos-26 | failure | 14:51–15:06 | auto-rerun #2; macOS cancelled 15m01; попытки рана исчерпаны |
| 6 | 49317507094 | 1 | macos-15 | failure | 15:07–15:22 | перенос пула + Xcode 26; Linux ✓; macOS cancelled 15m01 |
| 7 | 49321342315 | 1 | macos-15 | failure | 15:25–15:40 | cron-workflow в репо; macOS cancelled 15m01 |
| 8 | 49317507094 | 2 | macos-15 | failure | 15:40–15:55 | auto-rerun; macOS cancelled 15m00 |
| 9 | 49317507094 | 3 | macos-15 | failure | 16:05 | auto-rerun; macOS cancelled; попытки исчерпаны |
| 10 | 49321342315 | 2 | macos-15 | failure | 15:50–16:05 | macOS cancelled 15m01 |
| 11 | 49321342315 | 3 | macos-15 | failure | 16:00–16:20 | macOS cancelled; попытки исчерпаны; после — auto-rerun skipped (кап) |

**Сводка:** 11 попыток, 0 выполненных macOS-сборок (все отказы — инфраструктура GitHub, 0 шагов),
Linux-джобы зелёные в каждом ране. Худшие потери: macos-26 ×5, macos-15 ×6.

| Правило лимита | Значение |
|---|---|
| auto-rerun на ран | ≤3 попыток (run_attempt < 3) |
| scheduled-retry | 2 окна/сутки (03:23, 11:23 UTC), ≤3 диспатча/сутки, только «lost-runner» отказы |
| ежедневный cron CI | 1/сутки (04:17 UTC) |
| смена пула (эксперимент) | ≤2 подряд (intel → xcode-27), затем стоп до лучшего окна |

## Следующие запуски (заполнять по факту)

| # | Ран (id) | Попытка | Пул | Итог | Время (UTC) | Причина / заметки |
|---|---|---|---|---|---|---|
| 12 | 49344593023 | 1 (Intel) | macos-15-intel | failure | 17:12–17:27 | первый Intel-эксперимент; Linux ✓56s (75/75); macOS 15m1s, 0 шагов — не получен раннер |
| 13 | 49343860170 | schedule | — | failure (скрипт) | 17:08 | scheduled-retry упал: `Unknown JSON field: runAttempt` → заменено на `attempt`; CI не диспатчен |
