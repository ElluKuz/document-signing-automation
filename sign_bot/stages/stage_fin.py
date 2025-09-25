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

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup
)
from telegram.ext import (
    CommandHandler, CallbackQueryHandler, MessageHandler,
    filters, ConversationHandler, ContextTypes, Application
)
#import asyncio
from stages.stage_reminder import notify_new_doc


logger = logging.getLogger("pandadoc_bot")

# Conversation states
FIN_NAV, FIN_REASON = range(2)

CHANNEL_ID = int(os.getenv('CHANNEL_ID','-1000000000000'))

def get_db_connection():
    db_path = os.getenv('DB_PATH','./data/pandadoc.db')
    logger.info(f"[financial_stage] Using DB path={db_path}")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn

def check_user_access(telegram_id: int) -> bool:
    """Check if the user has the 'fin' status in the team table."""
    logger.info(f"[financial_stage] Checking access for Telegram ID: {telegram_id}")
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT status FROM team WHERE telegram_id=?", (telegram_id,))
    rows = cur.fetchall()
    conn.close()

    positions = [row["status"].lower() for row in rows]
    has_access = ('fin' in positions)
    logger.info(f"[financial_stage] Access check: user={telegram_id}, has_fin_access={has_access}")
    return has_access

def get_financial_requests() -> list:
    logger.info("[financial_stage] Fetching financial requests")
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT token, doc_type, doc_url, requestor, signatory, status, client, unit
          FROM doc_requests
         WHERE status IN ('approvedLVL1_needed_fin', 'approvedLVL2_needed_fin', 'approvedLVL1_done_oper')
    """)
    rows = cur.fetchall()
    conn.close()
    return [dict(row) for row in rows]

def set_status_comment(token: str, new_status: str, comment: str = None):
    logger.info(f"[financial_stage] set_status_comment: token={token}, status={new_status}, comment={comment}")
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
    logger.info(f"[financial_stage] AFTER UPDATE rowcount={cur.rowcount} for token={token} => {new_status}")
    conn.close()

# ------------------------------------------------------------------------
# Команда /fin_approval
# ------------------------------------------------------------------------
async def financial_approval_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    logger.info(f"[financial_approval_command] User {user_id} triggered /fin_approval.")

    if not check_user_access(user_id):
        logger.info(f"[financial_approval_command] User {user_id} does not have 'fin' access.")
        await update.message.reply_text("У вас нет прав для выполнения этой команды.")
        return ConversationHandler.END

    requests_list = get_financial_requests()
    if not requests_list:
        await update.message.reply_text("Нет заявок, ожидающих вашего согласования.")
        return ConversationHandler.END

    context.user_data['fin_requests'] = requests_list
    context.user_data['fin_index'] = 0

    await show_financial_request(update, context)
    return FIN_NAV

# ------------------------------------------------------------------------
# Callback-логика (листать/approve/reject)
# ------------------------------------------------------------------------
async def financial_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    if data == 'fin_next':
        context.user_data['fin_index'] += 1
        if context.user_data['fin_index'] >= len(context.user_data['fin_requests']):
            context.user_data['fin_index'] = 0
        await show_financial_request(update, context)
        return FIN_NAV

    elif data == 'fin_prev':
        context.user_data['fin_index'] -= 1
        if context.user_data['fin_index'] < 0:
            context.user_data['fin_index'] = len(context.user_data['fin_requests']) - 1
        await show_financial_request(update, context)
        return FIN_NAV

    elif data.startswith('fin_approve_'):
        token = data.split('_', 2)[2]
        request = next((req for req in context.user_data['fin_requests'] if req['token'] == token), None)

        if not request:
            await query.edit_message_text("Ошибка: заявка не найдена.")
            return ConversationHandler.END

        doc_type = request['doc_type']
        if doc_type == 'Payment confirmation':
            new_status = 'approvedALL_Founders_waiting'
        elif doc_type == 'Инвестиционный договор':
            new_status = 'approvedLVL1_done_fin'
        else:
            await query.edit_message_text("Неизвестный тип документа.")
            return FIN_NAV

        set_status_comment(token, new_status)
        # ===== NEW CODE HERE =====
        # Готовим данные для notify_new_doc
        doc_type   = request['doc_type']
        signatory  = request['signatory']
        client     = request['client']   or ""
        unit       = request['unit']     or ""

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
            logger.error(f"[fin_callback] notify_new_doc error: {e}")
        # =========================
        context.user_data['fin_requests'].remove(request)

        if context.user_data['fin_requests']:
            await show_financial_request(update, context)
            return FIN_NAV
        else:
            await query.edit_message_text("Все заявки обработаны.")
            return ConversationHandler.END

    elif data.startswith('fin_reject_'):
        token = data.split('_', 2)[2]
        context.user_data['fin_reject_token'] = token
        await query.edit_message_text("Укажите причину отказа.")
        return FIN_REASON

# ------------------------------------------------------------------------
# Reject: пользователь вводит причину (FIN_REASON)
# ------------------------------------------------------------------------
async def financial_reason_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    token = context.user_data.get('fin_reject_token')
    if not token:
        await update.message.reply_text("Ошибка: token не найден.")
        return ConversationHandler.END

    reason = update.message.text
    set_status_comment(token, 'rejected_fin', reason)

    request = next((req for req in context.user_data['fin_requests'] if req['token'] == token), None)
    if request:
        context.user_data['fin_requests'].remove(request)

        notification_text = (
            f"❌ Заявка отклонена финансовым отделом.\n\n"
            f"Тип документа: {request['doc_type']}\n"
            f"Клиент: {request['client']}\n"
            f"Объект: {request['unit']}\n"
            f"Причина отказа: {reason}\n"
            f"Ссылка: {request['doc_url']}"
        )
        try:
            await context.bot.send_message(chat_id=CHANNEL_ID, text=notification_text)
        except Exception as e:
            logger.error(f"Ошибка отправки уведомления: {e}")

    if context.user_data['fin_requests']:
        context.user_data['fin_index'] = 0
        await show_financial_request(update, context)
        return FIN_NAV
    else:
        await update.message.reply_text("Все заявки обработаны.")
        return ConversationHandler.END

# ------------------------------------------------------------------------
# Вывод одной заявки (как у опера, с красивыми иконками)
# ------------------------------------------------------------------------
async def show_financial_request(update_or_query, context: ContextTypes.DEFAULT_TYPE):
    requests = context.user_data['fin_requests']
    index = context.user_data['fin_index']
    req = requests[index]

    doc_type   = req['doc_type']
    client     = req['client'] or '—'
    unit       = req['unit'] or '—'
    doc_url    = req['doc_url'] or '—'
    requestor  = req.get('requestor', '—')
    signatory  = req.get('signatory', '—')

    text = (
        f"🔎 <b>Заявка {index + 1} из {len(requests)}</b>\n"
        f"📄 <b>Тип:</b> {doc_type}\n"
        f"👤 <b>Клиент:</b> {client}\n"
        f"🏢 <b>Объект:</b> {unit}\n\n"
        f"💼 <b>От кого:</b> {requestor}\n"
        f"💼 <b>Для кого:</b> {signatory}\n"
        f"🔗 <b>Ссылка:</b> {doc_url}\n\n"
        # Если хотите "доп.текст" (как "Документ требует согласования фин.отделом"), можно добавить:
        "Документ требует согласования фин.отделом. Пожалуйста, проверьте пеймент план и суммы в документе.\n"
        "Выберите действие:"
            )

    keyboard = [
        [
            InlineKeyboardButton("✅ Одобрить", callback_data=f"fin_approve_{req['token']}"),
            InlineKeyboardButton("❌ Отклонить", callback_data=f"fin_reject_{req['token']}")
        ],
        [
            InlineKeyboardButton("⬅️ Пред.", callback_data='fin_prev'),
            InlineKeyboardButton("➡️ След.", callback_data='fin_next')
        ]
    ]

    markup = InlineKeyboardMarkup(keyboard)

    # Проверяем, коллбэк или обычное сообщение
    if update_or_query.callback_query is not None:
        await update_or_query.callback_query.edit_message_text(
            text, parse_mode='HTML', reply_markup=markup
        )
    else:
        await update_or_query.message.reply_text(
            text, parse_mode='HTML', reply_markup=markup
        )

# ------------------------------------------------------------------------
# Регистрация
# ------------------------------------------------------------------------
def register_financial_handlers(application: Application):
    logger.info("[register_financial_handlers] Registering financial approval handlers.")
    conv_handler = ConversationHandler(
        entry_points=[CommandHandler("fin_menu", financial_approval_command)],
        states={
            FIN_NAV: [CallbackQueryHandler(financial_callback, pattern="^fin_")],
            FIN_REASON: [MessageHandler(filters.TEXT & ~filters.COMMAND, financial_reason_message)],
        },
        fallbacks=[],
        allow_reentry=True
    )
    application.add_handler(conv_handler)
