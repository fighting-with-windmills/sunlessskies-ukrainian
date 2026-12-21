# Changelog

> Нові записи — українською. Історичні записи до v0.5.14 залишені англійською.

## v0.5.29 — 2026-12-21

### Виправлено

- Додано до захищених логерних ключів `code:7e2ccf138d0f746e`
  (`Dlc Owned:\n` із `DlcService.AssignDlcItems`) і очищено його переклад.
  У логах більше не буде українського рядка «Наявні DLC:».
- Оновлено лічильник статусу: 52630 / 54858 перекладених рядків (95.9%).

## v0.5.28 — 2026-12-17

### Виправлено

- Повідомлення логерів і debug-виводу залишено англійською: очищено
  переклади 327 рядків `code`, зокрема `FailbetterLog`, `Debug.Log*`,
  `Console.WriteLine`, `TimeIt`, `ScoutService.Log`, `CurrencyLogger`
  та помилок завантаження/ініціалізації.
- Додано `docs/code-logger-keys.txt` із переліком ключів, які патчер,
  QA та масовий перекладач не перекладають.
- Інсталятор копіює `code-logger-keys.txt` у `app/docs`, а CI-smoke-тест
  перевіряє його наявність і завантаження.
- Оновлено лічильник статусу: 52631 / 54858 перекладених рядків (95.9%).

## v0.5.27 — 2026-12-15

### Виправлено

- Виправлено smoke-тест інсталятора: він перевіряє фактичні контекстні
  заміни `code_context_replacements()` для `Albion`, `Eleutheria` і
  `Blue Kingdom`, а не ключ `Blue Kingdom` у `canon_name_map()`, де канонічна
  назва має бути `The Blue Kingdom`.

## v0.5.26 — 2026-12-15

### Виправлено

- Інсталятор тепер копіює `docs/names.tsv` у `app/docs/names.tsv`, тому
  контекстні назви регіонів для карти (`Albion`, `Eleutheria`, `Blue Kingdom`)
  коректно потрапляють у `Assembly-CSharp.dll`. Це виправляє відображення карти
  та перемикання регіонів у встановленій грі.
- Smoke-тест CI перевіряє наявність `app/docs/names.tsv` і що
  `core.canon_name_map()` містить канонічні назви регіонів.

## v0.5.25 — 2026-12-15

### Виправлено

- Повідомлення про оновлення базару більше не містить англійського
  `prospects`: у `BazaarPresenter.Initialize` фрагменти замінено на
  «нові перспективи будуть доступні за …». Логічний slug `prospects`
  у репозиторіях даних залишено без змін.
- Напис `LOADING` на екрані завантаження замінено на «ЗАВАНТАЖЕННЯ».
  Це запечений у спрайт текст, тому його перерендерено шрифтом гри
  `EBGaramond-SemiBold` в атласі `loading screen titles and locos`;
  анімовані крапки збережено.

### Додано

- Тест контекстної заміни фрагментів базару в
  `tests/test_code_logic_names.py`.

## v0.5.24 — 2026-12-15

### Виправлено

- Виправлено кодування 46 рядків, які у v0.5.23 містили знаки `?` замість
  українських літер: 25 `PortBehaviour.BazaarCopyText`, 18 `PluralName` і
  2 теги у проспектах, а також 1 тег у `Bargain#6`. Текст базару тепер
  повністю український.

## v0.5.23 — 2026-12-15

### Виправлено

- Прибрано англійські артиклі `a ` / `an ` у `QualityQuantityExtensions.GetIndefiniteArticle`,
  які давали тексти на кшталт «a лопата».
- Повністю перекладено вступний текст базару: `PortBehaviour.BazaarCopyText`
  у 25 сценах, зокрема загальний опис, Гібрас, Ліс зрадника, Жаданий Обрій,
  Завідне Сонце й Летючий Парламент. Раніше перше речення лишалося
  англійським, а перекладений хвіст додавався з коду.
- Заповнено `Quality.PluralName` для українських форм множини: 254 іменовані
  якості `Nature.Thing`, 18 вкладених якостей у `Prospect.Request.Quality` і
  тег `Reach: Traitor's Wood` у `Bargain#6`. Це усуває англійський суфікс `s`
  у кількісних текстах (`Quality.Pluralize()`).
- 10 порожніх службових якостей `Nature.Thing` без `Name` і `Description`
  залишено без змін, бо вони не мають тексту для відмінювання.

### Змінено

- Патчер і екстрактор джерела тепер враховують порожній `Quality.PluralName`,
  якщо в якості є назва; підтримку поширено на вкладені якості в інших базах.
- `qa.py` більше не вважає різні переклади одного порожнього джерела
  дублікатами.
- Оновлено лічильник статусу: 52933 / 54833 перекладених рядків (96.5%).

### Додано

- Регресійні тести на порожній `PluralName`, застосування перекладу,
  контекстну заміну артиклів і видобування `BazaarCopyText` зі сцен у
  `tests/test_core_logic.py` і `tests/test_code_logic_names.py`.

## v0.5.22 — 2026-12-14

### Виправлено

- Прибрано комбіновані наголоси `U+0301` з українських перекладів
  (26 входжень), які не відображалися ігровим шрифтом.
- Виправлено випадкові символи інших абеток: `К冠онадо` → `Коронадо`,
  `Диダктові` → `Дидактові`.
- У `translations/uk/README.md` розділ «Раси та істоти» спрощено до базового
  канону без мовних реєстрів.

### Додано

- Тест `tests/test_translation_glyphs.py` на відсутність наголосів і
  непідтримуваних шрифтом абеток.

## v0.5.21 — 2026-12-14

### Виправлено

- `Безукоризненно пошите пальто` → `Бездоганно пошите пальто`.
- Характеристику `Iron` переведено в множині: `Криці` (`Криць`, `Крицями`,
  `Крицях`) у назві якості, UI, подіях, глосарії та README; матеріал `криця`
  (сталь) залишено в однині.
- Назви посади `Весела Реєстраторка` / `Веселий Реєстратор` та похідні форми
  приведено до великої літери.
- Скорочено опис `Event#287484` (`The Workshops`), щоб він поміщався в
  інтерфейсі.
- Узгоджено написання `Гравійований Скорботник` (кирилична `С`).

## v0.5.20 — 2026-12-12

### Виправлено

- Перехід між регіонами: `[MOVE_TO_REGION]` тепер синхронізовано з
  перекладеними `RegionData.Name`, інакше `WarpGate` не знаходив регіон і гра
  зависала на Loading.
- Карта (TAB): `ChartController.ReturnRegionPosition` отримує перекладені
  назви регіонів лише в цьому методі; `ReturnPositionWithRegionOffset` і
  `NodeZoneSpawner` зберігають англійські літерали. Це усуває
  `NullReferenceException` у `ChartCamera.SetZoom` і повертає перемикання
  регіонів.
- Маска дослідженого туману більше не переноситься між регіонами. У старих
  сейвах, де вона вже задубльована, потрібне одноразове скидання туману.
- `Luck` і `Affiliation`: code-літерали узгоджено з перекладеними
  `Quality.Name`.

### Додано

- Тести `tests/test_scenedata_warp.py` і `tests/test_code_logic_names.py`, які
  перевіряють синхронізацію назв регіонів, `WarpTo`, `[MOVE_TO_REGION]`,
  `Luck` і `Affiliation`.

### Змінено

- Нові секції `CHANGELOG.md` і release notes пишемо українською; історичні
  записи до v0.5.14 не перекладаємо.
- Тестову копію перейменовано на `D:\Games\SunlessSkies_test`; еталонна
  англійська копія — `D:\Games\SunlessSkies_original`.

## v0.5.19 — 2026-12-12

### Виправлено

- Повернуто іконки поточних офіцерів у HUD. `OfficerHudPresenter` порівнює
  `Quality.Name` слотів із code-рядками `First Officer`, `Quartermaster`,
  `Signaller`, `Chief Engineer` і `Mascot`; тепер ці code-рядки перекладено
  точно так само, як назви якостей: `старший офіцер`, `інтендант`,
  `сигналіст`, `головний інженер`, `талісман`.
- Ці п'ять рядків прибрано з `CODE_LOGIC_STRINGS`, бо їх потрібно узгоджувати
  з перекладеними назвами слотів.

### Додано

- Тест `tests/test_officer_slots.py`, який перевіряє збіг code-рядків і
  `Quality.Name` та те, що вони не знову потрапили під захист від перекладу.

## v0.5.18 — 2026-12-11

### Змінено

- Узгоджено єдиний канон назв офіцерів: у перекладах прибрано стилістичні
  варіанти, зокрема `Стійкий Штурман` → **Незламний Штурман**.
- Назви якостей офіцерів приведено до канону з великої літери:
  `Необачний Машиніст`, `Поетична Князівна`, `Князівна в Лондоні`,
  `Князівна зайнята`.
- Оновлено `translations/uk/README.md`: розділ офіцерів тепер містить один
  канонічний стовпець без високого/розмовного варіантів.

### Виправлено

- Відновлено пропущений абзац з Інкогніто-Князівною в
  `Event#297662.Description`.

## v0.5.17 — 2026-12-09

### Виправлено

- `Jubilation Day` перекладено як **День Тріумфу** (виправлено варіанти
  «День Ліковання», «Дня Лікотькування» і «День Ліквідації»).
- `Rhapsodic Mayor` тепер **Рапсодична Мерка**: узгоджено жіночий рід у
  подіях, барах, перспективах і якостях; прибрано форми «Рапсодичний мер»,
  «мер-Рапсодка» та «Мелодійний мер».
- Обидві назви додано до `docs/names.tsv`.

## v0.5.16 — 2026-12-08

### Додано

- Інсталятор показує анімований прогрес-бар з етапами під час підготовки
  патча: `resources.assets`, код гри, сцени, додаткові активи. Замість
  кількахвилинного очікування без ознак роботи видно відсоток і витрачений
  час.
- `core.patch_game()` приймає необов'язковий callback прогресу; `apply.py`
  продовжує працювати без нього.

## v0.5.14 — 2026-12-08

### Added

- Translated the remaining **74** `PlayerController` ambient, morale, fuel,
  supply, damage, full-steam and region-edge messages. All **78** strings in
  that component are now Ukrainian; the `assets` corpus is **342/342**.

## v0.5.13 — 2026-12-08

### Added

- Translated the four `PlayerController` ambient/region-edge messages reported
  in game: experience gain, the grim foreboding, the living-sky edge warning
  and the gloomy disquiet/morale warning.
- The asset patcher now scans `PlayerController` string arrays directly; its
  typetree is not readable for this build.

### Changed

- `A Narrow Escape` is now `Ледве врятувалися` and `An Esteemed Predecessor`
  is `Шановний попередник`.

### Removed

- Removed the harness: `tools/harness/`, `harness.cmd`, `docs/harness/`, its
  unit tests, the harness agent and the harness policy step in CI. Direct
  tools (`verify`, `qa`, `apply`, `validate_jsonl`, `status_badge`) remain.

## v0.5.12 — 2026-12-07

### Added

- Translated the Possessions/Inventory category headings stored in
  `Quality.Tag`: `Bohemia`, `Favour`, `Opening Narrative`, `Passenger`,
  `Port Reports`, `Reach: Port Avon`, `Villainy`, plus the other displayed
  Curiosity groups (`Academe`, `Establishment`, `Lodgings`, location groups,
  `Correspondence Sigils…`, `Miscellaneous:`, `BUFFS AND DEBUFFS`, `Terror`).
  The `qualities` corpus is now **6294/6294**.
- Internal tags compared in code (`Heirloom`, `Smuggling`, `_reuse`,
  `Universal`) and the `Sunless Sea` brand stay untranslated on purpose.

### Changed

- The code literal used to pin the `Villainy` group to the top of the
  Possessions list now matches the translated tag `лиходійство`.

## v0.5.11 — 2026-12-07

### Fixed

- The in-memory patcher now reads the object's current bytes after an earlier
  edit. `ObjectReader.get_raw_data()` re-read the original file, so the
  `DiscoveryBehaviour.InteractVerb` translations (`Scavenge`, `Mine`, etc.)
  were overwritten by the ambient-message pass. Prompt verbs on prefabs and in
  `level*` scenes are now actually applied.
- `Mine` is translated as `видобути` instead of `добувати`.

## v0.5.10 — 2026-12-07

### Added

- Translated the 47 `DiscoveryBehaviour.AwardQualities[].AmbientMessage`
  strings stored directly in prefabs, including “Not all wrecks were destroyed
  by misfortune.” and “A cold wreck can only sustain life for so long.” The
  `assets` corpus is now **264/264**.

### Fixed

- Interaction prompts no longer fall back to the English enum labels
  “Interact”/“Loot”. Empty `DiscoveryBehaviour.InteractVerb` fields are filled
  with `взаємодіяти`, `обшукати`, `зламати` or `прорватися` in prefabs and all
  `level*` scenes.
- The asset-message patcher no longer applies the same repeated message twice
  to one object, which corrupted objects containing the same ambient message in
  several slots.

### Changed

- Made the Short-Sighted Cryptozoologist female and canonical everywhere:
  `Короткозора Криптозоологиня`; fixed the masculine `криптозоолог` forms in
  events, quality names and the escort text.

## v0.5.9 — 2026-12-06

### Added

- Dynamic shields.io status badge backed by `docs/status.json`; it shows the
  current translation percentage instead of a hard-coded 100%.
- `tools/status_badge.py` regenerates the badge payload and `--check` fails
  when it is stale.
- The fast harness gate and CI now enforce a current badge on every commit.

## v0.5.8 — 2026-12-06

### Added

- Translated the remaining **144 NodeZone** asset messages. The `assets`
  corpus is now **203/203**; all 217 unique asset messages (676 in-game
  instances) are Ukrainian except the intentionally Latin
  `Ad mortem festinamus…`.

## v0.5.7 — 2026-12-06

### Added

- Translated the remaining **54** Scout and Ambient asset messages (59/59
  `assets` corpus); all 94 scout/ambient message instances in the game are now
  Ukrainian.
- Asset patcher reuses a matching translation from any corpus by source hash,
  not only from `assets.jsonl`.

### Fixed

- Patching `sharedassets*.assets` from the backup now passes the game
  `data_dir`, so a second apply/verify can build the patched file again.

## v0.5.6 — 2026-12-06

### Added

- `assets` corpus for MonoBehaviours that store text directly:
  `NodeZone` prefabs, `Scout` and `AmbientMessageSObj`.
- `tools/asset_messages.py`: typetree extraction/patching with
  `obj.set_raw_data`, so the serialized object length is updated safely.
- `sharedassets*.assets` patching with backup/restore support.

### Fixed

- Translated five missing ambient/scout lines, including the bat scout
  reports, “A new port, Captain!” and the Incautious Driver's crashed-engine
  remark.
- Release notes now include the matching `CHANGELOG.md` section.

## v0.5.5 — 2026-12-06

### Changed

- Capitalized the second word of every old-friend archetype:
  `Щира Фальшивомонетниця`, `Щира Суперниця`, `Щира Морячка`,
  `Щира Агітаторка`, `Непохитна Сержантка`, `Непохитна Ветеранка`,
  `Непохитна Лікарка`, `Непохитна Паламарка`, `Непохитна Розвідниця`.
- Applied the same capitalization in `Event#308938` branch labels and in the
  `ID`/`ID2` maps of `Quality#139308`.
- `Quality#139308.Name` is now `Подруга`.

## v0.5.4 — 2026-12-06

### Changed

- Canonicalized the old-friend archetypes as female characters:
  `Earnest Counterfeiter`, `Staunch Veteran`, `Earnest Rival`,
  `Staunch Practitioner`, `Staunch Verger`, `Earnest Mariner`,
  `Staunch Intelligencer`, `Earnest Agitator`, `Staunch Sergeant`.
- Capitalized their labels in `Event#308938` and in the `ID`/`ID2` maps of
  `Quality#139308`; fixed the masculine `практик`, `моряк`, `розвідник`,
  `агітатор`, `сержант`, `церковний служитель` forms.
- `Quality#139308.Name` is now `подруга`.

## v0.5.3 — 2026-12-06

### Fixed

- `Deck.Name` is no longer translated. The game selects autofire root events
  with `x.Deck.Name == "Always"`; translating the name to `Завжди` disabled
  every Always-deck event, including the tutorial arrival at New Winchester.
- Protected it with `core.DATA_LOGIC_PATHS` and a regression test, so future
  extraction/patching runs cannot reintroduce the translation.
- Removed 1 193 internal `Deck.Name` rows from the corpus (51 661 / 53 568
  translated).
- The runtime probe no longer uses BepInEx: this game ships a stripped
  `mscorlib.dll` without `Module.GetPEKind`, so the BepInEx 5 preloader failed
  before any plugin loaded.
- Replaced it with a UnityDoorstop entrypoint and standalone Harmony 2.4.3;
  TMP/UGUI patches are applied as the assemblies load.
- Probe logs now live in `<game>\probe\logs`; diagnostics in
  `<game>\probe\loader.log`.
- `coverage.py` reads the new probe directory by default.

## v0.5.2 — 2026-12-06

### Added

- BepInEx 5 probe (`probe/`) for TMP and UGUI: logs English strings the game
  asks to render, with scene, hierarchy path and build id.
- `tools/coverage.py`: ingest probe sessions, match against the source corpus,
  classify findings and generate `work/runtime/open.tsv`.
- `whitelist` / `fixed` queues and a `report` command.
- Six coverage tests (16 total with the harness tests).

### Changed

- The release gate's `runtime-open` check now has a real producer; an empty
  `open.tsv` is the runtime part of the definition of done.

## v0.5.1 — 2026-12-06

### Changed

- Release policy now requires a **patch** bump before push (`0.5.0` → `0.5.1`)
  instead of a minor bump.

## v0.5.0 — 2026-12-06

### Changed

- Finished the `Driver` → `Машиніст` rename: 177 whole-word replacements across
  `events` (147) and `qualities` (30), including dative/instrumental forms.
- `merge_to_main` is now **allow**; `push` still requires a **minor** version
  bump (`release.bump_before_push`).
- `harness release --push` refuses a patch-only bump relative to the latest tag.

## v0.4.0 — 2026-12-06

### Added

- Repository harness (`tools/harness/`): task packets, append-only ledger,
  policy, context digest, `doctor`, `pause`/`resume`, gates and release.
- `AGENTS.md`, `docs/harness/README.md` and `docs/harness/policies.md`.
- `opencode.json` guardrails and a `harness` worker agent profile.
- Unit tests (`tests/`) and a harness self-check step in CI.

### Changed

- `README.md` documents the harness and its commands.

### Release policy

- Version lives in `docs/harness/policy.json` (`0.4.0`).
- Commit, local tag and push are allowed; force-push is denied.
- Release gate runs `compile`, `validate_jsonl`, tests, `verify`, `qa`,
  `apply --dry-run`, runtime findings and a clean-tree check.

## v0.3.8 — 2026-12-05

### Added

- Zone arrival messages (`NodeZone.MessageReplacement`): 715 scene rows /
  668 unique strings.
- Chart data (`SceneData`): 1 491 labels, descriptions and entrance messages;
  `tools/scenedata.py` parses and patches them with post-write validation.
- `The Fastidious Inspector` → `Прискіплива Інспекторка` across the corpus.

### Fixed

- `Dementine Reach` corruption in scenes and chart data.
