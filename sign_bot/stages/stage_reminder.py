import os
import os
import os
import os
import os
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import logging
logger = logging.getLogger("pandadoc_bot")

import os
import sqlite3
import traceback
from typing import Dict, List
from datetime import datetime, time
import pytz
from telegram.ext import ContextTypes

# Здесь можно указать ID вашего канала
CHANNEL_ID = int(os.getenv('CHANNEL_ID','-1000000000000'))
BALI_TZ = pytz.timezone('Asia/Makassar')
OPER_STATUS_1 = "approvedLVL1_needed_operational"
OPER_STATUS_2 = "approvedLVL1_done_fin"

# Статусы для финансового уровня
FIN_STATUS_1 = "approvedLVL1_needed_fin"
FIN_STATUS_2 = "approvedLVL2_needed_fin"
FIN_STATUS_3 = "approvedLVL1_done_oper"

# Статус для фаундеров
FOUNDER_STATUS = "approvedALL_Founders_waiting"
# ------------------------------------------------------------------------
# DB helpers
# ------------------------------------------------------------------------
def get_db_connection():
    db_path = os.getenv('DB_PATH','./data/pandadoc.db')
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn

def get_team_rows_by_status(st: str) -> List[sqlite3.Row]:
    logger.info(f"[reminder] get_team_rows_by_status: ищем team c status='{st}'...")
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM team WHERE status=?", (st,))
    rows = cur.fetchall()
    conn.close()
    logger.info(f"[reminder] get_team_rows_by_status: найдено {len(rows)} записей.")
    return rows

def get_telegram_id_for_founder(sign_name: str) -> int:
    logger.info(f"[reminder] get_telegram_id_for_founder: ищем founder sign_name={repr(sign_name)}")
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT telegram_id
          FROM team
         WHERE status='founder'
           AND TRIM(name)=TRIM(?) COLLATE NOCASE
         LIMIT 1
    """, (sign_name.strip(),))
    row = cur.fetchone()
    conn.close()
    if row:
        tg_id = row["telegram_id"]
        logger.info(f"[reminder] get_telegram_id_for_founder: найден tg_id={tg_id}")
        return tg_id
    logger.warning(f"[reminder] get_telegram_id_for_founder: не нашли user с name={repr(sign_name)}")
    return 0

# ------------------------------------------------------------------------
# 1) Вспомогательная функция: «ядро» отправки (без проверки времени)
# ------------------------------------------------------------------------
async def notify_new_doc_core(
    context: ContextTypes.DEFAULT_TYPE,
    doc_type: str,
    signatory: str,
    client: str,
    unit: str,
    new_status: str
):
    logger.info("[notify_new_doc_core] ENTER FUNCTION")
    logger.info(f"[notify_new_doc_core] doc_type={doc_type}, signatory={signatory}, status={new_status}")
    logger.info(f"[notify_new_doc_core] typeof context: {type(context)}, typeof context.bot: {type(context.bot)}")
    logger.info("".join(traceback.format_stack(limit=4)))

    text_oper = (
        "НОВАЯ ЗАЯВКА ожидает вашего решения.\n"
        f"🆔 Тип: {doc_type}\n"
        f"🏢 Для кого: <b>{client}</b>\n"
        f"📝 Детали: {unit}\n"
        "______________________________\n"
        "🆕 Введите /oper, чтобы принять решение по заявке"
    )
    text_fin = (
        "НОВАЯ ЗАЯВКА ожидает вашего решения.\n"
        f"🆔 Тип: {doc_type}\n"
        f"🏢 Для кого: <b>{client}</b>\n"
        f"📝 Детали: {unit}\n"
        "______________________________\n"
        "🆕 Введите /fin_menu, чтобы принять решение по заявке"
    )
    text_founder = (
        "НОВАЯ ЗАЯВКА ожидает вашего решения.\n"
        f"🆔 Тип: {doc_type}\n"
        f"🏢 Для кого: <b>{client}</b>\n"
        f"📝 Детали: {unit}\n"
        "______________________________\n"
        "🆕 Введите /founder_mine, чтобы принять решение по заявке"
    )

    try:
        # 1) Операционный уровень
        if new_status in ("approvedLVL1_needed_operational", "approvedLVL1_done_fin"):
            for row in get_team_rows_by_status("operational"):
                await context.bot.send_message(chat_id=int(row["telegram_id"]), text=text_oper, parse_mode="HTML")
            return

        # 2) Финансовый уровень
        if new_status in ("approvedLVL1_needed_fin", "approvedLVL2_needed_fin", "approvedLVL1_done_oper"):
            for row in get_team_rows_by_status("fin"):
                await context.bot.send_message(chat_id=int(row["telegram_id"]), text=text_fin, parse_mode="HTML")
            return

        # 3) Фаундер
        if new_status == "approvedALL_Founders_waiting":
            tg_id = get_telegram_id_for_founder(signatory)
            if tg_id:
                await context.bot.send_message(chat_id=tg_id, text=text_founder, parse_mode="HTML")
            channel_text = (
                f"⏳ Передана на подпись – {signatory}\n\n"
                f"Тип: {doc_type}\n"
                f"Клиент: {client}\n"
                f"Детали: {unit}\n\n"
                "Ожидайте, решение скоро появится здесь в канале!"
            )
            await context.bot.send_message(chat_id=CHANNEL_ID, text=channel_text)
            return

        logger.info("[notify_new_doc_core] нет подходящего статуса для уведомления.")
    except Exception as e:
        logger.error(f"[notify_new_doc_core] Ошибка при отправке уведомлений: {e}")

# ------------------------------------------------------------------------
# 2) Job-функция — просто вызывает core
# ------------------------------------------------------------------------
async def job_notify_new_doc_once(context: ContextTypes.DEFAULT_TYPE):
    data = context.job.data or {}
    await notify_new_doc_core(
        context,
        data.get("doc_type", ""),
        data.get("signatory", ""),
        data.get("client", ""),
        data.get("unit", ""),
        data.get("new_status", "")
    )

async def job_notify_new_doc_once(context: ContextTypes.DEFAULT_TYPE):
    data = context.job.data or {}
    doc_type   = data.get("doc_type", "")
    signatory  = data.get("signatory", "")
    client     = data.get("client", "")
    unit       = data.get("unit", "")
    new_status = data.get("new_status", "")

    logger.info("[job_notify_new_doc_once] Сработал отложенный Job => вызываем notify_new_doc_core.")

    # Теперь просто вызываем notify_new_doc_core без проверки времени,
    # предполагая, что наступило рабочее окно 9..18 (или мы согласны отправить).
    await notify_new_doc_core(
        context, 
        doc_type, 
        signatory, 
        client, 
        unit, 
        new_status
    )


# ------------------------------------------------------------------------
# 3) Основная функция, вызываемая из других мест: notify_new_doc
#    Если сейчас 9..18 (по Бали), отправляет сразу,
#    иначе планирует job_notify_new_doc_once на ближайшие 9:00
# ------------------------------------------------------------------------
async def notify_new_doc(
    context: ContextTypes.DEFAULT_TYPE,
    doc_type: str,
    signatory: str,
    client: str,
    unit: str,
    new_status: str
):
    logger.info("[notify_new_doc] Immediate notify (no time restrictions)")
    await notify_new_doc_core(
        context,
        doc_type,
        signatory,
        client,
        unit,
        new_status
    )
# ------------------------------------------------------------------------
# Подсчёт заявок для напоминаний / проверок
# ------------------------------------------------------------------------
def get_count_for_oper() -> int:
    """Сколько заявок в статусе 'approvedLVL1_needed_operational'."""
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) AS c FROM doc_requests WHERE status IN (?,?)", (OPER_STATUS_1, OPER_STATUS_2))
    c = cur.fetchone()["c"]
    conn.close()
    return c

def get_count_for_fin() -> int:
    """Сколько заявок в статусе 'approvedLVL1_needed_fin'."""
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) AS c FROM doc_requests WHERE status IN (?,?,?)", (FIN_STATUS_1, FIN_STATUS_1, FIN_STATUS_3))
    c = cur.fetchone()["c"]
    conn.close()
    return c

def get_founders_counts() -> Dict[str,int]:
    """
    Возвращает словарь { "Елена": 3, "Олег": 5, ... },
    где ключ = signatory из doc_requests,
    значение = кол-во заявок со статусом 'approvedALL_Founders_waiting'.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT signatory, COUNT(*) AS cnt
          FROM doc_requests
         WHERE status=?
         GROUP BY signatory
    """, (FOUNDER_STATUS,))
    rows = cur.fetchall()
    conn.close()

    result = {}
    for r in rows:
        name = r["signatory"] or "—"
        result[name] = r["cnt"]
    return result

# ------------------------------------------------------------------------
# 1) Функция, вызываемая при кнопке "Напомнить"
# ------------------------------------------------------------------------
async def remind_all_waiters(context: ContextTypes.DEFAULT_TYPE):
    """
    Напоминаем всем, у кого есть pending заявки (oper, fin, founders).
    """
    logger.info("[reminder] remind_all_waiters: начинаем рассылку напоминаний...")

    # Операдир
    count_oper = get_count_for_oper()
    if count_oper > 0:
        rows = get_team_rows_by_status('operational')
        for r in rows:
            tg_id = int(r["telegram_id"])
            msg = f"У вас {count_oper} заявок (операдир). Не затягивайте!"
            logger.info(f"[reminder] remind_all_waiters: отправляем oper -> tg_id={tg_id}, msg='{msg}'")
            await context.bot.send_message(chat_id=tg_id, text=msg)

    # Фин
    count_fin = get_count_for_fin()
    if count_fin > 0:
        rows = get_team_rows_by_status('fin')
        for r in rows:
            tg_id = int(r["telegram_id"])
            msg = f"У вас {count_fin} заявок (фин). Просьба рассмотреть как можно скорее."
            logger.info(f"[reminder] remind_all_waiters: отправляем fin -> tg_id={tg_id}, msg='{msg}'")
            await context.bot.send_message(chat_id=tg_id, text=msg)

    # Фаундеры
        # Фаундеры
    founder_dict = get_founders_counts()
    logger.info(f"[reminder] get_founders_counts: {founder_dict}")  # Логируем полученные данные
    for name, c in founder_dict.items():
        if c > 0:
            try:
                tg_id = get_telegram_id_for_founder(name)
                if tg_id:
                    msg = f"У вас {c} заявок (фаундер: {name}). Пожалуйста, подпишите!"
                    logger.info(f"[reminder] remind_all_waiters: отправляем founder -> name='{name}', tg_id={tg_id}, msg='{msg}'")
                    await context.bot.send_message(chat_id=tg_id, text=msg)
                else:
                    logger.warning(f"[reminder] remind_all_waiters: не найден tg_id для founder '{name}'")
            except Exception as e:
                logger.error(f"[reminder] remind_all_waiters: ошибка при отправке уведомления для founder '{name}': {e}")

    logger.info("[reminder] remind_all_waiters: Напоминания всем отправлены.")

# ------------------------------------------------------------------------
# 2) Функция для автоматической проверки порога (7 заявок)
# ------------------------------------------------------------------------
async def check_pending_threshold(context: ContextTypes.DEFAULT_TYPE):

    now_bali = datetime.now(BALI_TZ).time()
    # например, хотим слать только 9:00–18:00 по Бали
    if not (time(9,0) <= now_bali <= time(17,45)):
        logger.info("[check_pending_threshold] Сейчас не рабочие часы Бали, не проверяем.")
        return
    """
    Запускается job'ой каждые N минут.
    Если у oper/fin/founder >= 7 заявок - отправляем предупреждение (однократное).
    """

    # Вместо application.chat_data в PTB v20 используем application.bot_data
    if "notified_7" not in context.application.bot_data:
        context.application.bot_data["notified_7"] = set()

    already_notified = context.application.bot_data["notified_7"]

    # oper
    c_oper = get_count_for_oper()
    if c_oper >= 5:
        logger.info(f"[reminder] oper достиг {c_oper} заявок (>=7). Проверим, кому шлём.")
        rows = get_team_rows_by_status('operational')
        for r in rows:
            tg_id = int(r["telegram_id"])
            if tg_id not in already_notified:
                await context.bot.send_message(
                    chat_id=tg_id,
                    text=f"У вас {c_oper} заявок (операдир). Больше 7! Срочно займитесь."
                )
                logger.info(f"[reminder] отправили пороговое предупреждение oper -> tg_id={tg_id}")
                already_notified.add(tg_id)

    # fin
    c_fin = get_count_for_fin()
    if c_fin >= 5:
        logger.info(f"[reminder] fin достиг {c_fin} заявок (>=7). Проверим, кому шлём.")
        rows = get_team_rows_by_status('fin')
        for r in rows:
            tg_id = int(r["telegram_id"])
            if tg_id not in already_notified:
                await context.bot.send_message(
                    chat_id=tg_id,
                    text=f"У вас {c_fin} заявок (фин). Превысили порог 7!"
                )
                logger.info(f"[reminder] отправили пороговое предупреждение fin -> tg_id={tg_id}")
                already_notified.add(tg_id)

    # founders
    f_dict = get_founders_counts()
    for name, c in f_dict.items():
        if c >= 5:
            logger.info(f"[reminder] founder='{name}' достиг {c} заявок (>=7).")
            tg_id = get_telegram_id_for_founder(name)
            if tg_id and tg_id not in already_notified:
                await context.bot.send_message(
                    chat_id=tg_id,
                    text=f"У вас {c} заявок (фаундер {name}). Превысили порог 7!"
                )
                logger.info(f"[reminder] отправили пороговое предупреждение founder -> name='{name}', tg_id={tg_id}")
                already_notified.add(tg_id)

    context.application.bot_data["notified_7"] = already_notified

# ------------------------------------------------------------------------
# 3) Функция для ежедневного напоминания в 18:00
# ------------------------------------------------------------------------
async def daily_evening_reminder(context: ContextTypes.DEFAULT_TYPE):
    """
    Запускается job'ой раз в день, в 18:00.
    Если > 1 заявки, шлём напоминание.
    """
    logger.info("[reminder] daily_evening_reminder: отправляем вечернее напоминание.")

    # oper
    c_oper = get_count_for_oper()
    if c_oper > 1:
        rows = get_team_rows_by_status('operational')
        for r in rows:
            tg_id = int(r["telegram_id"])
            msg = f"У вас {c_oper} заявок (операдир) к концу дня. Пожалуйста, рассмотрите!"
            logger.info(f"[reminder] daily_evening_reminder: отправляем oper -> tg_id={tg_id}, msg='{msg}'")
            await context.bot.send_message(chat_id=tg_id, text=msg)

    # fin
    c_fin = get_count_for_fin()
    if c_fin > 1:
        rows = get_team_rows_by_status('fin')
        for r in rows:
            tg_id = int(r["telegram_id"])
            msg = f"У вас {c_fin} заявок (фин) к концу дня."
            logger.info(f"[reminder] daily_evening_reminder: отправляем fin -> tg_id={tg_id}, msg='{msg}'")
            await context.bot.send_message(chat_id=tg_id, text=msg)

    # founders
    f_dict = get_founders_counts()
    for name, c in f_dict.items():
        if c > 1:
            tg_id = get_telegram_id_for_founder(name)
            if tg_id:
                msg = f"У вас {c} заявок (фаундер {name}) к концу дня. Просьба подписать!"
                logger.info(f"[reminder] daily_evening_reminder: отправляем founder='{name}', tg_id={tg_id}, msg='{msg}'")
                await context.bot.send_message(chat_id=tg_id, text=msg)

    logger.info("[reminder] daily_evening_reminder: Отправлено вечернее напоминание.")