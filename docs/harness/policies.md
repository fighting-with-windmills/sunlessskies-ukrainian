# Політики харнесу

## Джерело істини

`docs/harness/policy.json` — єдиний файл, який ви редагуєте, щоб змінити:

- поточну версію й схему тегів;
- чи може агент комітити, тегати, пушити;
- які шляхи йому доступні;
- які гейти обов'язкові;
- яку модель і скільки кроків використовує worker.

`opencode.json` — це **дзеркало** для runtime-прав OpenCode. Воно не замінює
політику, а лише робить частину правил зручнішою для виконання.

## Автономія

| Ключ | Значення | Що означає |
| --- | --- | --- |
| `commit` | `allow` | Агент може комітити у свою гілку після зеленого `fast` |
| `tag` | `allow` | Можна створити локальний тег через `harness release` |
| `push` | `allow` | Можна пушити після зеленого гейту; force-push заборонено |
| `merge_to_main` | `allow` | Можна зливати в `main` після зеленого гейту |
| `force_push` | `deny` | Ніколи |
| `edit_translations` | `ask` | Масовий переклад — не робота агента |
| `edit_canon` | `ask` | `names.tsv` / `glossary.tsv` змінює людина |
| `run_patcher` | `dry-run-only` | Лише `apply.py --dry-run` |
| `launch_game` | `deny` | Агент не запускає гру |
| `edit_saves` | `deny` | Агент не чіпає сейви |

Значення:

- `allow` — без підтвердження;
- `ask` — потрібне явне «так» від людини;
- `deny` — заборонено;
- `dry-run-only` — дозволено лише читання/симуляцію.

## Як змінити

1. Відредагуйте `docs/harness/policy.json`.
2. Запустіть:

   ```powershell
   python -m tools.harness policy check
   ```

3. Якщо змінили `commit` / `tag` / `push` — оновіть відповідні правила в
   `opencode.json`.
4. Закомітьте обидва файли разом.

Приклад: дозволити агенту пушити тег.

```json
"push": "allow"
```

І в `opencode.json`:

```json
{ "action": "shell", "resource": "git push*", "effect": "allow" }
```

Приклад: заборонити будь-які зміни перекладу агентом.

```json
"edit_translations": "deny"
```

І в `opencode.json`:

```json
{ "action": "edit", "resource": "translations/uk/**", "effect": "deny" }
```

## Версії й реліз

- Схема: **semver** (`MAJOR.MINOR.PATCH`), тег з префіксом `v`.
- Поточна версія живе в `policy.json` → `version`.
- `release.bump_before_push` задає мінімальний крок перед пушем; зараз
  **`minor`**. Тобто `0.4.0` → `0.5.0`, а не `0.4.1`.
- `CHANGELOG.md` описує зміни.
- Реліз:

  ```powershell
  python -m tools.harness release --version 0.5.0
  python -m tools.harness release --version 0.5.0 --apply --push
  ```

`release` спершу жене `check --profile release`, потім створює анотований тег.
Якщо тег уже існує — команда відмовиться; піднімайте версію, а не пересувайте
опублікований тег. Якщо `--push` увімкнено, харнес перевіряє, що версія
піднята щонайменше на `minor` відносно останнього тега.

## Межі примусу

Політика — це контракт, а не пісочниця:

- **OpenCode-права** блокують або питають для конкретних shell/edit-дій;
- **харнес** перевіряє стан репозиторію, теги й гейти;
- **merger/скрипти** можуть писати в `translations/uk` в обхід edit-права, тому
  дисципліна агента й рев'ю людини лишаються обов'язковими.

Якщо потрібна жорсткіша ізоляція — запускайте worker'а в окремому worktree з
окремим `opencode.json`, де `push` і `edit_translations` = `deny`.

## Рекомендовані значення

- Для звичайної роботи: `commit=allow`, `tag=allow`, `push=allow`.
- Для повністю ручного релізу: `tag=deny`, `push=deny`.
- Для експериментального агента: `edit_translations=deny`,
  `merge_to_main=deny`, `force_push=deny`.

Поточний файл — стартова точка; змінюйте його під свій рівень комфорту.
