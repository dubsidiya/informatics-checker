# Развёртывание Informatics Checker

## Сервер

- ОС: Ubuntu 24.04 LTS
- Ресурсы: 2 vCPU, 4 GB RAM, примерно 69 GB диска
- Адрес: `http://77.90.25.82`
- Python: 3.13
- Приложение слушает только `127.0.0.1:8765`, снаружи открыт порт 80 через Nginx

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
curl http://77.90.25.82/health
```

Проверка Nginx:

```bash
nginx -t
systemctl reload nginx
```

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

- Firewall разрешает только порты `22/tcp` и `80/tcp`.
- Вход по SSH пока по паролю. Пароль и пин учителя в git не хранятся.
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
