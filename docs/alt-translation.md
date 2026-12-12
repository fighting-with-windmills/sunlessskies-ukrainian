# Експериментальний переклад іншою моделлю

Безпечний спосіб перекласти частину корпусу іншою моделлю (наприклад,
`gemini-4-argon` через OpenCode Go), не змінюючи канонічний `translations/uk`.
Результат лежить в окремій теці: його можна порівняти, застосувати на
тестовій копії гри і будь-коли повернутися до поточного перекладу.

## Швидкий старт

```powershell
$env:OPENCODE_API_KEY = "..."   # не комітити й не вставляти в чат

# 1. окрема тека: копія канону, events очищено
.\.venv\Scripts\python tools\alt_translations.py init `
  --dir work\alt\gemini-4-argon --db events

# 2. перша порція ~30 тис. слів
.\.venv\Scripts\python tools\translate_batch.py `
  --db events --model gemini-4-argon `
  --translations work\alt\gemini-4-argon `
  --limit-words 30000

# 3. прогрес
.\.venv\Scripts\python tools\alt_translations.py status --dir work\alt\gemini-4-argon

# 4. звіт порівняння
.\.venv\Scripts\python tools\compare_translations.py `
  --alt work\alt\gemini-4-argon --db events --limit 100
```

`--limit-words` може перевищити ліміт на одну партію (до ~1200 слів):
перевірка стоїть на початку циклу. Скрипт пише після кожної партії, тому
перерваний запуск не втрачає прогресу — та сама команда продовжить далі.

## Скільки це коштує

`gemini-4-argon` у Go: **$4 / $20 за 1M токенів, allowance $15/міс** (окремо
на модель). Системний промпт (~5,6 тис. токенів) повторюється в кожному
запиті, тому dry-run показує **нижню межу** — реальна ціна вища:

| Обсяг | Слів | Запитів | ~Ціна |
| :--- | ---: | ---: | ---: |
| семпл | 30 тис. | ~25 | ~$3 |
| семпл | 100 тис. | ~85 | ~$10 |
| `qualities` | 170 тис. | 163 | ~$14 |
| `events` | 639 тис. | 571 | ~$50 |
| увесь корпус | 845 тис. | 826 | ~$67 |

Тобто повний альтернативний переклад `gemini-4-argon` — це кілька місяців
allowance. Для оцінки стилю достатньо семплу; для повного проходу дешевше
взяти модель з нижчими цінами (наприклад, `deepseek-v4-pro`).

## Перевірка

```powershell
.\.venv\Scripts\python tools\verify.py --source-dir work\source --translations work\alt\gemini-4-argon
.\.venv\Scripts\python tools\qa.py     --source-dir work\source --translations work\alt\gemini-4-argon
.\.venv\Scripts\python tools\validate_jsonl.py work\alt\gemini-4-argon
```

## Порівняння

```powershell
.\.venv\Scripts\python tools\compare_translations.py `
  --alt work\alt\gemini-4-argon `
  --db events --db qualities `
  --limit 100
```

Звіт: `work\alt\gemini-4-argon\comparison.md` — таблиця по базах і блоки
«EN / канон / альтернатива» для розбіжностей. `--limit` задає скільки рядків
на базу показати, `--max-chars` — обрізання довгих текстів.

## Застосувати на тестовій копії

Експериментальна тека містить лише перекладені рядки; решта `events`
порожня, і гра показала б там англійську. Тому спершу збираємо повну теку
«канон + альтернативні рядки»:

```powershell
.\.venv\Scripts\python tools\alt_translations.py merge `
  --dir work\alt\gemini-4-argon --out work\alt\gemini-4-argon-merged
```

Далі — тільки на тестовій копії, не на робочій грі:

```powershell
.\.venv\Scripts\python tools\apply.py `
  --game-dir "D:\Games\SunlessSkies_test" `
  --translations work\alt\gemini-4-argon-merged `
  --yes --no-video
```

`merge` бере канонічний переклад і замінює лише ті рядки, які альтернативна
модель справді переклала. Порожні рядки не потрапляють у патч.

## Повернути канонічний переклад

```powershell
.\.venv\Scripts\python tools\apply.py `
  --game-dir "D:\Games\SunlessSkies_test" `
  --translations translations\uk `
  --yes --no-video
```

`apply.py` пам'ятає контрольні суми власного патчу, тому перемикання між
теками працює. Якщо патчер відмовить через невідповідність файлів — спершу
`restore.cmd`, потім знову застосуйте потрібну теку.

## Важливо

- `translations/uk` не змінюється жодною командою з цієї інструкції.
- `work/` у git не входить: експериментальні теки не потраплять у репозиторій.
- `usage.jsonl` пише `model` для кожного запиту — фактичну ціну видно там.
- Allowance у Go — на модель і на місяць; вичерпання не ламає канон, лише
  зупиняє експеримент.
