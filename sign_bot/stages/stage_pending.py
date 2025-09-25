import os
import os
import os
import os
import os
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import logging
import os
import sqlite3
import csv
import io

from typing import Dict, Any, List

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    ContextTypes
)

# Импортируем функцию из stage_reminder.py:
from stages.stage_reminder import remind_all_waiters

# Вместо __name__ используем "pandadoc_bot", чтобы писать в общий лог
logger = logging.getLogger("pandadoc_bot")

# Статусы, которые считаем «ожидающими решения»
OPER_STATUS = "approvedLVL1_needed_operational"
FIN_STATUS  = "approvedLVL1_needed_fin"
FOUNDERS_STATUS = "approvedALL_Founders_waiting"

def get_db_connection():
    db_path = os.getenv('DB_PATH','./data/pandadoc.db')
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn

def is_allowed_user(telegram_id: int) -> bool:
    """
    Разрешаем команду /pending, если пользователь либо
    status='founder', либо status='operational'.
    """
    logger.info(f"[pending] is_allowed_user: Checking user_id={telegram_id}")
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT status FROM team WHERE telegram_id=?", (telegram_id,))
    rows = cur.fetchall()
    conn.close()

    if not rows:
        logger.info(f"[pending] is_allowed_user: user_id={telegram_id} not found in DB => False")
        return False
    
    statuses = [r["status"].lower() for r in rows]
    allowed = ('founder' in statuses) or ('operational' in statuses)
    logger.info(f"[pending] user_id={telegram_id}, statuses={statuses}, allowed={allowed}")
    return allowed

def get_counts_for_pending():
    """
    Возвращает кортеж (count_oper, count_fin, dict_signatory_counts).
      - count_oper = кол-во заявок oper
      - count_fin  = кол-во заявок fin
      - dict_signatory_counts = { "Елена": 5, "Олег": 2, ... }
    """
    logger.info("[pending] get_counts_for_pending: запросим все pending статусы...")
    conn = get_db_connection()
    cur = conn.cursor()

    # Кол-во для опера
    cur.execute(f"SELECT COUNT(*) AS c FROM doc_requests WHERE status='{OPER_STATUS}'")
    count_oper = cur.fetchone()["c"]

    # Кол-во для фин
    cur.execute(f"SELECT COUNT(*) AS c FROM doc_requests WHERE status='{FIN_STATUS}'")
    count_fin = cur.fetchone()["c"]

    # Группировка по signatory для FOUNDERS_STATUS
    cur.execute(f"""
        SELECT signatory, COUNT(*) AS cnt
          FROM doc_requests
         WHERE status='{FOUNDERS_STATUS}'
         GROUP BY signatory
    """)
    rows = cur.fetchall()
    conn.close()

    dict_signatory_counts = {}
    for row in rows:
        signatory = row["signatory"] or "—"  # если пусто
        dict_signatory_counts[signatory] = row["cnt"]

    logger.info(f"[pending] get_counts_for_pending: oper={count_oper}, fin={count_fin}, founders={dict_signatory_counts}")
    return (count_oper, count_fin, dict_signatory_counts)

def pending_build_text(count_oper: int, count_fin: int, signatory_counts: Dict[str,int]) -> str:
    """
    Формируем текст о текущем количестве заявок, доступных для разных ролей.
    """
    lines = []
    lines.append("Сейчас решения ожидает несколько заявок:\n")
    lines.append(f"• Операционный директор – {count_oper} заявок")
    lines.append(f"• Финансовый отдел – {count_fin} заявок")

    for signatory, cnt in signatory_counts.items():
        lines.append(f"• {signatory} – {cnt} заявок")

    lines.append("\nВы можете:")
    lines.append("• Напомнить (скинуть уведомление)")
    lines.append("• Посмотреть (выгрузить CSV)")

    text = "\n".join(lines)
    logger.info(f"[pending] pending_build_text -> text_len={len(text)}")
    return text

async def pending_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    /pending — показывает, сколько заявок на каждом уровне (oper, fin, founders).
    Доступна фаундерам и операторам.
    """
    user_id = update.effective_user.id
    logger.info(f"[pending_command] user={user_id} вызвал /pending.")

    if not is_allowed_user(user_id):
        logger.info(f"[pending_command] user={user_id}, нет прав (не founder/operational).")
        await update.message.reply_text(
            "У вас нет прав на /pending (доступно только 'founder' или 'operational')."
        )
        return

    count_oper, count_fin, sign_counts = get_counts_for_pending()
    text = pending_build_text(count_oper, count_fin, sign_counts)

    # inline-кнопки:
    keyboard = [
        [
            InlineKeyboardButton("Напомнить", callback_data="pending_remind"),
            InlineKeyboardButton("Посмотреть", callback_data="pending_view")
        ]
    ]
    logger.info(f"[pending_command] user={user_id}, oper={count_oper}, fin={count_fin}, founders={sign_counts}")
    await update.message.reply_text(
        text, 
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

async def pending_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Обработка inline-кнопок "Напомнить" / "Посмотреть".
    """
    query = update.callback_query
    user_id = update.effective_user.id
    await query.answer()

    data = query.data
    logger.info(f"[pending_callback] user={user_id}, data={data}")

    if data == "pending_remind":
        # вызывем remind_all_waiters(context)
        logger.info(f"[pending_callback] user={user_id}, нажал 'Напомнить'. Вызываем remind_all_waiters.")
        await remind_all_waiters(context)
        # говорим пользователю, что всё отправлено
        await query.edit_message_text("Оповещения всем отправлены!")
        return

    elif data == "pending_view":
        logger.info(f"[pending_callback] user={user_id}, нажал 'Посмотреть'. Формируем CSV...")
        csv_data = build_pending_csv()
        if not csv_data:
            logger.info(f"[pending_callback] user={user_id}, нет заявок, статус in (oper,fin,founders).")
            await query.edit_message_text("Нет заявок в ожидании.")
            return

        try:
            await context.bot.send_document(
                chat_id=update.effective_chat.id,
                document=io.BytesIO(csv_data.encode('utf-8-sig')),
                filename="pending_requests.csv",
                caption="Заявки, ожидающие решения на каком-либо уровне"
            )
            logger.info(f"[pending_callback] user={user_id}, CSV отправлен.")
            await query.edit_message_text("Список заявок отправлен.")
        except Exception as e:
            logger.error(f"[pending_view] Ошибка при отправке CSV: {e}")
            await query.edit_message_text("Произошла ошибка при отправке отчёта.")
    else:
        logger.warning(f"[pending_callback] user={user_id}, неизвестная кнопка: {data}")
        await query.edit_message_text("Неизвестная кнопка.")

def build_pending_csv() -> str:
    """
    Формирует CSV со всеми заявками, где status in (oper, fin, founders).
    """
    logger.info("[build_pending_csv] Составляем CSV для статусов oper/fin/founders.")
    conn = get_db_connection()
    cur = conn.cursor()
    query = f"""
        SELECT 
            token, doc_type, doc_url, 
            requestor, signatory, status,
            client, unit, create_date
          FROM doc_requests
         WHERE status IN ('{OPER_STATUS}','{FIN_STATUS}','{FOUNDERS_STATUS}')
         ORDER BY create_date
    """
    rows = cur.execute(query).fetchall()
    conn.close()

    if not rows:
        logger.info("[build_pending_csv] Нет заявок в ожидании, возвращаем пустую строку.")
        return ""

    records = [dict(r) for r in rows]
    logger.info(f"[build_pending_csv] Найдено {len(records)} заявок, формируем CSV...")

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
    output = io.StringIO()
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

def register_pending_handlers(application: Application):
    """
    Регистрируем команду /pending и inline-кнопки "Напомнить"/"Посмотреть".
    """
    logger.info("[register_pending_handlers] Регистрируем /pending handlers.")
    application.add_handler(CommandHandler("pending", pending_command))
    application.add_handler(CallbackQueryHandler(pending_callback, pattern="^pending_"))
