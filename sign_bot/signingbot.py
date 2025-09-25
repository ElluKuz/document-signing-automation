import os
import os
import os
import os
import os
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from stages.stage_reminder import notify_new_doc

import sys
import telegram
print("Python executable:", sys.executable)
print("sys.path:", sys.path)
print("telegram module file:", telegram.__file__)

import os
import logging
import sqlite3
import threading
import subprocess
from typing import Dict, Any, Optional

import asyncio
from telegram import Update
from telegram.ext import (
    ApplicationBuilder, Application,
    CommandHandler, ContextTypes,
    CallbackQueryHandler, MessageHandler,
    ConversationHandler, filters, JobQueue
)
# Импортируем вашу notify_new_doc (для обычных стадий) из stage_reminder
#from stages.stage_reminder import notify_new_doc

import flask
import datetime

# ====================== КАСТОМНАЯ НАСТРОЙКА ЛОГИРОВАНИЯ ======================
LOGS_DIR = "/home/loyo/projects/pandadoc_automation/sign_bot/logs"
os.makedirs(LOGS_DIR, exist_ok=True)

logger = logging.getLogger("pandadoc_bot")
logger.setLevel(logging.INFO)

log_file_path = os.path.join(LOGS_DIR, "pandadoc_signing.log")
file_handler = logging.FileHandler(log_file_path, mode="a", encoding="utf-8")
file_formatter = logging.Formatter(
    "%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
file_handler.setFormatter(file_formatter)
file_handler.setLevel(logging.INFO)
logger.addHandler(file_handler)

# Отключаем подробные логи httpx, telegram
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("telegram").setLevel(logging.WARNING)
logging.getLogger("telegram.ext").setLevel(logging.WARNING)

logger.info("=== Starting signingbot with custom logging ===")
logger.info(f"Logs will be written to: {log_file_path}")

# =============================================================================

# Импорт стадий согласования
from stages.stage_operational import register_operational_handlers
from stages.stage_founders import register_founder_mine_handlers
from stages.request_all import register_request_all_handlers
from stages.stage_pending import register_pending_handlers

# Импорт стадии фин.согласования
from stages.stage_fin import register_financial_handlers

# Импорт логики напоминаний
from stages.stage_reminder import (
    check_pending_threshold,
    daily_evening_reminder
)

# Импорт команды /start (если есть)
from stages.start_command import register_start_handlers

# Переименуем logger для единообразия
signing_logger = logger

# ------------------------------------------------------------------------------
# BOT TOKEN и пути
# ------------------------------------------------------------------------------
BOT_TOKEN = os.getenv('BOT_TOKEN','TEST_TOKEN')

DB_PATH = os.getenv('DB_PATH','./data/pandadoc.db')
DOC_CHECKER_TOKEN = os.getenv('DOC_CHECKER_TOKEN','CHANGE_ME')

FOUNDERS_CH = os.getenv('FOUNDERS_CHANNEL','https://t.me/your_founders_channel')

# Flask-приложение
app_flask = flask.Flask(__name__)
tg_app: Application = None  # Глобальная переменная PTB-приложения

# Временное хранилище заявок, пришедших от doc_checker
pending_requests: Dict[str, Dict[str, Any]] = {}

# ------------------------------------------------------------------------------
# DB Helpers
# ------------------------------------------------------------------------------
def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def set_status_comment(token: str, new_status: str, comment: Optional[str] = None):
    conn = get_db_connection()
    cur = conn.cursor()
    if comment:
        cur.execute("""
            UPDATE doc_requests
               SET status=?,
                   comment=?
             WHERE token=?
        """, (new_status, comment, token))
    else:
        cur.execute("""
            UPDATE doc_requests
               SET status=?
             WHERE token=?
        """, (new_status, token))
    conn.commit()
    conn.close()
    signing_logger.info(f"[signing_bot] Updated token={token}, status={new_status}, comment={comment}")

def get_doc_info(token: str) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT doc_type, doc_url, requestor, signatory, status
          FROM doc_requests
         WHERE token=?
    """, (token,))
    row = cur.fetchone()
    conn.close()
    if row:
        return {
            "doc_type":   row["doc_type"],
            "doc_url":    row["doc_url"],
            "requestor":  row["requestor"],
            "signatory":  row["signatory"],
            "status":     row["status"]
        }
    return None

# ------------------------------------------------------------------------------
# Job-функция для оповещений
# ------------------------------------------------------------------------------
async def job_notify_new_doc(context: ContextTypes.DEFAULT_TYPE):
    """
    Функция, которую JobQueue вызывает в event loop PTB.
    Получает из context.job.data данные и вызывает await notify_new_doc(...).
    """
    data = context.job.data
    doc_type   = data.get("doc_type", "")
    signatory  = data.get("signatory", "")
    client     = data.get("client", "")
    unit       = data.get("unit", "")
    new_status = data.get("new_status", "")

    await notify_new_doc(
        context,
        doc_type,
        signatory,
        client,
        unit,
        new_status
    )

# ------------------------------------------------------------------------------
# Flask endpoint (doc_checker -> /oper_approve)
# ------------------------------------------------------------------------------
@app_flask.route("/oper_approve", methods=["POST"])
def route_oper_approve():
    """
    doc_checker.py шлёт сюда заявку со status='applied'.
    Логика: выставить нужный status, а уведомление отправить через JobQueue.
    """
    auth_token = flask.request.headers.get("X-Auth-Token", "")
    if auth_token != DOC_CHECKER_TOKEN:
        return flask.jsonify({"error": "Unauthorized"}), 401

    data = flask.request.json
    if not data:
        return flask.jsonify({"error": "No JSON"}), 400

    token     = data.get("token")
    doc_type  = data.get("doc_type")
    doc_url   = data.get("doc_url")
    requestor = data.get("requestor")
    signatory = data.get("signatory")
    client    = data.get("client", "")
    unit      = data.get("unit", "")

    if not token:
        return flask.jsonify({"error": "Missing token"}), 400

    # Сохраняем
    doc_info = {
        "doc_type": doc_type,
        "doc_url": doc_url,
        "requestor": requestor,
        "signatory": signatory,
        "client": client,
        "unit": unit,
        "status": "applied"
    }
    pending_requests[token] = doc_info

    # Решаем статус - УПРОЩЕННАЯ ЛОГИКА БЕЗ ПРЕДПРОВЕРКИ
    if doc_type == "Инвестиционный договор":
        first_stage_status = "approvedLVL1_needed_fin"  # сразу на фин.директора
    else:
        first_stage_status = "approvedLVL1_needed_operational"  # сразу на операдира

    set_status_comment(token, first_stage_status)
    signing_logger.info(f"[signing_bot] Assigned doc_type={doc_type} -> status={first_stage_status}")

    # Сформируем payload для job
    job_payload = {
        "doc_type": doc_type,
        "signatory": signatory,
        "client": client,
        "unit": unit,
        "new_status": first_stage_status
    }

    # Запускаем job на 0-секундном таймере (т.е. сразу)
    tg_app.job_queue.run_once(
        job_notify_new_doc,
        when=0,
        data=job_payload
    )

    return flask.jsonify({"status": "ok"})

# ------------------------------------------------------------------------------
# Команда /cancel
# ------------------------------------------------------------------------------
async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Рестарт бота. Все ваши действия сброшены.")
    return ConversationHandler.END

# ------------------------------------------------------------------------------
# Подвисшие подписи
# ------------------------------------------------------------------------------
def resume_sign_inprogress():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT token, doc_url, signatory
          FROM doc_requests
         WHERE status='sign_in_progress'
    """)
    rows = cur.fetchall()
    conn.close()

    if not rows:
        signing_logger.info("resume_sign_inprogress: Нет зависших документов")
        return

    signing_logger.info(f"resume_sign_inprogress: Найдено {len(rows)} зависших документов...")
    for row in rows:
        token  = row["token"]
        signatory = row["signatory"]
        doc_url = row["doc_url"] or ""
        if not doc_url:
            signing_logger.warning(f"resume_sign_inprogress: У token={token} нет doc_url. Пропускаем.")
            continue
        signing_logger.info(f"--> Повторная подпись {token} {doc_url}")
        cmd = ["python3", "/home/loyo/projects/pandadoc_automation/sign_doc.py", doc_url, signatory]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, check=True)
            signing_logger.info(f"--> sign_doc.py OK {token}, stdout:\n{result.stdout}")
            set_status_comment(token, "signed_success")
        except subprocess.CalledProcessError as e:
            signing_logger.error(f"--> sign_doc.py ERROR {token}:\n{e.stderr}")
            set_status_comment(token, "sign_error", e.stderr)

# ------------------------------------------------------------------------------
# build_app()
# ------------------------------------------------------------------------------
def build_app() -> Application:
    # Создаём приложение PTB
    app = ApplicationBuilder().token(BOT_TOKEN).build()

    # Регистрируем хендлеры (стадии, /start, и т.п.)
    register_start_handlers(app)
    app.add_handler(CommandHandler("cancel", cmd_cancel))

    # Стадии
    #register_predproverka_handlers(app)
    register_operational_handlers(app)
    register_financial_handlers(app)
    register_founder_mine_handlers(app)
    register_request_all_handlers(app)
    register_pending_handlers(app)

    # Периодические задачи для напоминаний
    app.job_queue.run_repeating(
        check_pending_threshold, interval=3600, first=30
    )
    app.job_queue.run_daily(
        daily_evening_reminder, time=datetime.time(hour=11, minute=0), days=(0,1,2,3,4,5,6)
    )

    # Проверка на "зависшие" документы
    resume_sign_inprogress()

    return app

def run_flask():
    signing_logger.info("Запуск Flask на 0.0.0.0:5001")
    app_flask.run(host="0.0.0.0", port=5001, debug=False)

def main():
    global tg_app
    tg_app = build_app()

    # Запускаем Flask в отдельном потоке
    thr = threading.Thread(target=run_flask, daemon=True)
    thr.start()

    signing_logger.info("Запуск run_polling()...")
    # Запускаем основной event loop PTB
    tg_app.run_polling()

if __name__ == "__main__":
    main()
