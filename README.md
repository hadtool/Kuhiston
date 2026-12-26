# Kuhiston

Карта-путеводитель по Таджикистану для телефона: места, поездка по дням, жильё и гиды без комиссии, состояние дорог, SOS. Русский, английский и таджикский. Работает без интернета. Узбекистан подготовлен и включается в админке.

## Запуск

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env              # впишите MAPTILER_API_KEY
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_tajikistan   # места и маршруты
.venv/bin/python manage.py seed_photos       # фото со свободными лицензиями
.venv/bin/python manage.py createsuperuser
.venv/bin/python manage.py runserver
```

На сервере админка просит код из телефона: при первом входе сайт сам предложит его включить. Сохраните запасные коды. Если потеряли и телефон, и коды: `manage.py reset_second_factor логин`.

Посмотреть разделы с выдуманными примерами: `manage.py seed_demo_tours` и `seed_demo_hosts` (убрать: `--clear`). На настоящем сайте они не работают.

Сайт: http://127.0.0.1:8000, админка: http://127.0.0.1:8000/admin/

Тесты: `.venv/bin/python manage.py test --parallel`

## Новая страна

`manage.py seed_uzbekistan` создаёт области, города, места и маршрут. Потом ещё раз запустите `seed_photos`. Страна остаётся закрытой, пока в админке не включить «Страны → открыта для туристов». Для следующей страны скопируйте эту команду и замените данные. После этого проверьте, что дороги не выходят за границу (`backend/kuhiston/routing.py`, функция `_via`).

## Публикация на Render

Сборка из `render.yaml` сама выполняет `migrate` и `seed_photos`. Места и маршруты загрузите один раз со своего компьютера, указав адрес рабочей базы:

```bash
DATABASE_URL="postgresql://…" .venv/bin/python manage.py seed_tajikistan
```

Потом пересоберите сайт, чтобы к местам добавились фотографии.

## Где что лежит

| Папка | Что внутри |
|---|---|
| `backend/places` | страны, области, места, фото, отзывы |
| `backend/trips` | планировщик поездки и GPX |
| `backend/routes` | готовые маршруты |
| `backend/booking` | объявления владельцев и заявки |
| `backend/roads` | состояние дорог |
| `backend/tours` | турагентства и туры |
| `backend/live` | «Кто где сейчас» и ссылка для близких |
| `backend/hosting` | бесплатное гостеприимство |
| `backend/chat` | сообщения, жалобы, блокировка |
| `backend/hitch` | автостоп |
| `backend/together` | «Решите вместе»: голосование друзей за план |
| `backend/push` | уведомления на телефон |
| `backend/rides` | общие такси |
| `backend/companions` | попутчики |
| `backend/kuhiston` | настройки, маршрутизация, погода, офлайн |
| `frontend` | шаблоны, стили, скрипты, переводы |

Документы проекта: `PROJECT.md` (замысел), `TASKS.md`, `PROGRESS.md`, `DECISIONS.md`, `ISSUES.md`, `STRATEGY.md`.
