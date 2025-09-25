import os
import os
import os
import logging
import os
import sqlite3

from telegram import Update
from telegram.ext import ContextTypes, CommandHandler

logger = logging.getLogger("pandadoc_bot")  # Вместо __name__

# Путь к БД
DB_PATH = os.path.join(
    os.path.dirname(__file__), '..', '..', 'data', 'pandadoc.db'
)

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def get_user_statuses(telegram_id: int):
    """
    Если нужно — получаем статусы пользователя (пока не используем).
    """
    logger.info(f"[start_command] get_user_statuses: Checking statuses for user_id={telegram_id}")
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT status FROM team WHERE telegram_id = ?", (telegram_id,))
    rows = cur.fetchall()
    conn.close()

    statuses = [row["status"] for row in rows if row["status"]]
    logger.info(f"[start_command] user_id={telegram_id}, statuses={statuses}")
    return statuses

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Выводим пользователю текст с доступными командами.
    Каждая команда имеет вид '/something' и автоматически становится кликабельной.
    """
    user_id = update.effective_user.id
    logger.info(f"[cmd_start] user_id={user_id} вызвал /start")

    # При необходимости можно получать статусы:
    # user_statuses = get_user_statuses(user_id)
    # logger.info(f"[cmd_start] user_id={user_id}, statuses={user_statuses}")

    commands_list = [
        "🔄 /cancel - Рестарт бота",
        "/founder_mine - Я фаундер. Покажи мои заявки",
        "/oper - Я опер директор. Покажи мои заявки",
        "/fin_menu - Я фин директор. Покажи мои заявки",
        "/pending - Число заявок в ожидании",
        "/founder_all - Отчет по заявкам для фаундеров"
    ]

    text_message = (
        "🤖 <b>Доступные команды:</b>\n\n"
        + "\n".join(commands_list)
    )

    logger.info(f"[cmd_start] user_id={user_id}, отправляем список команд.")
    await update.message.reply_text(text_message, parse_mode='HTML')

def register_start_handlers(application):
    """
    Регистрируем обработчик команды /start в основном боте (signingbot.py).
    """
    logger.info("[register_start_handlers] Регистрируем /start команду.")
    application.add_handler(CommandHandler('start', cmd_start))

DB_PATH = os.getenv('DB_PATH','./data/pandadoc.db')
