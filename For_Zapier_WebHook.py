import os
import os
import os
import os
import os
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import sqlite3
import logging
import csv

from flask import Flask, request, jsonify
MY_SECRET = os.getenv('ZAPIER_SECRET','CHANGE_ME')

# ==========================
# Настройки логирования
# ==========================
LOG_FILE = "/home/loyo/projects/pandadoc_automation/automate-Flask/flask.log"
logging.basicConfig(
    filename=LOG_FILE,
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger("approval_lvl1")

# ==========================
# Flask-приложение
# ==========================
app = Flask(__name__)

DB_PATH = os.getenv('DB_PATH','./data/pandadoc.db')

DATA_FOLDER = os.path.join(os.path.dirname(__file__), "data")
CSV_FILE = os.path.join(DATA_FOLDER, "doc_requests.csv")

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def export_doc_requests_to_csv():
    """
    Выгружает всю таблицу doc_requests в CSV-файл doc_requests.csv
    (перезаписывает файл заново).
    """
    if not os.path.isdir(DATA_FOLDER):
        os.makedirs(DATA_FOLDER, exist_ok=True)

    conn = get_db_connection()
    cur = conn.cursor()
    rows = cur.execute("SELECT * FROM doc_requests").fetchall()
    conn.close()

    if not rows:
        # Если записей нет, создаём пустой CSV с заголовками
        with open(CSV_FILE, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "id",
                "token",
                "doc_type",
                "requestor",
                "doc_url",
                "signatory",
                "status",
                "comment",
                "client",
                "unit",
                "create_date"
            ])
        return

    columns = rows[0].keys()  # Список названий столбцов
    with open(CSV_FILE, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([row[col] for col in columns])

    logger.info(f"Exported {len(rows)} rows to {CSV_FILE}.")

@app.route("/create-document", methods=["POST"])
def approval_lvl1():
    """
    Этот эндпоинт вызывается из Zapier. 
    Он принимает JSON с полями: 
      id -> token
      doc_type, requestor, doc_url, signatory, status, client, unit_complex
      + create_date (если есть).
    
    Логика:
    - Если записи с таким token ещё нет -> INSERT
    - Если есть и status содержит 'declined' -> INSERT (создаём новую запись)
    - Иначе -> UPDATE
    - Потом экспортируем всю таблицу в CSV.
    """
    data = request.json
    logger.info(f"Received data from Zapier: {data}")

    if not data:
        return jsonify({"error": "No JSON received"}), 400
    if data.get("SECRET_KEY") != MY_SECRET:
        return jsonify({"error": "Unauthorized - secret mismatch"}), 401

    # Сопоставляем поля
    token = data.get("id", "")  # уникальный идентификатор (token)
    doc_type = data.get("doc_type", "")
    requestor = data.get("requestor", "")
    doc_url = data.get("doc_url", "")
    signatory = data.get("signatory", "")
    status = data.get("status", "applied")
    client = data.get("client", "")
    # В коде было unit = data.get("unit_complex",""), оставим так:
    unit = data.get("unit_complex", "")
    # Новое поле:
    create_date = data.get("create_date", "")  # 21/01/2025, например

    if not token:
        return jsonify({"error": "Missing 'id' field (token)"}), 400

    conn = get_db_connection()
    cur = conn.cursor()

    try:
        # Проверяем, есть ли уже запись с таким token
        cur.execute("SELECT * FROM doc_requests WHERE token = ?", (token,))
        existing_row = cur.fetchone()

        if existing_row is None:
            # 1) Записи нет -> вставляем как новую
            cur.execute("""
                INSERT INTO doc_requests (
                    token, doc_type, requestor, doc_url, signatory, status, client, unit, create_date
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (token, doc_type, requestor, doc_url, signatory, status, client, unit, create_date))

        else:
            old_status = (existing_row["status"] or "").lower()
            if "declined" in old_status:
                # 2) Есть запись и она уже была declined → создаём новую запись
                cur.execute("""
                    INSERT INTO doc_requests (
                        token, doc_type, requestor, doc_url, signatory, status, client, unit, create_date
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (token, doc_type, requestor, doc_url, signatory, status, client, unit, create_date))
            else:
                # 3) Есть запись, но она не declined -> делаем UPDATE
                cur.execute("""
                    UPDATE doc_requests
                       SET doc_type   = ?,
                           requestor  = ?,
                           doc_url    = ?,
                           signatory  = ?,
                           status     = ?,
                           client     = ?,
                           unit       = ?,
                           create_date= ?
                     WHERE token = ?
                """, (doc_type, requestor, doc_url, signatory, status, client, unit, create_date, token))

        conn.commit()

    except Exception as e:
        logger.error(f"DB error: {e}")
        return jsonify({"status": "error", "error": str(e)}), 500
    finally:
        conn.close()

    # После вставки/обновления - экспорт в CSV
    export_doc_requests_to_csv()

    logger.info(f"Saved/updated doc_requests for token={token}, status={status}.")
    return jsonify({
        "status": "ok",
        "token": token,
        "doc_type": doc_type,
        "saved_status": status
    })

if __name__ == "__main__":
    # Запуск Flask на порту 5000
    app.run(host="0.0.0.0", port=5000, debug=False)
