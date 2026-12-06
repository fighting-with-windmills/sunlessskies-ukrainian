# AGENTS.md

Цей файл читають усі агенти, які працюють у репозиторії. Він коротший за
`docs/harness/README.md`, але його правила обов'язкові.

## Що це за проєкт

Українська локалізація **Sunless Skies: Sovereign Edition**. Переклад лежить у
`translations/uk/*.jsonl`; англійське джерело — у `work/source/` (локально,
ніколи не комітиться). Патчер працює з копією гри in-place.

## Золоті правила

1. **Публічний репозиторій не містить англійського тексту гри.** У JSONL лише
   `key`, `hash`, `sig` і `uk`. Ніяких `en`, CSV з текстом гри або логів у git.
2. **Жива гра `D:\Games\SunlessSkies` — лише читання.** Патчити можна тільки
   тестову копію `D:\Games\SunlessSkies_t`. Ніколи не патчити живу гру.
3. **Не запускати гру, не чіпати сейви, не мігрувати старі сейви.**
4. **Не екстрагувати з патченої копії.** Джерело — чиста гра; інакше хеші
   знищуються.
5. **Не вигадувати канонічні назви.** Джерело істини — `docs/names.tsv` і
   `docs/glossary.tsv`. Нову назву агент лише пропонує в `work/inbox/`.
6. **Не перекладати службові поля** `SceneData`: `m_Name`, `Id`, `SceneName`,
   `WarpTo`. Лише `Label`, `Description`, `EntranceMessages`.
7. **Не комітити `work/`, `dist/`, `_uk_backup/`, `.venv/`, ігрові файли.**
8. **API-ключі — лише через environment variables.** Ніколи не вставляти їх у
   чат, код або коміт.
9. **Не перекладати логічні поля даних.** `Deck.Name` — ключ вибору подій
   (`EventRepository` порівнює з `"Always"`); `Event.Tag`, `Quality.Tag`
   (крім UI-заголовків), `Id`, `SceneName`, `WarpTo`, `m_Name` — теж ні.
   Нові винятки додаються лише в `core.DATA_LOGIC_PATHS` і покриваються
   тестом.

## Політика автономії

Джерело істини: `docs/harness/policy.json`. Поточні значення:

- `commit`: **allow** — можна комітити після зеленого `check --profile fast`;
- `tag`: **allow** — локальний тег можна створити через `harness release`;
- `push`: **allow** — можна пушити після зеленого гейту; force-push заборонено;
- `merge_to_main`: **allow** — можна зливати в `main` після зеленого гейту;
- `force_push`: **deny**;
- `edit_translations`: **ask** — масовий переклад не входить у роботу агента;
- `edit_canon`: **ask** — канон змінює людина;
- `run_patcher`: **dry-run-only** — лише `--dry-run`;
- `launch_game`: **deny**;
- `edit_saves`: **deny**.

**Версії:** перед кожним пушем піднімайте **patch** версію в
`docs/harness/policy.json` (`0.5.0` → `0.5.1`). `harness release --push`
відмовиться, якщо версія не піднята. Force-push заборонено.

Політика — це не пісочниця. OpenCode-права в `opencode.json` є додатковим
запобіжником, але справжнє обмеження — дисципліна агента і перевірки харнесу.
Якщо політика каже `ask`, а виконати дію без людини неможливо — зупиніться і
запитайте.

## Команди

```bash
python -m tools.harness doctor
python -m tools.harness context
python -m tools.harness check --profile fast
python -m tools.harness check --profile full
python -m tools.harness task new "..." --kind fix --scope tools/
python -m tools.harness task list
python -m tools.harness task close <id>
python -m tools.harness release --version 0.4.0
```

Runtime-перевірка:

```bash
python tools/coverage.py ingest
python tools/coverage.py open --check
python tools/coverage.py report
```

На Windows те саме через `harness.cmd <command>`.

## Робочий цикл

1. Прочитайте `docs/harness/README.md`, `docs/harness/policies.md` і
   `docs/names.tsv` (хоча б заголовки).
2. Візьміть задачу з `work/tasks/<id>/` або створіть нову.
3. Працюйте в окремому git worktree; не редагуйте чужі файли.
4. Після змін запустіть `python -m tools.harness check --profile fast`.
5. Заповніть `report.md`: що змінено, чому, які перевірки, які ризики.
6. Не комітьте `translations/uk` і не чіпайте канон без явного дозволу.

## Гейти

- **fast** — синтаксис Python, `validate_jsonl`, unit-тести. Без моделей і без
  гри.
- **full** — додає `verify` і `qa` (потрібен `work/source/`).
- **release** — додає `apply --dry-run`, порожній `work/runtime/open.tsv`,
  перевірку тега й чистого дерева.

`release` не запускає гру і не пише в ігрові файли.

## Переклад: короткі інваріанти

- UI-підписи, назви предметів, пункти меню — **з малої літери**; речення й
  діалоги — природний регістр.
- Капітанка Вітлок — жінка (`капітанка`), прізвище `Вітлок` не відмінюється.
- Прискіплива Інспекторка — жінка.
- Латинка лишається лише для дієгетичної латини/гасел (`HIC SVNT DRACONES`),
  брендів (`Sunless Skies`, `Failbetter`), кредитів, юридики й debug.
- Нові власні назви: агент пропонує транслітерацію, людина затверджує й
  оновлює `docs/names.tsv`.
- Плейсхолдери (`[qvd:...]`, `{0}`, `<i>`, `\n`) зберігати без змін.

## Звіт

Наприкінці роботи поверніть:

- ID задачі та статус;
- список змінених файлів;
- виконані команди й результат гейтів;
- відкриті ризики або питання;
- чи потрібне людське затвердження (канон, push, реліз).

Деталі: `docs/harness/README.md`, `docs/harness/policies.md`.
