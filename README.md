# Sunless Skies: Sovereign Edition — українська локалізація

<p align="center">
  <img src="https://upload.wikimedia.org/wikipedia/en/4/48/Sunless_skies_art.jpg" alt="Sunless Skies" width="460"><br>
  <sub>Обкладинка з вікіпедії. Використовується лише для ідентифікації гри.</sub>
</p>

![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Ffighting-with-windmills%2Fsunlessskies-ukrainian%2Fmain%2Fdocs%2Fstatus.json)
![Language](https://img.shields.io/badge/language-Ukrainian-blue)

Інсталятор і конвеєр перекладу для **Sunless Skies: Sovereign Edition**
(Unity 2019.4.2f1). Патчер змінює файли вашої власної копії гри, зберігає
резервну копію та вміє повернути англійську версію.

Репозиторій не містить файлів гри чи англійських текстів. Публікуються лише
інструменти, український переклад (ключі + хеші + підписи) та інсталятор.

## Для гравця

1. Розпакуйте архів з інсталятором **повністю**.
2. Закрийте гру.
3. Запустіть `install.cmd`.
4. Погодьтеся на UAC, якщо Windows його попросить.

Python або .NET встановлювати не потрібно: усе необхідне вже в архіві.

```bat
install.cmd                          :: знайти гру автоматично
install.cmd --game-dir "D:\Games\Sunless Skies"
install.cmd --check                  :: перевірка без запису
restore.cmd                          :: повернути англійську версію
restore.cmd --remove-backup          :: видалити резервну копію
```

Гра автоматично шукається в Epic Games Store, Steam і GOG. Резервна копія
лежить у теці гри: `_uk_backup/`.

## Що саме змінюється

* Вміст дев'яти `TextAsset` у `Sunless Skies_Data/resources.assets`:
  `areas`, `bargains`, `domiciles`, `events`, `exchanges`, `personas`,
  `prospects`, `qualities`, `settings`.
* Статичні UI-рядки в `resources.assets`: підписи `TextMeshProUGUI`,
  `TextMeshPro` і `Text`, підказки-туторіали, заголовки груп якостей,
  дієслова взаємодії (`DiscoveryBehaviour.InteractVerb`), екран складності
  та назви кораблів із `Configuration` (`ui` у перекладі).
* Рядки, які гра збирає в коді (`code` у перекладі), — у
  `Sunless Skies_Data/Managed/Assembly-CSharp.dll`. Це, зокрема, все головне
  меню, пауза, налаштування, діалоги підтвердження. Переклад вписується в
  рядковий heap збірки, а посилання з IL переспрямовуються; BepInEx чи інший
  runtime-хук не потрібен. Оригінальні рядки залишаються в heap, тому
  незмінені місця працюють як раніше.
* Текст сцен `level*` (описи, підписи картки, порти, `InteractVerb`) — у
  файлах `level*`; назви регіонів у `RegionData` — у `resources.assets`.
* Повідомлення прибуття до зон (`NodeZone.MessageReplacement`) у файлах
  `level*` — саме ті рядки, що з'являються, коли локомотив в'їжджає в зону.
* Дані мапи у `SceneData` (`resources.assets`): підписи лендмарків, їхні
  описи та кілька вступних повідомлень, які гра малює на карті.
* Вступне відео `video/opening.m4v` — замінює кадри з журналом Вітлок у
  `resources.resource`; `apply.py` робить це автоматично після локалізації,
  якщо файл існує (`--no-video` вимикає). Розмір нового файлу визначається
  автоматично: якщо він уміщається в оригінальний слот, дані перезаписуються
  на місці, інакше дописуються в кінець `resources.resource`; `m_Offset` і
  `m_Size` оновлюються, а після запису виконується повторна перевірка
  метаданих і байтів відео.
* Таблиці fallback-шрифтів TextMeshPro. Основні `Vollkorn-*` уже мають
  кирилицю; декоративним шрифтам додається посилання на відповідний
  `Vollkorn`, а `TMP_Settings` — на `Vollkorn-Regular SDF`. Атласи й `.resS`
  не перегенеровуються.

Нічого не завантажується з інтернету під час встановлення. Патч ніколи не
застосовується до файлу, який не збігається з резервною копією (доки не
передано `--force`).

## Для розробника

Потрібен Python 3.12 для інструментів розробки (гравцям — ні):

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

### Харнес для агентів і перевірок

У репозиторії є харнес: пакети задач, гейти, політики й контекст, який
відтворюється з файлів, а не з чату.

```bash
python -m tools.harness doctor
python -m tools.harness check --profile fast
python -m tools.harness task new "installer: warn on unsupported build" --kind fix
```

* `docs/harness/README.md` — як користуватись;
* `docs/harness/policy.json` — хто що може (коміт, тег, push) і яка версія;
* `AGENTS.md` — інваріанти для агентів;
* `harness.cmd` — та сама команда для Windows;
* `probe/` — dev-only BepInEx-плагін, що ловить англійський текст у грі;
* `tools/coverage.py` — перетворює логи probe у `work/runtime/open.tsv`.

`check --profile fast` не звертається до моделей і не потребує гри; `full`
додає `verify`/`qa`, `release` — `apply --dry-run` і перевірки тега.

### 1. Витягнути тексти з гри

```bash
.venv\Scripts\python tools\extract.py --game-dir "D:\Games\Sunless Skies"
```

Результат:

* `work/source/*.jsonl` — англійське джерело (не комітиться), включно з
  `ui.jsonl` (статичні підписи) і `code.jsonl` (рядки з `Assembly-CSharp.dll`);
* `work/translate/*.csv` — таблиці для перекладача (не комітяться);
* `--skeleton-dir translations/uk` — оновлює заготовки; уже заповнені `uk`
  зберігаються, якщо `key` і `hash` не змінилися.

Витяг треба робити з **чистої** копії гри: якщо файли вже пропатчені,
`extract.py` відмовиться працювати, щоб не записати український текст як
англійське джерело.

Поточний обсяг: **53 771** ключ, з них 46 345 — дев'ять баз, 203 —
asset-повідомлення (`NodeZone`, `Scout`, `AmbientMessageSObj`), 790 — статичні
підписи UI, 1 821 — текст сцен `level*` (разом із повідомленнями прибуття),
1 491 — дані мапи (`SceneData`), 3 121 — рядки коду. Ключ має вигляд `база:шлях.до.поля`,
наприклад `areas:Area#109048.Name`; повний шлях потрібен, бо вбудовані об'єкти
повторюються в багатьох подіях. Для UI ключ має вигляд
`ui:TextMeshProUGUI#45097.m_text`, для коду — `code:<sha256 від тексту>`.
Ключ коду прив'язаний до самого рядка, тому переживає оновлення гри; поле
`ctx` показує клас і метод, де рядок використовується.

### 2. Перекласти

Єдине джерело істини — `translations/uk/*.jsonl`. Формат і правила описані в
[`translations/uk/README.md`](translations/uk/README.md), стиль — у
[`docs/style-guide.md`](docs/style-guide.md), терміни — у
[`docs/glossary.tsv`](docs/glossary.tsv). Перекладач заповнює лише поле `uk`;
`key`, `hash` і `sig` генеруються автоматично.

Для великих обсягів є пакетний перекладач через OpenCode Go API:

```bash
# скільки залишилось і скільки коштуватиме повний прохід
.venv\Scripts\python tools\translate_batch.py --all --dry-run

# перекласти одну базу (ключ API — у змінній OPENCODE_API_KEY)
.venv\Scripts\python tools\translate_batch.py --db code --model claude-haiku-5-5
.venv\Scripts\python tools\translate_batch.py --db events --model kimi-k3.1-pro --limit-words 20000
```

Скрипт дедуплікує однакові рядки, додає глосарій і правила стилю, перевіряє
кожну відповідь (`verify`-логіка), ретраїть невалідні рядки, пише результат
після кожної партії (можна перервати й продовжити) і веде лог витрат у
`work/translate/usage.jsonl`.

Сліпий тест моделей на власному матеріалі:

```bash
.venv\Scripts\python tools\eval_models.py --models claude-haiku-5-5,gpt-6-luna,kimi-k3.1-pro,deepseek-v4.1-flash
```

Результат — `work/eval/blind.md` (оцінювати, не підглядаючи в `mapping.json`).

Експериментальний переклад іншою моделлю — в окремій теці, без зміни канону:

```bash
.venv\Scripts\python tools\alt_translations.py init --dir work\alt\gemini-4-argon --db events
.venv\Scripts\python tools\translate_batch.py --db events --model gemini-4-argon --translations work\alt\gemini-4-argon --limit-words 30000
.venv\Scripts\python tools\compare_translations.py --alt work\alt\gemini-4-argon --db events
```

Звіт: `work\alt\gemini-4-argon\comparison.md`. Деталі — [`docs/alt-translation.md`](docs/alt-translation.md).

Публічний JSONL **не містить англійського тексту**: лише ключ, SHA-256
джерела та підпис (теги, плейсхолдери, структура JSON). Це дозволяє
перевіряти застарілість і збереження розмітки, не розповсюджуючи тексти гри.

### 3. Перевірити

```bash
.venv\Scripts\python tools\verify.py --source-dir work\source --translations translations\uk
```

Перевіряються JSON, збіг `hash`, теги `<i>/<b>`, плейсхолдери `[qvd:…]`,
`[dir:…]`, `[COMPLETE]`, `[ALWAYS]`, переноси рядків і структура JSON-полів.
Порожній `uk` дозволений — такий рядок просто не застосується.

Додатково — консистентність корпусу:

```bash
.venv\Scripts\python tools\qa.py
```

`qa.py` ловить однаковий англійський рядок із різними перекладами, порушення
глосарію, кальки/русизми зі списку, переклад технічних ідентифікаторів у
`code.jsonl` і занадто довгі UI-підписи. Попередження не блокують патч, але
їх варто розібрати.

### 4. Застосувати локально

```bash
.venv\Scripts\python tools\apply.py --game-dir "D:\Games\Sunless Skies" --dry-run
.venv\Scripts\python tools\apply.py --game-dir "D:\Games\Sunless Skies"
.venv\Scripts\python tools\restore.py --game-dir "D:\Games\Sunless Skies"
```

Не тестуйте патч на робочій копії гри: використовуйте окрему теку.

## Структура

| Шлях | Призначення |
| :--- | :--- |
| `skies_tool.py` | Бінарний серіалізатор/десеріалізатор баз Failbetter Games |
| `tools/core.py` | Спільна логіка: ключі, підписи, валідація, патч, бекап, шрифти |
| `tools/managed.py` | Патч рядків `Assembly-CSharp.dll` (heap `#US` + IL-токени) |
| `tools/extract.py` | Витяг JSONL/CSV із `resources.assets` |
| `tools/verify.py` | Перевірка перекладу проти джерела |
| `tools/validate_jsonl.py` | Перевірка JSONL у CI без PowerShell `ConvertFrom-Json` |
| `tools/apply.py` | Патч із резервною копією та звітом |
| `tools/video.py` | Заміна вступного відео у `resources.resource` |
| `tools/translate_batch.py` | Пакетний переклад через OpenCode Go API + лог витрат |
| `tools/eval_models.py` | Сліпий тест моделей на власній вибірці |
| `tools/alt_translations.py` | Окрема тека перекладу для експериментів з моделлю |
| `tools/compare_translations.py` | Порівняння канону й альтернативного перекладу |
| `tools/qa.py` | Консистентність: дублікати, глосарій, кальки, довжини |
| `tools/scenedata.py` | Підписи й описи мапи (`SceneData`) у `resources.assets` |
| `docs/style-guide.md` | Регістри, лексика, типографіка, чекліст |
| `docs/glossary.tsv` | Машиночитний глосарій (ен → ук + заборонені варіанти) |
| `docs/names.tsv` | Канонічні форми власних назв (топоніми, крамниці, кораблі) |
| `tools/restore.py` | Відкат |
| `installer/` | Консольний інсталятор, автопошук гри, відкат |
| `translations/uk/` | Переклад (JSONL) |
| `build/build-installer.ps1` | Збірка ZIP із вбудованим Python 3.12.10 |
| `.github/workflows/build-installer.yml` | CI: перевірка, збірка, реліз на теги `v*` |
| `docs/analysis.md` | Технічний аналіз формату, шрифтів і рішень |

## Збірка інсталятора

```powershell
.\build\build-installer.ps1 -Version v0.3.2
```

Скрипт завантажує embeddable Python 3.12.10, ставить у нього зафіксовані
залежності з `installer/requirements.lock.txt`, копіює `app/`, переклад і
створює `dist/SunlessSkiesUkrainian-<version>.zip` разом із `.sha256`.

CI (`.github/workflows/build-installer.yml`) робить те саме на
`windows-latest`, перевіряє архів і публікує GitHub Release для тегів `v*`.
Архів не містить `*.assets`, `*.bytes`, `Assembly-CSharp.dll` чи інших файлів
гри.

## Поточний стан

- [x] Реверс-інжиніринг `BinarySerializer`, побайтова тотожність усіх 9 баз.
- [x] Стабільні ключі, валідація розмітки, бекап/відкат, ідемпотентний патч.
- [x] Кириличні fallback-шрифти для 12 TMP-шрифтів і `TMP_Settings`.
- [x] Консольний інсталятор із вбудованим Python; перевірено на копії гри.
- [x] Smoke-переклад (245 рядків) застосовано до тестової копії.
- [x] Статичні UI-рядки, підказки-туторіали, заголовки груп, дієслова взаємодії
      та назви кораблів (790 рядків) витягуються й патчаться.
- [x] Текст сцен `level*` (1 821 рядок, разом із повідомленнями прибуття)
      витягується й патчиться.
- [x] Дані мапи `SceneData` (1 491 рядок: підписи, описи, вступні
      повідомлення) витягуються й патчаться в `resources.assets`.
- [x] Рядки з коду (3 121) витягуються з `Assembly-CSharp.dll`; 1 752
      перекладено (включно з 574 назвами кораблів ПЇВ/ННП), решта —
      технічні ідентифікатори.
- [x] Статичні підписи UI: 789 з 790 (одне службове поле).
- [x] Усі 9 баз перекладено: `events` 38 154/38 691 (решта — чисті
      плейсхолдери `[qvd:…]`), `qualities` 5 646/5 646, малі бази — повністю;
      `assets` 203/203. Разом **51 864 з 53 771 ключа (96,5%)**; `scenes`
      1 821/1 821 і `scenedata` 1 491/1 491.
- [x] Перевірено в запущеній грі: меню, екран події та тексти рендеряться
      українською, гра стабільна.
- [x] Пакетний конвеєр (`translate_batch.py`), чанковий переклад великих JSON
      (`translate_json.py`), QA (`qa.py`), сліпий тест моделей
      (`docs/model-eval.md`); обрано GPT-6 Luna.
- [ ] Стилістична вичитка: узгодження роду в рядках із `she`/`he`, кальки
      («являє собою»), поодинокі латинські назви.
- [ ] Залишкові джерела, які ще не входять до корпусу (журнальні/log-записи
      та поодинокі службові рядки, якщо вони знайдуться під час фінальної
      перевірки в грі).
- [ ] Фінальний прохід редактора й повторна перевірка в грі.

## Правове

Sunless Skies та всі її тексти належать Failbetter Games. Репозиторій не
містить англійських текстів гри, витягнутих `.bytes` чи `csv_texts/`.
Патч створюється з файлів, які гравець уже має на диску.

- Код (інсталятор, інструменти, збірка) — [MIT](LICENSE).
- Переклад (`translations/uk/`, довідники) — [CC BY-NC-SA 4.0](LICENSE-TRANSLATION).
- Треті сторони та вбудоване середовище — [NOTICE.md](NOTICE.md).
