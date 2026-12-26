# Развёртывание Informatics Checker

## Сервер

- ОС: Ubuntu 24.04 LTS
- Ресурсы: 2 vCPU, 4 GB RAM, примерно 69 GB диска
- Адрес после включения HTTPS — [https://77.90.25.82](https://77.90.25.82)
- Python: 3.13
- Приложение слушает только `127.0.0.1:8765`. TLS завершает Nginx.

## Расположение

- Код приложения: `/opt/informatics-checker`
- Виртуальное окружение: `/opt/informatics-checker/.venv`
- База данных: `/var/lib/informatics-checker/checker.sqlite3`
- Переменные окружения: `/etc/informatics-checker.env`
- Systemd unit: `/etc/systemd/system/informatics-checker.service`
- Nginx config: `/etc/nginx/sites-available/informatics-checker`
- Системный пользователь: `checker`

## Управление приложением

```bash
systemctl status informatics-checker
systemctl restart informatics-checker
systemctl stop informatics-checker
systemctl start informatics-checker
journalctl -u informatics-checker -f
```

Проверка доступности:

```bash
curl http://127.0.0.1/health
curl -fsS https://77.90.25.82/health
python3 deploy/https/check.py
```

Проверка Nginx:

```bash
nginx -t
systemctl reload nginx
```

## HTTPS на IP-адресе

Конфигурация в `deploy/https/` рассчитана на Ubuntu 24.04, Nginx 1.24 и IP-адрес проекта.
Перед изменениями сохраните копии базы, конфигурации Nginx и файла окружения в закрытом каталоге root.

1. Создайте `/var/www/informatics-acme/.well-known/acme-challenge/` и добавьте в действующий HTTP-сервер только блок `location ^~ /.well-known/acme-challenge/` из шаблона. Проверьте `nginx -t`, перечитайте конфигурацию и проверьте доступность тестового файла извне.
2. Установите Certbot 5.4 или новее в отдельное окружение `/opt/informatics-certbot`. После регистрации в [Let's Encrypt](https://letsencrypt.org/2026/03/11/shorter-certs-certbot) проверьте выпуск с `--dry-run`, затем выполните команду без него.

```bash
/opt/informatics-certbot/bin/certbot certonly --preferred-profile shortlived \
  --webroot -w /var/www/informatics-acme --ip-address 77.90.25.82 --cert-name 77.90.25.82
```

3. Проверьте SAN сертификата и срок действия. Установите шаблон `informatics-checker.conf` по пути `/etc/nginx/sites-available/informatics-checker`. Убедитесь в доступности 443/tcp снаружи до включения перенаправления на HTTPS. Адрес для Nginx и значение `PUBLIC_ORIGIN=https://77.90.25.82` в файле окружения должны совпадать. Выполните `nginx -t`, перечитайте конфигурацию и перезапустите `informatics-checker`.
4. Установите файлы `informatics-certbot.service` и `informatics-certbot.timer` в `/etc/systemd/system/` под владельцем root. Срок действия сертификата короткий. Таймер проверяет продление трижды в сутки, после обновления сертификата Certbot проверяет и перечитывает конфигурацию Nginx.

```bash
systemctl daemon-reload
systemctl enable --now informatics-certbot.timer
systemctl list-timers informatics-certbot.timer
/opt/informatics-certbot/bin/certbot renew --cert-name 77.90.25.82 --dry-run --no-random-sleep-on-renew
journalctl -u informatics-certbot.service --since yesterday
python3 deploy/https/check.py
```

Старые ссылки в браузере ведут на тот же путь по HTTPS. История сданных работ хранится на сервере. Браузер разделяет хранилища HTTP и HTTPS.

### Как вернуть старые черновики

1. Если старая вкладка ещё открыта, до обновления сохраните текст из редактора и скачайте JSON через «Мой прогресс» → «Скачать мой прогресс». Гостевой код и несохранённые правки могут оставаться только в открытой вкладке.
2. В прежнем браузере и профиле устройства войдите на HTTPS под своим аккаунтом. Откройте «Мой кабинет» → «Вернуть старые черновики» → «Найти в этом браузере». Оставьте кабинет открытым. На странице переноса нажмите «Передать в кабинет». Здесь не нужно вводить пароль. Если браузер показывает предупреждение или открывает только HTTPS, используйте в кабинете «Выбрать файл прогресса». Старые файлы сверяются по имени, новые по идентификатору аккаунта. На общем компьютере выбирайте только свой файл.
3. Проверьте число черновиков и подтвердите сохранение. В списке «Черновики» откройте задачу и выберите нужную версию. При расхождении новый код остаётся в редакторе. Зачётные черновики доступны для просмотра после зачёта. Поиск в браузере захватывает и песочницу. В файле прогресса есть только черновики тренировочных задач. Контрольные используют отдельное серверное автосохранение.

Не очищайте данные сайта до проверки переноса. Резервная копия базы не содержит локальных черновиков. Удалённое хранилище и закрытые гостевые вкладки восстановить через сервер нельзя.

Публикуйте файлы web/draft-transfer.* до обновления Nginx. На HTTP разрешены только три статических ресурса переноса без доступа к API. Случайный номер переноса передаётся во фрагменте адреса и действует в открытом кабинете три минуты. Страница на старом адресе сверяет часть идентификатора с ключами, кабинет проверяет полный идентификатор перед импортом. Поиск проходит между вкладками внутри браузера. После подтверждения импорта HTTPS-страница автоматически сохранит черновики в аккаунте. Удаляя эту возможность после перехода класса, одновременно уберите исключение Nginx, кнопку поиска и проверку этих ресурсов в deploy/https/check.py. Оставьте импорт файлов.

Для старых клиентов сохранены три обработчика HTTP POST без cookies (`/api/control/report`, `/api/ans/review`, `/api/ans/tutor-reply`). Новые клиенты должны использовать HTTPS. После перевода старых программ и отправителей удалите исключение из HTTP-блока.

## Черновики в аккаунте

При первом запуске приложение добавляет таблицу student_drafts в текущую базу SQLite. Структура остальных таблиц и номер схемы не меняются. Резервируйте всю базу SQLite. В ней есть личные черновики, включая отдельные версии при расхождении. Выгрузки журнала CSV и JSON, включая backup.json, не содержат несданные программы из этой таблицы.

Синхронизация использует /api/student/drafts. На один текст отводится 192 000 байт UTF-8. В аккаунте доступно до 6 000 000 байт и 4 096 записей с учётом копий и сбросов. Если место закончилось, сохраните текст локально. При откате приложения не удаляйте таблицу черновиков.

## Версия на сайте

На страницах `/`, `/control` и `/teacher` видна строка вида `Версия 3b0eafa · выложена 23.12.2026 22:44 МСК`. Те же поля отдаёт `GET /api/version` и `/health`.

На этом сервере нет каталога `.git`: файлы копируют напрямую. Чтобы версия и время выкладки были точными, после копирования запиши в корень приложения файл `deploy_info.json` (он не хранится в git):

```bash
cd /opt/informatics-checker
.venv/bin/python - <<'PY'
from pathlib import Path
from checker.version import write_deploy_info
write_deploy_info(Path("/opt/informatics-checker"), version="метка-релиза", commit="")
PY
systemctl restart informatics-checker
```

Вместо файла можно задать `APP_VERSION` и `APP_DEPLOYED_AT` в `/etc/informatics-checker.env`. Если нет ни файла, ни переменных, версия берётся из короткого git SHA (если `.git` есть) или показывается `dev`, а время — по дате изменения `app.py` в часовом поясе Москвы.

## Обновление из GitHub

Одна команда на сервере от root:

```bash
bash /opt/informatics-checker/deploy/update.sh
```

Скрипт тянет `origin/main`, обновляет зависимости, компилирует код,
перезапускает `informatics-checker` и проверяет `/health`. Если сервис не
ответил, он сам покажет хвост журнала и завершится с ошибкой.

Перед рискованным обновлением (миграции базы) сделай копию:

```bash
bash /opt/informatics-checker/deploy/update.sh --backup
```

Откат на предыдущий коммит:

```bash
bash /opt/informatics-checker/deploy/update.sh --rollback
```

Скрипт `deploy/update.py` не трогает базу в `/var/lib/informatics-checker`.

## Безопасность

- Для SSH нужен `22/tcp`, для сайта и продления сертификата нужны `80/tcp` и `443/tcp`. Порт приложения наружу не открывается.
- Код учеников запускается локальным sandbox-раннером приложения.
- Root-пароль и приватный SSH-ключ не должны храниться в Git или этом файле.
- PIN учителя хранится только в `/etc/informatics-checker.env` в виде `TEACHER_PIN_HASH`.

## Резервное копирование

Минимальная ручная копия базы:

```bash
install -d -m 700 /root/backups/informatics-checker
BACKUP="/root/backups/informatics-checker/checker-$(date +%F-%H%M).sqlite3"
/opt/informatics-checker/.venv/bin/python - "$BACKUP" <<'PY'
import sqlite3
import sys

source = sqlite3.connect("/var/lib/informatics-checker/checker.sqlite3")
target = sqlite3.connect(sys.argv[1])
with target:
    source.backup(target)
target.close()
source.close()
PY
```

Копии нужно регулярно переносить за пределы сервера. Если сервер выйдет из строя, локальная копия на том же диске не поможет.

## Наводки модели на Mac

Модель не крутится на сервере. Проверяльщик ходит на Mac учителя через SSH-туннель, а Mac уже спрашивает облако. Пока туннель или облако молчат, ученик получает короткую строку вместо наводки. Вердикт тестов от модели не зависит. Контрольная этот адрес не вызывает.

Ключ облака лежит только на Mac в `secrets/mimo.env` (файл в gitignore). На сервер его не копируют. Туда попадает только `LLM_TOKEN` — пароль туннеля, не ключ модели.

```bash
# secrets/mimo.env
LLM_TOKEN=тот же токен, что на сервере
XAI_API_KEY=ключ с console.x.ai
CLOUD_MODEL=grok-4.7
CLOUD_REASONING=low
```

Шлюз слушает `127.0.0.1:8788` и пускает только `/api/chat`. Если `XAI_API_KEY` задан, запрос уходит в `https://api.x.ai/v1`, а ученику возвращается ответ в прежнем виде. Без ключа шлюз по-прежнему зовёт локальную Ollama.

```bash
set -a; source secrets/mimo.env; set +a
python -m checker.llm_gateway
ssh -N -R 127.0.0.1:8788:127.0.0.1:8788 root@77.90.25.82
```

На сервере в `/etc/informatics-checker.env` адрес не меняется:

```bash
LLM_URL=http://127.0.0.1:8788
LLM_MODEL=mimo-v2.6
LLM_TOKEN=тот же токен, что на Mac
```

После правки кода на сервере: `systemctl restart informatics-checker`. Mac при этом должен быть включён, шлюз и туннель — запущены. Сервер ждёт ответ до `LLM_TIMEOUT_SECONDS` (по умолчанию 40). Знакомые ошибки в коде (не то число из условия, потерянный return) по-прежнему разбирает сам проверяльщик, без облака. Облако говорит, когда такого правила нет: что не сходится с условием и одна идея, куда смотреть. Готовую программу оно не пишет.

## После изменений

```bash
cd /opt/informatics-checker
/opt/informatics-checker/.venv/bin/python -m compileall -q checker app.py
systemctl restart informatics-checker
curl -fsS http://127.0.0.1/health
```
