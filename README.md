# 🇰🇿 Қазақ тілі — Квиз

Онлайн-тестирование по казахскому языку в стиле **Quizizz**: Streamlit + Firebase.
Полное техническое задание — в [`SUPER_PROMPT.md`](SUPER_PROMPT.md).

## Возможности
- Регистрация учеников и родителей (ФИО, логин, e-mail, роль); вход по логину или e-mail.
- Восстановление **логина** (письмо с логином) и **пароля** (ссылка сброса от Firebase) через почту.
- Отдельный вход администратора (логин/пароль в secrets).
- **4 этапа × 7 вопросов**; ручное добавление или **импорт из Excel для каждого этапа отдельно**.
- Для каждого вопроса: время (сек), балл, флажок «📷 Сурет» и загрузка картинки — картинка показывается **справа** от вопроса.
- Большой секундомер, автоматический переход к следующему вопросу, показ правильного ответа.
- **ФИО ответивших** на каждый вопрос по порядку; **+1 бонус** первому правильно ответившему.
- **Топ-10 рейтинг справа сверху**, обновляется после каждого вопроса.
- Слева — этапы (раскрывающиеся списки) с вопросами: 🔴 пройден, 🔵 впереди, 🟢 на рассмотрении (текущий этап раскрывается сам).
- В конце: пьедестал 🥇🥈🥉, топ-10, график баллов. **Выгрузка результатов в Excel**.
- Все результаты сохраняются в Firestore у каждого участника: `users/{uid}/results/{gameId}`.
- Мобильная вёрстка.

## Быстрый старт (локально, демо без Firebase)
```bash
pip install -r requirements.txt
mkdir -p .streamlit && printf '[admin]\nlogin="admin"\npassword="admin123"\n' > .streamlit/secrets.toml
streamlit run app.py
```
Без секции `[firebase]` приложение работает в **ДЕМО-режиме** (данные в `data/local_db.json`,
код сброса пароля показывается на экране, если SMTP не настроен).

## Как провести игру
1. Админ → **📝 Сұрақтар**: заполните 4 этапа (вручную или Excel — шаблон скачивается там же, есть и в `sample/`).
2. **🎛 Ойынды басқару** → «Жаңа ойын (лобби) ашу».
3. Откройте **🖥 Үлкен экран** на проекторе.
4. Ученики/родители входят с телефонов → «🎮 Ойын» — они попадают в лобби.
5. Нажмите **▶️ 1-кезеңді бастау**. Вопросы этапа идут сами; после этапа — пауза с рейтингом,
   следующий этап запускается кнопкой **▶️ Кезеңді бастау** (есть и на «Үлкен экран»).
   Когда время вопроса вышло, кнопки ответа блокируются и показывается правильный ответ (+ фото, если загружено).
6. **🏆 Нәтижелер** → «⬇️ Нәтижелерді Excel-ге жүктеу».

## Настройка Firebase
1. [console.firebase.google.com](https://console.firebase.google.com) → создать проект.
2. **Build → Firestore Database** → Create database (production mode).
   Приложение работает через Admin SDK, поэтому правила можно оставить закрытыми:
   ```
   rules_version = '2';
   service cloud.firestore { match /databases/{db}/documents { match /{d=**} { allow read, write: if false; } } }
   ```
3. **Build → Authentication → Sign-in method → Email/Password → Enable**.
   В *Templates* можно перевести письмо сброса пароля на казахский.
4. **Project settings → General → Web API Key** → `firebase.web_api_key`.
5. **Project settings → Service accounts → Generate new private key** → содержимое JSON перенести в `[firebase.service_account]`.
6. Восстановление логина без SMTP: **Authentication → Sign-in method → Email/Password → Email link (passwordless) → Enable**, а в **Settings → Authorized domains** добавить домен сайта (например `kazakh-tili-quiz.streamlit.app`). Firebase сам пришлёт письмо-ссылку, по которой сайт покажет логин и выполнит вход. SMTP (`[smtp]`) — по желанию.

Пример всех настроек — `.streamlit/secrets.toml.example`.

## GitHub + Streamlit Community Cloud
```bash
git remote add origin https://github.com/<ваш-аккаунт>/kazakh-quiz.git
git push -u origin main
```
Затем [share.streamlit.io](https://share.streamlit.io) → **New app** → выбрать репозиторий, файл `app.py` →
**Advanced settings → Secrets** → вставить содержимое вашего `secrets.toml` → Deploy.
⚠️ Файл `.streamlit/secrets.toml` в `.gitignore` — пароли в GitHub не попадают.

## Структура
```
app.py                 — точка входа и меню
core/db.py             — Firestore / локальная JSON-БД (одинаковый API)
core/auth.py           — регистрация, вход, восстановление, админ
core/mailer.py         — SMTP
core/questions.py      — вопросы, картинки, Excel импорт/шаблон
core/game.py           — таймер, автопереход, ответы, бонус, рейтинг, Excel-отчёт
ui/                    — страницы Streamlit
tests/test_core.py     — тесты логики (python tests/test_core.py)
sample/questions_template.xlsx — шаблон Excel
```

## Firestore: структура данных
| Путь | Что хранит |
|---|---|
| `users/{uid}` | профиль (ФИО, логин, e-mail, роль) |
| `users/{uid}/results/{gid}` | результат участника: баллы, правильные, бонусы, ответы по вопросам, место |
| `questions/{qid}`, `question_images/{qid}` | вопросы и картинки |
| `game/current` | текущее состояние игры |
| `games/{gid}`, `games/{gid}/players/{uid}` | игра и счёт участников, `top10` |
| `games/{gid}/q/{qid}/answers/{uid}` | ответы на вопрос |

## Нагрузка
- **Кэш в памяти сервера (`CachedDB`)**: каждый документ читается из Firestore один раз, дальше берётся из памяти;
  все изменения сразу записываются в Firestore. Игра на 40 участников × 28 вопросов почти не тратит чтений
  (тест `test_cached_db_cuts_reads_and_stays_consistent`), а без кэша это было бы около 68 000 чтений
  при бесплатном лимите 50 000 в день.
- **Регистрация через Firebase Admin SDK**: не действует лимит «100 регистраций в час с одного IP».
- Телефоны обновляются раз в 2 с, большой экран — раз в 1 с; кнопки ответа блокируются в браузере точно по таймеру.
- Если данные меняли вручную в Firebase Console: Нәтижелер → ⚙️ Қосымша → «Firebase-тен қайта оқу».
