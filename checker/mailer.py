"""Mail a handed-in control paper to the teacher.

The mailbox password lives only in the server environment. The offline
program never sees it: it posts the same text to /api/control/report with a
separate write-only token, and this server sends the letter.
"""
from __future__ import annotations

import json
import os
import secrets
import smtplib
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
from email.message import EmailMessage
from pathlib import Path

from checker.control import BY_ID, PAPER_BODY_LIMIT

_FLUSH = threading.Lock()
REPORT_LIMIT = 400_000
# The text is character-limited, but the report reaches the server as UTF-8.
REPORT_BODY_LIMIT = PAPER_BODY_LIMIT


def _one_line(value: str) -> str:
    return " ".join(value.replace("\r", " ").replace("\n", " ").split())


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def report_token() -> str:
    return _env("CONTROL_REPORT_TOKEN")


def _addresses(raw: str) -> list[str]:
    found: list[str] = []
    for part in raw.replace(";", ",").split(","):
        item = part.strip()
        if item and item not in found:
            found.append(item)
    return found


def mail_settings() -> dict[str, str | int] | None:
    recipient = ", ".join(_addresses(_env("CONTROL_MAIL_TO")))
    password = _env("CONTROL_MAIL_PASSWORD")
    sender = _env("CONTROL_MAIL_FROM") or (recipient.split(",", 1)[0].strip() if recipient else "")
    host = _env("CONTROL_MAIL_HOST") or "smtp.mail.ru"
    raw_port = _env("CONTROL_MAIL_PORT") or "465"
    try:
        port = int(raw_port)
    except ValueError:
        port = 465
    if not recipient or not password or not sender:
        return None
    return {"to": recipient, "from": sender, "password": password, "host": host, "port": port}


def mail_configured() -> bool:
    return mail_settings() is not None


def _sending_allowed() -> bool:
    if _env("CHECKER_ENV").lower() == "test" and _env("CONTROL_MAIL_ENABLE_IN_TEST") != "1":
        return False
    return mail_configured()


def _answer_text(task: dict, raw: object) -> str:
    if task.get("parts") and isinstance(raw, list):
        raw = {part["key"]: item for part, item in zip(task["parts"], raw)}
    if task.get("parts") and isinstance(raw, dict):
        return "    ".join(f"{part['label']}: {raw.get(part['key'], '')}" for part in task["parts"])
    return "" if raw is None else str(raw)


def _mark_text(task: dict, item: dict) -> str:
    if item.get("code_issue") == "syntax":
        return "Не засчитано, ошибка синтаксиса"
    if item.get("needs_code"):
        return "Не засчитано, нет кода"
    parts = item.get("parts")
    if isinstance(parts, list) and task.get("parts"):
        bits = []
        for part, ok in zip(task["parts"], parts):
            bits.append(f"{part['label']}: {'верно' if ok else 'неверно'}")
        if item.get("ok"):
            return "Верно (" + ", ".join(bits) + ")"
        return "Неверно (" + ", ".join(bits) + ")"
    return "Верно" if item.get("ok") else "Неверно"


def report_text(name: str, result: dict, answers: dict, drafts: dict, bank: dict | None = None) -> str:
    verdict = "Сдал" if result.get("passed") else "Не сдал"
    lines = [
        "Контрольная",
        f"Ученик: {name}",
        "Сдано: " + time.strftime("%d.%m.%Y %H:%M"),
        f"Результат: {verdict}",
        f"Балл: {result.get('score', 0)} из {result.get('total', 0)} ({result.get('percent', 0)}%)",
        "",
    ]
    for index, item in enumerate(result.get("results") or [], start=1):
        task = (BY_ID if bank is None else bank).get(item.get("id"), {})
        draft = drafts.get(item.get("id")) if isinstance(drafts, dict) else None
        code = draft.get("code") if isinstance(draft, dict) and isinstance(draft.get("code"), str) else ""
        lines.append(f"{index}. {task.get('topic', '')} · {task.get('title', item.get('id', ''))}")
        lines.append("Ответ: " + (_answer_text(task, answers.get(item.get("id"), "")) or "—"))
        lines.append(_mark_text(task, item))
        lines.append("Код:")
        lines.append(code.strip() or "(кода нет)")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _smtp_send(host: str, port: int, use_ssl: bool, message: EmailMessage, user: str, password: str) -> None:
    context = ssl.create_default_context()
    if use_ssl:
        client = smtplib.SMTP_SSL(host, port, timeout=20, context=context)
    else:
        client = smtplib.SMTP(host, port, timeout=20)
    try:
        if not use_ssl:
            client.starttls(context=context)
        client.login(user, password)
        client.send_message(message)
    finally:
        try:
            client.quit()
        except Exception:
            try:
                client.close()
            except Exception:
                pass


def send_control_mail(name: str, text: str) -> None:
    settings = mail_settings()
    if settings is None:
        raise RuntimeError("почта не настроена")
    message = EmailMessage()
    message["From"] = str(settings["from"])
    message["To"] = str(settings["to"])
    message["Subject"] = "Контрольная — " + (_one_line(name)[:80] or "ученик")
    message.set_content(text, subtype="plain", charset="utf-8")
    host = str(settings["host"])
    port = int(settings["port"])
    user = str(settings["from"])
    password = str(settings["password"])
    try:
        _smtp_send(host, port, port == 465, message, user, password)
    except (OSError, smtplib.SMTPConnectError, smtplib.SMTPServerDisconnected):
        if port != 465:
            raise
        _smtp_send(host, 587, False, message, user, password)


def _note_failure(exc: Exception) -> None:
    kind = type(exc).__name__
    try:
        from checker.observability import log_event

        log_event("mail_fail", error=kind)
    except Exception:
        sys.stderr.write(f"control mail failed: {kind}\n")


def schedule_control_mail(name: str, text: str) -> None:
    """Send after the pupil already has a result. A mail failure does not change the grade."""
    if not _sending_allowed():
        return

    def _run() -> None:
        try:
            send_control_mail(name, text)
        except Exception as exc:
            _note_failure(exc)

    threading.Thread(target=_run, name="control-mail", daemon=True).start()


def ingest_report(got_token: str, payload: object) -> tuple[int, dict]:
    """Accept a paper from the offline program and send it."""
    expected = report_token()
    if not expected:
        return 404, {"detail": "Страница не найдена"}
    if not isinstance(got_token, str) or not secrets.compare_digest(got_token, expected):
        return 403, {"detail": "Некорректный запрос"}
    if not isinstance(payload, dict):
        return 400, {"detail": "Некорректный запрос"}
    name = payload.get("name")
    text = payload.get("text")
    if not isinstance(name, str) or not isinstance(text, str):
        return 400, {"detail": "Некорректный запрос"}
    if "\x00" in text or not text.strip() or len(text) > REPORT_LIMIT:
        return 400, {"detail": "Некорректный запрос"}
    if not _sending_allowed():
        return 503, {"detail": "Почта сейчас не настроена."}
    clean_name = _one_line(name)[:80] or "ученик"
    try:
        send_control_mail(clean_name, text)
    except Exception as exc:
        _note_failure(exc)
        return 503, {"detail": "Письмо сейчас не отправилось."}
    return 200, {"ok": True}


def enqueue_report(folder: Path, name: str, text: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"name": _one_line(name)[:80] or "ученик", "text": text[:REPORT_LIMIT]}
    path = folder / f"{time.strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(4)}.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)
    return path


def post_report(url: str, token: str, name: str, text: str, timeout: float = 30.0) -> int:
    body = json.dumps({"name": name, "text": text}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "X-Report-Token": token},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                return int(response.status)
            # A school network can return a login page with status 200.
            receipt = json.loads(response.read(4096))
            return 200 if isinstance(receipt, dict) and receipt.get("ok") is True else 0
    except urllib.error.HTTPError as exc:
        return int(exc.code)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return 0


def flush_outbox(folder: Path, url: str, token: str, timeout: float = 30.0) -> int:
    """Post queued papers. A sent file is removed. A network failure stays for the next try."""
    if not _FLUSH.acquire(blocking=False):
        return 0
    try:
        if not folder.is_dir() or not url or not token:
            return 0
        sent = 0
        for path in sorted(folder.glob("*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(payload, dict):
                continue
            status = post_report(
                url,
                token,
                str(payload.get("name") or ""),
                str(payload.get("text") or ""),
                timeout,
            )
            if status == 200:
                path.unlink(missing_ok=True)
                sent += 1
            elif status in {400, 413}:
                # Preserve the teacher's copy for manual recovery without
                # resubmitting a permanently invalid payload every 20 seconds.
                path.rename(path.with_suffix(".rejected"))
        return sent
    finally:
        _FLUSH.release()
