#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import sys
import time
import os
import logging
import uuid

from filelock import FileLock  # Нужно установить пакет filelock (pip install filelock)
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException
from webdriver_manager.chrome import ChromeDriverManager

# ============ КОНФИГУРАЦИЯ ЛОГОВ ============
LOGS_DIR = "/home/loyo/projects/pandadoc_automation/sign_bot/logs"
os.makedirs(LOGS_DIR, exist_ok=True)

logger = logging.getLogger("pandadoc_bot")  # Тот же logger-name, что и в signingbot.py
logger.setLevel(logging.INFO)

log_file_path = os.path.join(LOGS_DIR, "pandadoc_signing.log")
file_handler = logging.FileHandler(log_file_path, mode="a", encoding="utf-8")
file_formatter = logging.Formatter(
    "%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
file_handler.setFormatter(file_formatter)
file_handler.setLevel(logging.INFO)

# Избегаем повторного добавления хендлера (если код импортируется многократно)
if not logger.handlers:
    logger.addHandler(file_handler)

# Понижаем уровень логгирования Selenium и urllib3
logging.getLogger("selenium").setLevel(logging.WARNING)
logging.getLogger("urllib3").setLevel(logging.WARNING)

logger.info("=== Starting sign_doc.py with custom logging ===")
logger.info(f"Logs will also go to: {log_file_path}")
# =============================================


def get_signature_path(signatory: str) -> str:
    """Возвращает путь к файлу подписи в зависимости от signatory."""
    signature_map = {
        "Филипп Орлов": "/home/loyo/projects/FilippsSignature.png",
        "Олег Михайлов": "/home/loyo/projects/OlegsSignature.png",
        "Василий Чербаджи": "/home/loyo/projects/VasilijsSignature.png", 
        "Елена": "/home/loyo/projects/OlegsSignature.png",
        "Вадим Колодий": "/home/loyo/projects/VadimsSignature.png",
    }
    return signature_map.get(signatory, "")


def main():
    # Блокировка для последовательного запуска (очереди)
    lock_file = "/tmp/pandadoc_sign.lock"
    with FileLock(lock_file):
        if len(sys.argv) < 3:
            logger.error("Usage: python sign_doc.py <PANDADOC_URL> <SIGNATORY>")
            sys.exit(1)

        doc_url = sys.argv[1]
        signatory = sys.argv[2]
        logger.info(f"[sign_doc] Starting sign_doc for URL: {doc_url}, signatory: {signatory}")

        # -- Настраиваем Chrome (НЕ headless) --
        options = webdriver.ChromeOptions()
        options.add_argument("--no-sandbox")# Отключаем лишние флаги, но НЕ добавляем --headless
        options.add_argument("--headless=new")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-gpu")
        # Используем пользовательский профиль, чтобы сохранялись куки/сессии
        

        logger.info("[sign_doc] Installing/using ChromeDriver via webdriver-manager...")
        service = Service(ChromeDriverManager().install())
        driver = webdriver.Chrome(service=service, options=options)
        driver.set_page_load_timeout(240)  # Устанавливаем таймаут загрузки страницы в 240 секунд
        wait = WebDriverWait(driver, 60)

        try:
            logger.debug("[sign_doc] driver.get() -> doc_url")
            driver.get(doc_url)
            time.sleep(1)

            logger.debug("[sign_doc] Page loaded. Now check cookie banner...")

            # 1) Закрыть cookie-баннер (если есть)
            try:
                accept_btn = wait.until(
                    EC.element_to_be_clickable((By.ID, "onetrust-accept-btn-handler"))
                )
                logger.info("[sign_doc] Found cookie Accept button, clicking...")
                accept_btn.click()
                time.sleep(1)
            except Exception:
                logger.debug("[sign_doc] No cookie Accept button found or not clickable. Skipping...")

            # 2) Прокрутить страницу, чтобы подгрузились поля
            logger.debug("[sign_doc] Scrolling entire document...")
            scroll_height = driver.execute_script("return document.body.scrollHeight")
            driver.execute_script("window.scrollTo(0, 0);")
            time.sleep(1)
            driver.execute_script("window.scrollTo(0, arguments[0]);", scroll_height)
            time.sleep(2)
            driver.execute_script("window.scrollTo(0, 0);")
            time.sleep(1)

            # 3) Находим поля
            sign_placeholders = driver.find_elements(
                By.CSS_SELECTOR, ".view_clickable---759028948.view---759028948"
            )
            logger.info(f"[sign_doc] Found {len(sign_placeholders)} sign placeholders.")
            if not sign_placeholders:
                logger.error("[sign_doc] No sign placeholders found. Aborting.")
                return

            # 3A) Кликаем 1-й плейсхолдер
            logger.info("[sign_doc] Clicking first placeholder => triggers signature popup.")
            first_pl = sign_placeholders[0]
            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", first_pl)
            time.sleep(0.5)
            first_pl.click()
            logger.info("[sign_doc] Clicked the first sign placeholder.")
            time.sleep(10)

            # 3B) Переходим на вкладку "Upload" (ID="tab-2")
            try:
                upload_button = wait.until(
                    EC.element_to_be_clickable((By.ID, "tab-2"))
                )
                upload_button.click()
                logger.info("Клик по кнопке 'Upload' выполнен")
                time.sleep(1)
            except TimeoutException:
                logger.error("[sign_doc] Не удалось найти кнопку 'Upload' (tab-2).")
                return

            # 4) Путь к подписи
            signature_path = get_signature_path(signatory)
            if not signature_path or not os.path.exists(signature_path):
                logger.error(f"[sign_doc] Signature file not found for {signatory}: {signature_path}")
                return
            logger.info(f"[sign_doc] Using signature file: {signature_path}")

            # 5) Делаем input#upload-file видимым и загружаем файл
            make_visible_js = """
                var input = document.getElementById('upload-file');
                if (input) {
                    input.style.display = 'block';
                    input.style.visibility = 'visible';
                    input.style.width = '250px';
                    input.style.height = '30px';
                }
            """
            driver.execute_script(make_visible_js)
            logger.debug("[sign_doc] Made #upload-file visible via JS.")

            try:
                file_input = wait.until(
                    EC.presence_of_element_located((By.ID, "upload-file"))
                )
                logger.info("[sign_doc] Found <input type='file' id='upload-file'> element.")
            except Exception as e:
                logger.error(f"[sign_doc] Could not locate input#upload-file: {e}", exc_info=True)
                return

            # Загружаем файл напрямую
            file_input.send_keys(signature_path)
            logger.info("[sign_doc] File sent to input#upload-file, waiting 5 seconds for preview...")
            time.sleep(10)  # Даём время подгрузить превью

            # (Опционально) можно делать скриншот / сохр. HTML, если нужно
            #driver.save_screenshot("step1.png")

            # 6) Нажать «Accept and Sign»
            try:
                accept_sign_btn = wait.until(
                    EC.element_to_be_clickable((
                        By.ID,
                        "dialogPrimaryButton"
                    ))
                )
                accept_sign_btn.click()
                logger.info("[sign_doc] 'Accept and Sign' clicked.")
                time.sleep(2)
            except Exception as e:
                logger.error(f"[sign_doc] Не удалось нажать 'Accept and Sign': {e}")
                return

            # 7) Остальные placeholders (если есть)
            if len(sign_placeholders) > 1:
                for idx in range(1, len(sign_placeholders)):
                    pl = sign_placeholders[idx]
                    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", pl)
                    time.sleep(5)
                    logger.info(f"[sign_doc] Clicking sign placeholder #{idx+1}")
                    pl.click()
                    time.sleep(10)

            # 8) Кнопка "Finish"
            time.sleep(10)
            logger.debug("[sign_doc] Looking for <button> with text 'Finish' (XPath)...")
            finish_buttons = driver.find_elements(
                By.XPATH, "//button[contains(normalize-space(),'Finish')]"
            )
            if not finish_buttons:
                logger.error("[sign_doc] Could not find any <button> with text 'Finish'.")
                return

            logger.info(f"[sign_doc] Found {len(finish_buttons)} Finish-button(s). Clicking the first one.")
            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", finish_buttons[0])
            time.sleep(0.5)
            wait.until(EC.element_to_be_clickable(finish_buttons[0]))
            finish_buttons[0].click()
            logger.info("[sign_doc] 'Finish' button clicked.")

            # 9) (Опционально) ждем «All set! Document is complete»
            time.sleep(2)
            try:
                complete_title = wait.until(
                    EC.visibility_of_element_located((By.CSS_SELECTOR, '[data-testid="empty-state-title"]'))
                )
                logger.info("[sign_doc] Document status: %s", complete_title.text)
            except Exception:
                logger.debug("[sign_doc] 'empty-state-title' not found. Possibly not displayed.")

            logger.info("[sign_doc] Successfully signed and clicked 'Finish'!")

        except Exception as e:
            logger.error(f"[sign_doc] Something went wrong: {e}", exc_info=True)
        finally:
            driver.quit()
            logger.info("[sign_doc] sign_doc.py finished execution. Exiting now.")


if __name__ == "__main__":
    main()
