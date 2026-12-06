# Харнес репозиторію

Харнес — це не окремий сервіс і не демон. Це набір команд і файлів, які
роблять роботу агентів відтворюваною:

- збирають **контекст із репозиторію**, а не з чату;
- створюють **пакети задач** (`work/tasks/<id>/`);
- женуть **уже наявні інструменти** як гейти;
- тримають **політики** (коміт, тег, push) в одному редагованому файлі.

Харнес не переписує `tools/core.py`, `extract.py`, `apply.py`, `verify.py` чи
`qa.py`. Він викликає їх у правильному порядку.

## Швидкий старт

```powershell
# з кореня репозиторію
.\.venv\Scripts\python.exe -m tools.harness doctor
.\.venv\Scripts\python.exe -m tools.harness context
.\.venv\Scripts\python.exe -m tools.harness check --profile fast
```

На Windows є обгортка:

```powershell
.\harness.cmd doctor
.\harness.cmd check --profile fast
```

## Команди

| Команда | Що робить |
| --- | --- |
| `doctor` | Перевіряє Python, git, policy, залежності, warming, тег, дерево |
| `status` | Пауза, версія, кількість перекладів, runtime-знахідки |
| `pause` / `resume` | Стоп/старт нових задач харнесу |
| `policy show` / `policy check` | Показати / провалідувати `policy.json` |
| `context` | Компактний дайджест репозиторію для агента |
| `task new/list/show/close` | Пакети задач |
| `check --profile fast/full/release` | Гейти |
| `release --version X` | Release-гейт і створення тега |
| `ledger tail` | Останні події |

Перед кожним `--push` підніміть **patch** версію (`0.5.0` → `0.5.1`).
`release.bump_before_push` у `policy.json` це перевіряє: пуш без підняття
версії відхиляється.

## Життєвий цикл задачі

1. Людина або агент створює пакет:

   ```powershell
   python -m tools.harness task new "coverage ingest" `
     --kind feature `
     --scope tools/coverage.py `
     --acceptance "python -m tools.harness check --profile fast"
   ```

2. У `work/tasks/<id>/` з'являються:
   - `task.json` — машинний пакет (мета, межі, приймальні команди);
   - `context.md` — згенерований бриф: політика, межі запису, стан репо;
   - `report.md` — шаблон звіту.

3. Агент працює в окремому git worktree, читає `context.md`, робить зміни.

4. Перед звітом: `python -m tools.harness check --profile fast`.

5. Агент заповнює `report.md` і повертає ID, список файлів, результат гейту.

6. Людина рев'ює diff, за потреби жене `--profile full`, комітить.

Пакети лежать у `work/` і **не комітяться** — там можуть бути шматки
англійського тексту.

## Гейти

| Профіль | Що запускає | Коли |
| --- | --- | --- |
| `fast` | `compileall`, `validate_jsonl`, unit-тести | після кожної зміни |
| `full` | `fast` + `verify` + `qa` (якщо є `work/source/`) | перед комітом перекладу |
| `release` | `full` + `apply --dry-run` + `runtime-open` + `version-tag` + `clean-tree` | перед тегом |

`fast` не звертається до моделей і не потребує гри. `full` потребує
`work/source/`; якщо його немає, крок позначається `SKIP`, а не падає.
`release` ніколи не пише в гру: патчер запускається лише з `--dry-run`.

## Пауза й витрати

```powershell
python -m tools.harness pause --reason "місячний ліміт"
python -m tools.harness resume
```

`pause` створює `work/harness/PAUSED`; `check --profile full/release` і
майбутні runner'и відмовляються стартувати. `check --profile fast` лишається
доступним — він не витрачає токени.

Пауза харнесу **не зупиняє поточний хід** OpenCode. Щоб зупинити модель:

- `Esc` — перервати поточну сесію;
- `Ctrl+D` у composer — перервати субагента;
- перевірити, що `warming` вимкнений у `opencode.json`;
- не створювати automations, які викликають модель.

Детерміновані automations (`type: "shell"` або `"code"`) токенів не витрачають.

## Контекст без переказу чату

Агент не отримує всю історію. Він отримує:

- `AGENTS.md` — інваріанти;
- `docs/harness/policies.md` — політика;
- `context.md` задачі — згенерований бриф;
- `docs/names.tsv` / `docs/glossary.tsv` — канон.

Будь-який новий агент може відтворити стан командою `harness context`. Якщо
факт потрібен для роботи — він має бути у файлі, а не в промпті.

## Runtime probe і coverage

Probe: `probe/` — Doorstop-завантажувач + standalone Harmony для TMP/UGUI.
Він логує рядки, які гра віддає на рендер, якщо латинських літер більше, ніж
кириличних. BepInEx не використовується: у цьому білді `mscorlib` обрізаний і
його прелоадер падає на `Module.GetPEKind`.

```powershell
.\probe\build.ps1 -Install   # Doorstop + ProbeLoader у D:\Games\SunlessSkies_t
```

Після запуску **патченої** тестової копії логи з'являються в
`D:\Games\SunlessSkies_t\probe\logs\session-*.jsonl`, а діагностика — у
`D:\Games\SunlessSkies_t\probe\loader.log`.

```powershell
python tools/coverage.py ingest          # session-*.jsonl -> found.jsonl
python tools/coverage.py open --check    # -> work/runtime/open.tsv
python tools/coverage.py report          # що саме знайдено
```

Статуси:

- `patch-miss` — ключ є, переклад є, але в грі англійською (баг патчера);
- `keyed-empty` — ключ є, перекладу немає;
- `unknown` — рядка немає в корпусі (новий текст);
- `regressed` — раніше закритий, знову з'явився в новішому build.

```powershell
python tools/coverage.py whitelist --pattern "HIC SVNT DRACONES" --reason "diegetic Latin"
python tools/coverage.py close --hash <hash> --build <build> --note "fixed"
```

`release` падає, якщо `open.tsv` не порожній. OCR — наступний backstop для
тексту в текстурах; він писатиме в той самий `found.jsonl`.

## Захищені поля даних

`tools/core.py` має `DATA_LOGIC_PATHS` — поля, які гра використовує як
ідентифікатори, а не як текст. Їх **не можна** перекладати:

- `("Deck", "Name")` — `EventRepository` порівнює `Deck.Name == "Always"`,
  тому переклад ламає всі autofire-події цієї колоди.

Нові винятки додавайте тільки туди й супроводжуйте тестом у
`tests/test_core_logic.py`.

Деталі: `probe/README.md` і `docs/harness/policies.md`.

## CI

`.github/workflows/build-installer.yml` додатково запускає:

```powershell
python -m tools.harness policy check
python -m unittest discover -s tests -v
```

Реліз створюється тегом `v*`, як і раніше.

## Troubleshooting

- **`UnityPy is not importable`** — активуйте `.venv` і виконайте
  `pip install -r requirements.txt`.
- **`SKIP: work/source is absent`** — це нормально для свіжого клону; `full`
  перевіряє лише те, що є.
- **`clean-tree` падає** — закомітьте або застосуйте зміни; реліз не робиться з
  брудного дерева.
- **`version-tag` падає** — тег уже вказує на інший коміт; підніміть версію в
  `docs/harness/policy.json`, а не пересувайте опублікований тег.
- **`policy check` падає** — перевірте `schema`, `version`, `autonomy` і
  `gates` у `docs/harness/policy.json`.
