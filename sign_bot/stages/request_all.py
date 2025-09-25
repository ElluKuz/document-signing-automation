import os
import os
import os
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import logging
import os
import sqlite3
import datetime
import calendar
import csv
import io

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ConversationHandler, ContextTypes, filters
)

# Вместо __name__ используем "pandadoc_bot", чтобы логи писались в общий файл
logger = logging.getLogger("pandadoc_bot")

# Состояние ConversationHandler
REQUEST_ALL_CHOOSING_MONTH = range(1)

def get_db_connection():
    db_path = os.getenv('DB_PATH','./data/pandadoc.db')
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn

def check_founder_access(telegram_id: int) -> bool:
    """
    Проверяем, есть ли у пользователя status='founder'.
    Логируем результат.
    """
    logger.info(f"[founder_all] check_founder_access: user_id={telegram_id}")
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT status FROM team WHERE telegram_id=?", (telegram_id,))
    rows = cur.fetchall()
    conn.close()

    statuses = [r["status"].lower() for r in rows]
    is_founder = ('founder' in statuses)
    logger.info(f"[founder_all] user_id={telegram_id}, is_founder={is_founder}")
    return is_founder

def get_month_and_year_for_selection(selection: str):
    """
    Возвращает (month_int, year_int) для 'current' или 'previous'.
    """
    now = datetime.datetime.now()
    if selection == "current":
        return (now.month, now.year)
    else:
        # previous
        if now.month == 1:
            return (12, now.year - 1)
        else:
            return (now.month - 1, now.year)

def filter_requests_by_mm_yyyy(month: int, year: int):
    """
    Поскольку в БД create_date хранится как 'DD/MM/YYYY',
    используем substr(create_date,4,2) и substr(create_date,7,4).
    """
    mm_str = f"{month:02d}"
    yyyy_str = str(year)

    logger.info(f"[founder_all] filter_requests_by_mm_yyyy: month={mm_str}, year={yyyy_str}")
    conn = get_db_connection()
    cur = conn.cursor()
    query = """
        SELECT 
            token, 
            doc_type, 
            doc_url, 
            requestor, 
            signatory, 
            status,
            client, 
            unit,
            create_date
          FROM doc_requests
         WHERE substr(create_date,4,2) = ?
           AND substr(create_date,7,4) = ?
         ORDER BY create_date
    """
    cur.execute(query, [mm_str, yyyy_str])
    rows = cur.fetchall()
    conn.close()

    records = [dict(r) for r in rows]
    logger.info(f"[founder_all] filter_requests_by_mm_yyyy: found {len(records)} records.")
    return records

def select_all_requests():
    """
    Выбираем все записи из doc_requests (без фильтра), 
    отсортированные по create_date (или по id, если нужно).
    """
    logger.info("[founder_all] select_all_requests: Запрашиваем все записи из doc_requests...")
    conn = get_db_connection()
    cur = conn.cursor()
    query = """
        SELECT 
            token, 
            doc_type, 
            doc_url, 
            requestor, 
            signatory, 
            status,
            client, 
            unit,
            create_date
          FROM doc_requests
         ORDER BY create_date
    """
    rows = cur.execute(query).fetchall()
    conn.close()

    records = [dict(r) for r in rows]
    logger.info(f"[founder_all] select_all_requests: total {len(records)} records found.")
    return records

def create_csv(records):
    """
    Генерируем CSV-строку. 
    Переставляем порядок полей вручную.
    """
    logger.info(f"[founder_all] create_csv: preparing CSV for {len(records)} records.")
    output = io.StringIO()
    if records:
        desired_order = [
            "create_date",
            "signatory",
            "token",
            "doc_type",
            "doc_url",
            "requestor",
            "status",
            "client",
            "unit"
        ]
        writer = csv.DictWriter(
            output, 
            fieldnames=desired_order, 
            delimiter=';',
            extrasaction='ignore',
            restval=''
        )
        writer.writeheader()
        writer.writerows(records)
    return output.getvalue()

# ------------------------- Этапы convo -------------------------
async def founder_all_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    logger.info(f"[founder_all_command] user={user_id} вызвал /founder_all.")

    if not check_founder_access(user_id):
        logger.info(f"[founder_all_command] user={user_id} не имеет status='founder'. Отказ.")
        await update.message.reply_text("У вас нет прав (не 'founder').")
        return ConversationHandler.END

    # Три кнопки: текущий месяц, прошлый месяц, все заявки
    keyboard = [
        [
            InlineKeyboardButton("Текущий месяц", callback_data="all_current"),
            InlineKeyboardButton("Прошлый месяц", callback_data="all_previous")
        ],
        [
            InlineKeyboardButton("Все заявки", callback_data="all_any")
        ]
    ]
    await update.message.reply_text(
        "<b>Отчет для фаундеров:</b> выберите период:",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode='HTML'
    )
    return REQUEST_ALL_CHOOSING_MONTH

async def founder_all_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    await query.answer()
    data = query.data
    logger.info(f"[founder_all_callback] user={user_id}, callback_data={data}")

    if data == "all_current":
        selection = "current"
        period_name = "текущий"
        month_int, year_int = get_month_and_year_for_selection(selection)
        records = filter_requests_by_mm_yyyy(month_int, year_int)
    elif data == "all_previous":
        selection = "previous"
        period_name = "прошлый"
        month_int, year_int = get_month_and_year_for_selection(selection)
        records = filter_requests_by_mm_yyyy(month_int, year_int)
    else:
        # "all_any" => все заявки
        period_name = "все"
        records = select_all_requests()

    logger.info(f"[founder_all_callback] user={user_id}, period={period_name}, records={len(records)}")

    await query.edit_message_text("⌛ Формируем отчет, подождите...")

    if not records:
        logger.info(f"[founder_all_callback] user={user_id}, period={period_name}, нет записей.")
        await query.edit_message_text(f"За выбранный период ({period_name}) заявок не найдено.")
        return ConversationHandler.END

    csv_data = create_csv(records)
    filename = f"founders_report_{period_name}.csv"

    try:
        if period_name in ["текущий", "прошлый"]:
            caption_text = f"Отчет за {period_name} месяц"
        else:
            caption_text = "Отчет по всем заявкам"

        await context.bot.send_document(
            chat_id=update.effective_chat.id,
            document=io.BytesIO(csv_data.encode('utf-8-sig')),
            filename=filename,
            caption=caption_text,
        )
        logger.info(f"[founder_all_callback] user={user_id}, отправлен CSV, filename={filename}")
        await query.edit_message_text("Отчет сформирован и отправлен.")
    except Exception as e:
        logger.error(f"[founder_all] Ошибка при отправке CSV: {e}")
        await query.edit_message_text("Произошла ошибка при отправке отчета.")

    return ConversationHandler.END

# ------------------------- Регистрируем хендлер -------------------------
def register_request_all_handlers(application: Application):
    logger.info("[register_request_all_handlers] Регистрируем /founder_all convo-hendler.")
    conv_handler = ConversationHandler(
        entry_points=[CommandHandler("founder_all", founder_all_command)],
        states={
            REQUEST_ALL_CHOOSING_MONTH: [
                CallbackQueryHandler(founder_all_callback, pattern="^all_")
            ],
        },
        fallbacks=[],
        allow_reentry=True
    )
    application.add_handler(conv_handler)
