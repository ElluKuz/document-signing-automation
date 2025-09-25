import os
import os
import os
import os
import os
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import time
import sqlite3
import os
import logging
import requests
import csv

###############################################################################
# НАСТРОЙКА ЛОГИРОВАНИЯ
###############################################################################
LOG_FILE_PATH = "/home/loyo/projects/pandadoc_automation/sign_bot/logs/doc_checker.log"

# Базовая настройка. Пишем логи в файл (режим 'a' - добавлять)
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(name)s %(levelname)s: %(message)s',
    filename=LOG_FILE_PATH,
    filemode='a'
)
logger = logging.getLogger("doc_checker")

# ------------------------------------------------------------------------------
# Если хотите видеть логи и в консоли, раскомментируйте следующий блок:
#
# console_handler = logging.StreamHandler()
# console_handler.setLevel(logging.INFO)
# formatter = logging.Formatter('%(asctime)s %(name)s %(levelname)s: %(message)s')
# console_handler.setFormatter(formatter)
# logger.addHandler(console_handler)
# ------------------------------------------------------------------------------

###############################################################################
# ОСНОВНЫЕ НАСТРОЙКИ
###############################################################################
DB_PATH = os.getenv('DB_PATH','./data/pandadoc.db')

# Токен, чтобы ваш signingbot.py (Flask) убедился, что запрос действительно от doc_checker
DOC_CHECKER_TOKEN = os.getenv('DOC_CHECKER_TOKEN','CHANGE_ME')
CSV_FILE_PATH = "/home/loyo/projects/pandadoc_automation/data/doc_requests.csv"


def get_db_connection():
    """Создаёт подключение к SQLite; возвращает connection-объект."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def check_new_docs():
    """
    Ищет заявки со status='applied'. В зависимости от doc_type
    отправляет запрос на /oper_approve. (Там логика автоматически
    ставит нужный status: на опер или фин.стадию)
    """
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
            unit,
            create_date
        FROM doc_requests
        WHERE status='applied'
    """)
    rows = cur.fetchall()
    conn.close()

    if not rows:
        logger.debug("Новых заявок (status='applied') не найдено.")
        return

    logger.info(f"Найдено {len(rows)} заявок со status='applied'.")

    for row in rows:
        token       = row["token"]
        doc_type    = row["doc_type"]
        doc_url     = row["doc_url"]
        requestor   = row["requestor"]
        signatory   = row["signatory"]
        client      = row["client"]       # может быть None
        unit        = row["unit"]         # может быть None
        create_date = row["create_date"]  # может быть None

        logger.info(f"Обработка: token={token}, doc_type={doc_type}")

        # Для любого doc_type (включая Инвестиционный договор) шлём
        # на /oper_approve. В самом signingbot.py у нас написано,
        # что если doc_type == "Инвестиционный договор", то статус
        # станет "approvedLVL1_needed_fin". Для остального - oper.
        try:
            resp = requests.post(
                "http://127.0.0.1:5001/oper_approve",
                headers={"X-Auth-Token": DOC_CHECKER_TOKEN},
                json={
                    "token": token,
                    "doc_type": doc_type,
                    "doc_url": doc_url,
                    "requestor": requestor,
                    "signatory": signatory,
                    "client": client,
                    "unit": unit,
                    "create_date": create_date
                },
                timeout=5
            )
            if resp.ok:
                logger.info(f"Передали заявку token={token}, doc_type={doc_type} → {resp.json()}")
            else:
                logger.error(f"Ошибка при POST /oper_approve: {resp.status_code}, {resp.text}")

        except Exception as e:
            logger.exception(f"Ошибка requests.post /oper_approve: {e}")

def export_doc_requests_to_csv():
    """
    Выгружает всё содержимое doc_requests в CSV-файл CSV_FILE_PATH.
    Перезаписывает файл заново.
    """
    logger.info(f"Выгружаем всю таблицу doc_requests в CSV => {CSV_FILE_PATH}")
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
            unit,
            create_date
        FROM doc_requests
    """)
    rows = cur.fetchall()
    conn.close()

    # Поля в нужном порядке:
    fieldnames = [
        "token", "doc_type", "doc_url",
        "requestor", "signatory", "status",
        "client", "unit", "create_date"
    ]

    try:
        with open(CSV_FILE_PATH, mode="w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=';')
            writer.writeheader()
            for row in rows:
                # row - sqlite3.Row => dict(row) сделаем, чтобы DictWriter понимал
                writer.writerow(dict(row))
        logger.info("CSV выгрузка успешно завершена.")
    except Exception as e:
        logger.error(f"Ошибка при записи CSV: {e}")

def main():
    logger.info("Запуск doc_checker. Каждые 3 секунды проверяем БД.")
    while True:
        try:
            check_new_docs()
        except Exception as ex:
            logger.exception(f"Ошибка в check_new_docs: {ex}")

        time.sleep(3)


if __name__ == "__main__":
    main()
