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
from typing import Dict, Any
from stages.stage_founders import sign_doc_in_background

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup
)
from telegram.ext import (
    CommandHandler, CallbackQueryHandler, MessageHandler,
    filters, ConversationHandler, ContextTypes, Application
)

# Вместо __name__ указываем тот же logger, что и в signingbot.py
logger = logging.getLogger("pandadoc_bot")

#import asyncio
from stages.stage_reminder import notify_new_doc

# Состояния ConversationHandler
OPERATION_NAVIGATION, OPERATION_REASON = range(2)

CHANNEL_ID = int(os.getenv('CHANNEL_ID','-1000000000000'))

def get_db_connection():
    db_path = os.getenv('DB_PATH','./data/pandadoc.db')
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn

def check_user_access(telegram_id: int) -> bool:
    """Проверяем, есть ли у пользователя status='operational' в таблице team."""
    logger.info(f"[operational] check_user_access: Проверяем доступ для Telegram ID: {telegram_id}")
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT status FROM team WHERE telegram_id=?", (telegram_id,))
    rows = cur.fetchall()
    conn.close()

    positions = [row["status"].lower() for row in rows]
    has_access = ('operational' in positions)
    logger.info(f"[operational] check_user_access: user={telegram_id}, has_oper_access={has_access}")
    return has_access

def get_oper_requests():
    """
    Возвращаем список заявок, которые ждут решения операдира:
      status in (
         'approvedLVL1_needed_operational',
         'approvedLVL1_done_fin',
         'approvedLVL1_done_law'
      )
    С включением полей client, unit.
    """
    logger.info("[operational] get_oper_requests: Ищем заявки, ожидающие операдира...")
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT 
            token, 
            doc_type, 
            doc_url, 
            requestor, 
            signatory, 
            status,
            client,
            unit
        FROM doc_requests
        WHERE status IN (
            'approvedLVL1_needed_operational',
            'approvedLVL1_done_fin',
            'approvedLVL1_done_law'
        )
    """)
    rows = cur.fetchall()
    conn.close()

    requests_list = []
    for row in rows:
        requests_list.append({
            "token":     row["token"],
            "doc_type":  row["doc_type"],
            "doc_url":   row["doc_url"],
            "requestor": row["requestor"],
            "signatory": row["signatory"],
            "status":    row["status"],
            "client":    row["client"],
            "unit":      row["unit"]
        })
    logger.info(f"[operational] get_oper_requests: Найдено {len(requests_list)} заявок.")
    return requests_list

def set_status_comment(token: str, new_status: str, comment: str = None):
    """Обновляем статус заявки + комментарий (причину отказа)."""
    logger.info(f"[operational] set_status_comment: token={token}, status={new_status}, comment={comment}")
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

def get_doc_info(token: str) -> Dict[str, Any]:
    """
    Вытаскиваем doc_type, doc_url, requestor, signatory, status, comment, client, unit
    для отображения в канале при отказе.
    """
    logger.info(f"[operational] get_doc_info: token={token}")
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT 
            doc_type, 
            doc_url, 
            requestor, 
            signatory, 
            status, 
            comment,
            client,
            unit
        FROM doc_requests
        WHERE token=?
    """, (token,))
    row = cur.fetchone()
    conn.close()
    if row:
        logger.info(f"[operational] get_doc_info: token={token} -> doc_type={row['doc_type']}")
        return dict(row)
    logger.info(f"[operational] get_doc_info: token={token} not found in DB!")
    return {}

async def oper_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    /oper — показать списки заявок (status in [...]).
    """
    user_id = update.effective_user.id
    logger.info(f"[oper_command] User {user_id} вызвал /oper")

    if not check_user_access(user_id):
        logger.info(f"[oper_command] user={user_id} не имеет статуса 'operational'. Отклоняем.")
        await update.message.reply_text("У вас нет прав для /oper (не 'operational').")
        return ConversationHandler.END

    requests_list = get_oper_requests()
    if not requests_list:
        logger.info(f"[oper_command] user={user_id}, заявок для опера нет. Выходим.")
        await update.message.reply_text("Нет заявок, ожидающих решения операционного директора.")
        return ConversationHandler.END

    logger.info(f"[oper_command] user={user_id}, найдено {len(requests_list)} заявок. Начинаем просмотр.")
    context.user_data['oper_requests'] = requests_list
    context.user_data['current_request_index'] = 0

    await show_current_request(update, context)
    return OPERATION_NAVIGATION

async def oper_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Обрабатываем кнопки «Одобрить», «Отклонить», «Следующая», «Предыдущая».
    """
    query = update.callback_query
    user_id = update.effective_user.id
    await query.answer()
    data = query.data
    logger.info(f"[oper_callback] user={user_id}, callback_data={data}")

    if data == 'oper_next':
        context.user_data['current_request_index'] += 1
        requests_list = context.user_data['oper_requests']
        if context.user_data['current_request_index'] >= len(requests_list):
            context.user_data['current_request_index'] = 0
        logger.info(f"[oper_callback] user={user_id} нажал 'oper_next'. index={context.user_data['current_request_index']}")
        await show_current_request(update, context)
        return OPERATION_NAVIGATION

    elif data == 'oper_prev':
        context.user_data['current_request_index'] -= 1
        requests_list = context.user_data['oper_requests']
        if context.user_data['current_request_index'] < 0:
            context.user_data['current_request_index'] = len(requests_list) - 1
        logger.info(f"[oper_callback] user={user_id} нажал 'oper_prev'. index={context.user_data['current_request_index']}")
        await show_current_request(update, context)
        return OPERATION_NAVIGATION

    elif data.startswith('oper_approve_'):
        token = data.split('_', 2)[2]
        logger.info(f"[oper_callback] user={user_id}, APPROVE token={token}")
        doc_info = get_doc_info(token)
        doc_type = doc_info.get("doc_type", "")
        status_before = doc_info.get("status", "")
        client = doc_info.get("client", "—")  # Клиент может быть пустым
        if doc_type == "Договор бронирования":
            # 1) Ставим статус «в процессе подписи»
            set_status_comment(token, "sign_in_progress")
            # 2) Запускаем асинхронную автоподпись подписания через sign_doc.py
            founder_name = doc_info.get("signatory", "")
            context.application.create_task(
                sign_doc_in_background(token, doc_info, founder_name, context)
            )
            # 3) Сообщаем в чат операдира, что всё сделано
            await query.edit_message_text(
                f"✅ Договор бронирования автоматически подписан ({founder_name})."
            )
            return ConversationHandler.END

        # Пример логики
        if doc_type == "Payment confirmation":
            new_status = "approvedLVL1_done_oper"
        else:
            new_status = "approvedALL_Founders_waiting"

        set_status_comment(token, new_status)
        updated_doc_info = get_doc_info(token)
        doc_type  = updated_doc_info.get("doc_type", "")
        signatory = updated_doc_info.get("signatory", "")
        client    = updated_doc_info.get("client", "")
        unit      = updated_doc_info.get("unit", "")

        try:
            context.application.create_task(
                notify_new_doc(
                    context, 
                    doc_type,
                    signatory,
                    client,
                    unit,
                    new_status
                )
            )
        except Exception as e:
            logger.error(f"[signing_bot] notify_new_doc error: {e}")

        # =========================
        idx = context.user_data['current_request_index']
        requests_list = context.user_data['oper_requests']
        requests_list.pop(idx)

        if requests_list:
            if idx >= len(requests_list):
                idx = 0
            context.user_data['current_request_index'] = idx
            logger.info(f"[oper_callback] APPROVE token={token}, doc_type={doc_type}, осталось {len(requests_list)} заявок.")
            await query.edit_message_text(
                f"Документ {doc_type} для {client} одобрен. Переходим к следующему…"
            )
            await show_current_request(update, context)
            return OPERATION_NAVIGATION
        else:
            logger.info(f"[oper_callback] APPROVE token={token}, doc_type={doc_type}, все заявки обработаны.")
            await query.edit_message_text(
                f"Документ {doc_type} для {client}  одобрен. Все заявки обработаны."
            )
            return ConversationHandler.END

    elif data.startswith('oper_reject_'):
        token = data.split('_', 2)[2]
        logger.info(f"[oper_callback] user={user_id}, REJECT token={token}, ждём причину.")
        context.user_data['reject_token'] = token
        await query.edit_message_text("Укажите причину отказа (сообщением).")
        return OPERATION_REASON

    else:
        logger.warning(f"[oper_callback] user={user_id}, неизвестное действие: {data}")
        await query.edit_message_text("Неизвестное действие.")
        return OPERATION_NAVIGATION

async def oper_reason_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Пользователь вводит причину отказа (статус='declined_oper').
    Отправляем сообщение в канал, где видны client, unit и т.д.
    """
    user_id = update.effective_user.id
    token = context.user_data.get('reject_token')
    if not token:
        logger.warning(f"[oper_reason_message] user={user_id}, reject_token потерялся. Отмена.")
        await update.message.reply_text("Token потерялся. Отмена.")
        return ConversationHandler.END

    reason = update.message.text
    logger.info(f"[oper_reason_message] user={user_id} вводит причину отклонения: token={token}, reason={reason}")
    set_status_comment(token, "declined_oper", comment=reason)

    # Получим инфо о документе (включая client, unit)
    doc_data = get_doc_info(token)
    doc_type = doc_data.get("doc_type", "?")
    requestor = doc_data.get("requestor", "?")
    signatory = doc_data.get("signatory", "?")
    doc_url = doc_data.get("doc_url", "?")
    client = doc_data.get("client", "?")
    unit = doc_data.get("unit", "?")

    channel_text = (
        f"❌ <b>Документ отклонён (операдир)</b>\n"
        f"<b>Тип:</b> {doc_type}\n"
        f"<b>Клиент:</b> {client}\n"
        f"<b>Детали:</b> {unit}\n\n"
        f"<b>Причина:</b> {reason}\n\n"
        f"<b>От кого:</b> {requestor}\n"
        f"<b>Для кого:</b> {signatory}\n"
        f"<b>Ссылка:</b> {doc_url}\n"
    )

    try:
        await context.bot.send_message(
            chat_id=CHANNEL_ID,
            text=channel_text,
            parse_mode='HTML'
        )
        logger.info(f"[oper_reason_message] user={user_id}, отправили в канал {CHANNEL_ID} инфо об отказе: token={token}")
    except Exception as e:
        logger.error(f"[oper_reason_message] Не удалось отправить в канал: {e}")

    idx = context.user_data['current_request_index']
    requests_list = context.user_data['oper_requests']
    if idx < len(requests_list):
        requests_list.pop(idx)

    if requests_list:
        if idx >= len(requests_list):
            idx = 0
        context.user_data['current_request_index'] = idx
        logger.info(f"[oper_reason_message] user={user_id}, отклонён token={token}, ещё есть заявки.")
        await update.message.reply_text(
            f"Документ (тип: {doc_type}) отклонён. Причина: {reason}\nПереходим к следующему…"
        )
        await show_current_request(update, context)
        return OPERATION_NAVIGATION
    else:
        logger.info(f"[oper_reason_message] user={user_id}, отклонён token={token}, все заявки обработаны.")
        await update.message.reply_text(
            f"Документ (тип: {doc_type}) отклонён. Причина: {reason}\nВсе заявки обработаны."
        )
        return ConversationHandler.END

async def oper_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    logger.info(f"[oper_cancel] user={user_id} отменил операцию. Очищаем user_data.")
    await update.message.reply_text("Операция отменена.")
    context.user_data.clear()
    return ConversationHandler.END

async def show_current_request(update_or_query, context: ContextTypes.DEFAULT_TYPE):
    """
    Показывает текущую заявку (с полями client, unit).
    """
    user_id = update_or_query.effective_user.id
    requests_list = context.user_data['oper_requests']
    idx = context.user_data['current_request_index']
    req = requests_list[idx]

    doc_type = req["doc_type"]
    status_before = req["status"]
    requestor = req["requestor"]
    signatory = req["signatory"]
    doc_url = req["doc_url"]
    client = req["client"] or "—"
    unit = req["unit"] or "—"

    logger.info(f"[show_current_request] user={user_id}, idx={idx}, token={req['token']}, doc_type={doc_type}")

    additional_text = ""
    # Пример: разные статусы → доп.информация
    if status_before == "approvedLVL1_done_fin" and doc_type == "Инвестиционный договор":
        additional_text = "Инвест договор уже проверен фин.отделом. Теперь операдир."
    elif status_before == "approvedLVL1_done_law" and doc_type == "Договор с третьими лицами (подряда)":
        additional_text = "Договор подряда уже проверен юристами. Теперь операдир."
    elif doc_type in ["Договор бронирования", "Информационное письмо", "Агентский"]:
        additional_text = "Документ требует согласования операдиром."

    text = (
        f"🔎 <b>Заявка {idx+1} из {len(requests_list)}</b>\n"
        f"📄 <b>Тип:</b> {doc_type}\n"
        f"👤 <b>Клиент:</b> {client}\n"
        f"🏢 <b>Детали:</b> {unit}\n\n"
        f"💼 <b>От кого:</b> {requestor}\n"
        f"💼 <b>Для кого:</b> {signatory}\n"
        f"🔗 <b>Ссылка:</b> {doc_url}\n\n"
        f"{additional_text}\n\n"
        "Выберите действие:"
    )

    keyboard = [
        [
            InlineKeyboardButton("✅ Одобрить",  callback_data=f"oper_approve_{req['token']}"),
            InlineKeyboardButton("❌ Отклонить", callback_data=f"oper_reject_{req['token']}")
        ],
        [
            InlineKeyboardButton("⬅️ Предыдущая", callback_data='oper_prev'),
            InlineKeyboardButton("➡️ Следующая",  callback_data='oper_next')
        ]
    ]
    markup = InlineKeyboardMarkup(keyboard)

    # Логируем, какую заявку показываем
    logger.info(f"[show_current_request] user={user_id}, text_len={len(text)}, token={req['token']}")

    # Если это коллбэк, делаем edit_message_text, иначе reply_text
    if getattr(update_or_query, 'callback_query', None):
        await update_or_query.callback_query.edit_message_text(
            text, parse_mode='HTML', reply_markup=markup
        )
    else:
        await update_or_query.message.reply_text(
            text, parse_mode='HTML', reply_markup=markup
        )

def register_operational_handlers(application: Application):
    """
    Регистрируем ConversationHandler для операдира.
    """
    logger.info("[register_operational_handlers] Регистрация хендлера /oper для операционного директора.")
    conv_handler = ConversationHandler(
        entry_points=[CommandHandler("oper", oper_command)],
        states={
            OPERATION_NAVIGATION: [
                CallbackQueryHandler(oper_callback, pattern="^oper_")
            ],
            OPERATION_REASON: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, oper_reason_message)
            ],
        },
        fallbacks=[CommandHandler("cancel", oper_cancel)],
        allow_reentry=True
    )
    application.add_handler(conv_handler)
