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
import subprocess
import asyncio

from typing import Dict, Any, List

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    filters, ConversationHandler, ContextTypes
)

# Вместо __name__ — используем тот же логгер "pandadoc_bot", что и в signingbot.py
logger = logging.getLogger("pandadoc_bot")

# Состояния ConversationHandler:
FOUNDER_NAV, FOUNDER_REASON = range(2)

CHANNEL_ID = int(os.getenv('CHANNEL_ID','-1000000000000'))

# ------------------------- DB helpers -------------------------
def get_db_connection():
    db_path = os.getenv('DB_PATH','./data/pandadoc.db')
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn

def get_founder_name(telegram_id: int) -> str:
    logger.info(f"[founder_mine] get_founder_name: Checking founder for user_id={telegram_id}")
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT name
          FROM team
         WHERE telegram_id=?
           AND status='founder'
         LIMIT 1
    """, (telegram_id,))
    row = cur.fetchone()
    conn.close()

    founder_name = row["name"] if row else ""
    logger.info(f"[founder_mine] get_founder_name: user_id={telegram_id}, founder_name='{founder_name}'")
    return founder_name

def set_status_comment(token: str, new_status: str, comment: str = None):
    logger.info(f"[founder_mine] set_status_comment: token={token}, status={new_status}, comment={comment}")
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
    logger.info(f"[founder_mine] get_doc_info: token={token}")
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT doc_type, doc_url, requestor, signatory, status, comment,
               client, unit
          FROM doc_requests
         WHERE token=?
    """, (token,))
    row = cur.fetchone()
    conn.close()
    if row:
        logger.info(f"[founder_mine] get_doc_info: token={token}, doc_type={row['doc_type']}")
        return dict(row)
    logger.warning(f"[founder_mine] get_doc_info: token={token} not found in DB.")
    return {}

def get_founder_requests(founder_name: str) -> List[Dict[str, Any]]:
    logger.info(f"[founder_mine] get_founder_requests: founder_name='{founder_name}'")
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT 
            token, doc_type, doc_url, requestor, signatory, status,
            client, unit
          FROM doc_requests
         WHERE status='approvedALL_Founders_waiting'
           AND signatory=?
    """, (founder_name,))
    rows = cur.fetchall()
    conn.close()

    requests_list = [dict(r) for r in rows]
    logger.info(f"[founder_mine] get_founder_requests: founder_name='{founder_name}', found={len(requests_list)}")
    return requests_list

# ------------------------- Асинхронная фоновая подпись -------------------------
async def sign_doc_in_background(
    token: str, doc_info: Dict[str, Any],
    founder_name: str, context: ContextTypes.DEFAULT_TYPE
):
    """
    Асинхронно запускаем sign_doc.py и по завершении отправляем сообщение в канал.
    Не блокирует основного бота.
    """
    doc_type  = doc_info.get("doc_type", "?")
    doc_url   = doc_info.get("doc_url", "")
    requestor = doc_info.get("requestor", "?")
    client    = doc_info.get("client", "?")
    unit      = doc_info.get("unit", "?")
    signatory = doc_info.get("signatory", "?")

    logger.info(f"[founder_sign] sign_doc_in_background: token={token}, doc_type={doc_type}, founder={founder_name}")

    if not doc_url:
        logger.error("[founder_sign] doc_url is empty, can't sign.")
        set_status_comment(token, "sign_error", comment="doc_url missing")
        return

    set_status_comment(token, "sign_in_progress")

    cmd = [
        "/home/loyo/projects/loyoTelegramBot/expenseRequestsBot/scripts/venv/bin/python",
        "/home/loyo/projects/pandadoc_automation/sign_doc.py",
        doc_url,
        signatory
    ]

    try:
        def run_subprocess():
            return subprocess.run(cmd, capture_output=True, text=True, check=True)

        logger.info(f"[founder_sign] Запускаем subprocess: {cmd}")
        result = await asyncio.to_thread(run_subprocess)

        # Подпись прошла успешно
        set_status_comment(token, "signed_success")
        logger.info(f"[founder_sign] sign_doc.py SUCCESS for token={token}, stdout:\n{result.stdout}")

        # Отправляем сообщение в канал
        channel_text = (
            f"✅ Документ подписан фаундером {founder_name}\n\n"
            f"Тип: {doc_type}\n"
            f"Клиент: {client}\n"
            f"Детали: {unit}\n\n"
            f"От кого: {requestor}\n"
            f"Ссылка: {doc_url}\n"
        )
        await context.bot.send_message(chat_id=CHANNEL_ID, text=channel_text)

    except subprocess.CalledProcessError as e:
        # Ошибка при подписи
        set_status_comment(token, "sign_error", comment=e.stderr)
        logger.error(f"[founder_sign] sign_doc.py FAILED for token={token}, stderr:\n{e.stderr}")

        # Уведомим канал о неудаче
        error_text = (
            f"❌ Ошибка при подписании документа ({founder_name}).\n"
            f"Тип: {doc_type}\n"
            f"Клиент: {client}\n"
            f"Детали: {unit}\n\n"
            f"От кого: {requestor}\n"
            f"Ссылка: {doc_url}\n"
            f"Ошибка: {e.stderr}\n"
        )
        await context.bot.send_message(chat_id=CHANNEL_ID, text=error_text)

# ------------------------- Команды и хендлеры -------------------------
async def founder_mine_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    logger.info(f"[founder_mine_command] user={user_id} вызвал /founder_mine.")

    founder_name = get_founder_name(user_id)
    if not founder_name:
        logger.info(f"[founder_mine_command] user={user_id} не найден status='founder'.")
        await update.message.reply_text("У вас нет прав: статус='founder' не найден.")
        return ConversationHandler.END

    requests_list = get_founder_requests(founder_name)
    if not requests_list:
        logger.info(f"[founder_mine_command] user={user_id}, founder_name='{founder_name}', заявок нет.")
        await update.message.reply_text("Нет заявок, ожидающих вашей подписи.")
        return ConversationHandler.END

    logger.info(f"[founder_mine_command] user={user_id}, founder_name='{founder_name}', найдено {len(requests_list)} заявок.")
    context.user_data['founder_requests'] = requests_list
    context.user_data['founder_index'] = 0
    context.user_data['founder_name'] = founder_name

    await show_founder_request(update, context)
    return FOUNDER_NAV

async def founder_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    await query.answer()
    data = query.data
    logger.info(f"[founder_callback] user={user_id}, data={data}")

    if data == 'founder_next':
        context.user_data['founder_index'] += 1
        if context.user_data['founder_index'] >= len(context.user_data['founder_requests']):
            context.user_data['founder_index'] = 0
        logger.info(f"[founder_callback] user={user_id}, NEXT, index={context.user_data['founder_index']}")
        await show_founder_request(update, context)
        return FOUNDER_NAV

    elif data == 'founder_prev':
        context.user_data['founder_index'] -= 1
        if context.user_data['founder_index'] < 0:
            context.user_data['founder_index'] = len(context.user_data['founder_requests']) - 1
        logger.info(f"[founder_callback] user={user_id}, PREV, index={context.user_data['founder_index']}")
        await show_founder_request(update, context)
        return FOUNDER_NAV

    elif data.startswith('founder_sign_'):
        token = data.split('_', 2)[2]
        logger.info(f"[founder_callback] user={user_id}, SIGN token={token}")
        doc_data = get_doc_info(token)
        doc_type = doc_data.get("doc_type", "?")
        client   = doc_data.get("client", "?")
        unit     = doc_data.get("unit", "?")

        # Ставим status=sign_in_progress
        set_status_comment(token, "sign_in_progress")
        sign_text = (
            f"Вами подписан документ {doc_type} для {client} ({unit})\n\n"
            f"Оповещение и комментарий отправлены аккаунтам"
        )
        await query.edit_message_text(text=sign_text)

        idx = context.user_data['founder_index']
        requests_list = context.user_data['founder_requests']
        if idx < len(requests_list):
            requests_list.pop(idx)

        # Асинхронно подпишем
        founder_name = context.user_data.get('founder_name', '???')
        logger.info(f"[founder_callback] user={user_id}, token={token}, запускаем sign_doc_in_background.")
        context.application.create_task(sign_doc_in_background(token, doc_data, founder_name, context))

        # Следующая заявка
        if requests_list:
            if idx >= len(requests_list):
                idx = 0
            context.user_data['founder_index'] = idx
            if requests_list:
                await show_founder_request(update, context)
                return FOUNDER_NAV
            else:
                logger.info(f"[founder_callback] Все заявки обработаны (последняя подписана token={token}).")
                await query.edit_message_text("Все заявки обработаны.")
                return ConversationHandler.END
        else:
            logger.info(f"[founder_callback] Все заявки обработаны (последняя подписана token={token}).")
            await query.edit_message_text("Все заявки обработаны.")
            return ConversationHandler.END

    elif data.startswith('founder_reject_'):
        token = data.split('_', 2)[2]
        logger.info(f"[founder_callback] user={user_id}, REJECT token={token}, ждём причину.")
        context.user_data['founder_reject_token'] = token
        await query.edit_message_text("Укажите причину отказа (сообщением).")
        return FOUNDER_REASON

    else:
        logger.warning(f"[founder_callback] user={user_id}, неизвестная кнопка: {data}")
        await query.edit_message_text("Неизвестная кнопка (founder).")
        return FOUNDER_NAV

async def founder_reason_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    token = context.user_data.get('founder_reject_token')
    if not token:
        logger.warning(f"[founder_reason_message] user={user_id}, token потерялся. Отмена.")
        await update.message.reply_text("Token потерялся. Отмена.")
        return ConversationHandler.END

    reason = update.message.text
    founder_name = context.user_data.get('founder_name', '???')

    new_status = f"rejected_founder_{founder_name}"
    logger.info(f"[founder_reason_message] user={user_id}, token={token}, reason={reason}, ставим status={new_status}")
    set_status_comment(token, new_status, comment=reason)

    doc_data = get_doc_info(token)
    doc_type   = doc_data.get("doc_type", "?")
    doc_url    = doc_data.get("doc_url", "?")
    requestor  = doc_data.get("requestor", "?")
    client     = doc_data.get("client", "?")
    unit       = doc_data.get("unit", "?")

    channel_text = (
        f"❌ Документ отклонён фаундерами ({founder_name})\n\n"
        f"Причина: {reason}\n"
        f"Тип: {doc_type}\n"
        f"От кого: {requestor}\n"
        f"Для кого: {client}\n"
        f"Ссылка: {doc_url}\n"
    )
    try:
        await context.bot.send_message(chat_id=CHANNEL_ID, text=channel_text, parse_mode='HTML')
        logger.info(f"[founder_reason_message] user={user_id}, token={token}, уведомление отправлено в канал.")
    except Exception as e:
        logger.error(f"[founder_reject] Не удалось отправить в канал: {e}")

    reject_text = (
        f"Вами отклонён документ {doc_type} для {client} ({unit})\n"
        f"Причина: {reason}\n"
        f"От кого: {requestor}\n"
        f"Оповещение и комментарий отправлены аккаунтам"
    )

    idx = context.user_data['founder_index']
    requests_list = context.user_data['founder_requests']
    if idx < len(requests_list):
        requests_list.pop(idx)

    if requests_list:
        if idx >= len(requests_list):
            idx = 0
        context.user_data['founder_index'] = idx
        logger.info(f"[founder_reason_message] user={user_id}, token={token}, ещё остались заявки.")
        reject_text += "\n\nПереходим к следующему…"
        await update.message.reply_text(reject_text)
        await show_founder_request(update, context)
        return FOUNDER_NAV
    else:
        logger.info(f"[founder_reason_message] user={user_id}, token={token}, все заявки обработаны.")
        reject_text += "\n\nВсе заявки обработаны."
        await update.message.reply_text(reject_text)
        return ConversationHandler.END

async def show_founder_request(update_or_query, context: ContextTypes.DEFAULT_TYPE):
    """
    Показываем текущую заявку (doc_type, client, unit, doc_url).
    """
    user_id = update_or_query.effective_user.id
    requests_list = context.user_data['founder_requests']
    idx = context.user_data['founder_index']

    req = requests_list[idx]
    doc_type = req.get("doc_type","?")
    client   = req.get("client","?")
    unit     = req.get("unit","?")
    doc_url  = req.get("doc_url","?")

    logger.info(f"[show_founder_request] user={user_id}, idx={idx}, token={req['token']}, doc_type={doc_type}")

    if doc_type in ["Инвестиционный договор", "Payment confirmation"]:
        text_doc = (
            f"🔎 <b>Заявка {idx+1} из {len(requests_list)}</b>\n"
            f"Готов на подпись документ <b>{doc_type}</b> для <b>{client}</b>. Детали: {unit}\n\n"
            f"Опердир (@SL_Ding_An_Sich) проверил и одобрил документ в целом.\n"
            f"Фин отдел (@lilakur) проверил и подтвердил пеймент план и суммы.\n\n"
            f"ССЫЛКА НА ДОК: {doc_url}\n\n"
            f"❗️Чтобы подтвердить, отправьте «Подтверждаю».\n"
            f"❗️Чтобы отклонить, отправьте «Отклоняю» и укажите причину."
        )
    else:
        text_doc = (
            f"🔎 <b>Заявка {idx+1} из {len(requests_list)}</b>\n"
            f"Готов на подпись документ <b>{doc_type}</b> для клиента <b>{client}</b>. Детали: {unit}\n\n"
            f"Опердир (@SL_Ding_An_Sich) проверил и одобрил документ.\n\n"
            f"ССЫЛКА НА ДОК: {doc_url}\n\n"
            f"❗️Чтобы подтвердить, отправьте «Подтверждаю».\n"
            f"❗️Чтобы отклонить, отправьте «Отклоняю» и укажите причину."
        )

    keyboard = [
        [
            InlineKeyboardButton("✅ Подтвердить", callback_data=f"founder_sign_{req['token']}"),
            InlineKeyboardButton("❌ Отклонить",   callback_data=f"founder_reject_{req['token']}")
        ],
        [
            InlineKeyboardButton("⬅️ Пред.", callback_data='founder_prev'),
            InlineKeyboardButton("➡️ След.", callback_data='founder_next')
        ]
    ]
    markup = InlineKeyboardMarkup(keyboard)

    if getattr(update_or_query, 'callback_query', None):
        await update_or_query.callback_query.edit_message_text(
            text=text_doc, parse_mode='HTML', reply_markup=markup
        )
    else:
        await update_or_query.message.reply_text(
            text=text_doc, parse_mode='HTML', reply_markup=markup
        )

def register_founder_mine_handlers(application: Application):
    logger.info("[register_founder_mine_handlers] Регистрация хендлера /founder_mine для фаундера.")
    conv_handler = ConversationHandler(
        entry_points=[CommandHandler("founder_mine", founder_mine_command)],
        states={
            FOUNDER_NAV: [
                CallbackQueryHandler(founder_callback, pattern="^founder_")
            ],
            FOUNDER_REASON: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, founder_reason_message)
            ]
        },
        fallbacks=[],
        allow_reentry=True
    )
    application.add_handler(conv_handler)
