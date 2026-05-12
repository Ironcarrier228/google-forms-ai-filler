"""
Google Forms Auto-Filler с AI (Groq API)
Автоматически заполняет Google-форму, используя ИИ для генерации ответов.
Поддерживает все типы полей: текст, radio, checkbox, dropdown, дата, время, шкала.

Автор: AI Assistant
Версия: 2.0.0
"""

import os
import time
import random
import logging
from datetime import datetime, timedelta
from pathlib import Path
from dotenv import load_dotenv

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait, Select
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from groq import Groq
from groq.exceptions import GroqError

# Загружаем переменные окружения из .env файла
load_dotenv()

# ==================== КОНФИГУРАЦИЯ ====================

class Config:
    """Класс конфигурации с поддержкой переменных окружения."""
    
    # Groq API ключ (приоритет: env > .env > значение по умолчанию)
    GROQ_API_KEY = os.getenv("GROQ_API_KEY", "YOUR_GROQ_API_KEY_HERE")
    
    # URL Google-формы
    FORM_URL = os.getenv(
        "FORM_URL", 
        "https://docs.google.com/forms/d/e/1FAIpQLSdawgsAEzFQXsQGG-asIg3BsTaDj4CJEpIFElLDmWzuDhHKGA/viewform"
    )
    
    # Модель Groq
    GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.1-8b-instant")
    
    # Количество заполнений формы
    SUBMISSIONS_COUNT = int(os.getenv("SUBMISSIONS_COUNT", "1"))
    
    # Задержка между заполнениями (секунды)
    DELAY_BETWEEN_SUBMISSIONS = int(os.getenv("DELAY_BETWEEN_SUBMISSIONS", "5"))
    
    # Режим headless (скрытый браузер)
    HEADLESS = os.getenv("HEADLESS", "false").lower() == "true"
    
    # Таймаут ожидания элементов (секунды)
    WAIT_TIMEOUT = int(os.getenv("WAIT_TIMEOUT", "15"))
    
    # Пауза после загрузки формы (секунды)
    FORM_LOAD_DELAY = int(os.getenv("FORM_LOAD_DELAY", "2"))


# ==================== ЛОГИРОВАНИЕ ====================

class ColorFormatter(logging.Formatter):
    """Кастомный форматтер для цветного вывода логов."""
    
    COLORS = {
        'DEBUG': '\033[36m',     # Cyan
        'INFO': '\033[32m',      # Green
        'WARNING': '\033[33m',   # Yellow
        'ERROR': '\033[31m',     # Red
        'CRITICAL': '\033[35m',  # Magenta
        'RESET': '\033[0m'       # Reset
    }
    
    def format(self, record):
        color = self.COLORS.get(record.levelname, self.COLORS['RESET'])
        record.levelname = f"{color}{record.levelname}{self.COLORS['RESET']}"
        return super().format(record)


def setup_logging():
    """Настройка системы логирования."""
    logger = logging.getLogger(__name__)
    logger.setLevel(logging.INFO)
    
    # Консольный обработчик
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    
    # Формат с цветами
    formatter = ColorFormatter(
        '%(asctime)s - %(levelname)s - %(message)s',
        datefmt='%H:%M:%S'
    )
    console_handler.setFormatter(formatter)
    
    logger.addHandler(console_handler)
    return logger


logger = setup_logging()

# ==================== ИНИЦИАЛИЗАЦИЯ ====================

def setup_driver(headless=None):
    """
    Настройка Chrome WebDriver.
    
    Args:
        headless: Режим скрытого браузера (по умолчанию из Config)
    
    Returns:
        webdriver.Chrome: Настроенный экземпляр драйвера
    """
    if headless is None:
        headless = Config.HEADLESS
        
    chrome_options = Options()
    
    if headless:
        chrome_options.add_argument("--headless=new")
    
    # Основные настройки
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--window-size=1920,1080")
    
    # User-Agent для маскировки
    chrome_options.add_argument(
        "--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
    
    # Отключение автоматизации
    chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
    chrome_options.add_experimental_option("useAutomationExtension", False)
    
    driver = webdriver.Chrome(options=chrome_options)
    driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
    
    logger.info("✅ Браузер запущен")
    return driver


def get_form_context(driver, max_elements=10, max_length=500):
    """
    Извлекает контекст формы для отправки в AI.
    
    Args:
        driver: WebDriver экземпляр
        max_elements: Максимальное количество элементов
        max_length: Максимальная длина текста одного элемента
    
    Returns:
        str: Контекст формы
    """
    context = []
    
    elements = driver.find_elements(
        By.CSS_SELECTOR, 
        "div.freebirdFormviewerViewItemsItemItem, .freebirdFormviewerViewNumberedItemNumberLabel"
    )
    
    for elem in elements[:max_elements]:
        try:
            text = elem.text.strip()
            if text and len(text) < max_length:
                context.append(text)
        except Exception:
            pass
    
    return "\n".join(context)


def generate_ai_response(question_text, field_type, options=None):
    """
    Генерирует ответ на вопрос через Groq AI.
    
    Args:
        question_text: Текст вопроса/контекст
        field_type: Тип поля формы
        options: Список вариантов ответов (для radio/checkbox/dropdown)
    
    Returns:
        str: Сгенерированный ответ
    """
    
    # Проверка API ключа
    if Config.GROQ_API_KEY == "YOUR_GROQ_API_KEY_HERE":
        logger.warning("⚠️ Groq API ключ не настроен! Используем fallback-ответ.")
        return get_fallback_response(field_type, options)
    
    client = Groq(api_key=Config.GROQ_API_KEY)
    
    prompt = f"""Ты помогаешь заполнить Google-форму. Сгенерируй подходящий ответ.

Вопрос/контекст: {question_text}
Тип поля: {field_type}
{"Варианты ответов: " + ", ".join(options) if options else "Нет вариантов"}

Требования:
- Ответ должен быть кратким и осмысленным
- Для текстовых полей: 1-2 предложения
- Для выбора: верни ТОЛЬКО один из предложенных вариантов (или наиболее подходящий)
- Для чисел: разумное числовое значение
- Не добавляй кавычки, пояснения или лишний текст

Ответ:"""

    try:
        response = client.chat.completions.create(
            model=Config.GROQ_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": "Ты помощник для заполнения форм. Отвечай кратко, только значением."
                },
                {
                    "role": "user",
                    "content": prompt
                }
            ],
            temperature=0.7,
            max_tokens=50,
            top_p=1,
            stream=False,
            stop=None
        )
        
        answer = response.choices[0].message.content.strip()
        # Очистка от кавычек и лишних символов
        answer = answer.strip('"\'').strip()
        
        logger.debug(f"🤖 AI ответил: {answer}")
        return answer
        
    except GroqError as e:
        logger.error(f"❌ Ошибка Groq API: {e}")
        return get_fallback_response(field_type, options)
    except Exception as e:
        logger.error(f"❌ Неожиданная ошибка AI: {e}")
        return get_fallback_response(field_type, options)


def get_fallback_response(field_type, options=None):
    """
    Резервный ответ если AI недоступен.
    
    Args:
        field_type: Тип поля формы
        options: Список вариантов ответов
    
    Returns:
        str: Fallback-ответ
    """
    if options:
        return random.choice(options)
    
    fallbacks = {
        "text": f"Ответ {random.randint(1000, 9999)}",
        "number": str(random.randint(1, 100)),
        "date": datetime.now().strftime("%Y-%m-%d"),
        "time": datetime.now().strftime("%H:%M"),
    }
    return fallbacks.get(field_type, "Ответ")


def detect_field_type(element):
    """
    Определяет тип поля формы.
    
    Args:
        element: Selenium WebElement
    
    Returns:
        str: Тип поля (text, radio, checkbox, dropdown, date, time, scale)
    """
    class_name = element.get_attribute("class") or ""
    tag_name = element.tag_name
    
    # Checkbox
    if "checkbox" in class_name.lower() or element.get_attribute("type") == "checkbox":
        return "checkbox"
    
    # Radio
    if "radio" in class_name.lower() or element.get_attribute("type") == "radio":
        return "radio"
    
    # Dropdown
    if tag_name == "select" or "dropdown" in class_name.lower():
        return "dropdown"
    
    # Дата
    if "date" in class_name.lower():
        return "date"
    
    # Время
    if "time" in class_name.lower():
        return "time"
    
    # Шкала (scale/rating)
    if "scale" in class_name.lower() or "rating" in class_name.lower():
        return "scale"
    
    # Текст по умолчанию
    return "text"


def get_options_for_field(element):
    """
    Извлекает варианты ответов для поля выбора.
    
    Args:
        element: Selenium WebElement
    
    Returns:
        list: Список вариантов ответов
    """
    options = []
    
    # Для dropdown
    if element.tag_name == "select":
        select = Select(element)
        options = [opt.text for opt in select.options if opt.text]
        return options
    
    # Для radio/checkbox - ищем соседние label
    try:
        parent = element.find_element(By.XPATH, "./ancestor::div[contains(@class, 'Item')]")
        labels = parent.find_elements(By.CSS_SELECTOR, "label, .itemLabel, .freebirdOptionLabel")
        options = [lbl.text.strip() for lbl in labels if lbl.text.strip()]
    except Exception:
        pass
    
    return options


def fill_text_field(element, value):
    """
    Заполняет текстовое поле.
    
    Args:
        element: Selenium WebElement
        value: Значение для заполнения
    
    Returns:
        bool: True если успешно
    """
    try:
        input_field = element.find_element(By.TAG_NAME, "input")
        input_field.clear()
        input_field.send_keys(value)
        time.sleep(0.3)
        return True
    except Exception:
        try:
            element.clear()
            element.send_keys(value)
            time.sleep(0.3)
            return True
        except Exception:
            return False


def fill_radio_field(element, value, all_elements):
    """
    Выбирает radio button.
    
    Args:
        element: Selenium WebElement
        value: Значение для выбора
        all_elements: Все элементы формы для поиска
    
    Returns:
        bool: True если успешно
    """
    try:
        # Ищем radio кнопки в группе
        for elem in all_elements:
            try:
                label = elem.find_element(By.CSS_SELECTOR, "label, span, div")
                label_text = label.text.strip().lower() if label.text else ""
                
                if value.lower() in label_text or label_text in value.lower():
                    radio = elem.find_element(By.TAG_NAME, "input")
                    radio.click()
                    time.sleep(0.2)
                    return True
            except Exception:
                continue
        
        # Если не нашли точное совпадение - выбираем случайный
        for elem in all_elements:
            try:
                radio = elem.find_element(By.TAG_NAME, "input")
                radio.click()
                time.sleep(0.2)
                return True
            except Exception:
                continue
    except Exception:
        pass
    return False


def fill_checkbox_field(element, value, all_elements):
    """
    Отмечает checkbox.
    
    Args:
        element: Selenium WebElement
        value: Значение (не используется, отмечаем все)
        all_elements: Все элементы формы для поиска
    
    Returns:
        bool: True если успешно
    """
    try:
        for elem in all_elements:
            try:
                checkbox = elem.find_element(By.TAG_NAME, "input")
                if checkbox.is_selected():
                    continue
                checkbox.click()
                time.sleep(0.1)
            except Exception:
                continue
        return True
    except Exception:
        return False


def fill_dropdown_field(element, value):
    """
    Выбирает значение в dropdown.
    
    Args:
        element: Selenium WebElement с select
        value: Значение для выбора
    
    Returns:
        bool: True если успешно
    """
    try:
        select = Select(element)
        try:
            select.select_by_visible_text(value)
            return True
        except Exception:
            # Если точного совпадения нет - выбираем по индексу
            if len(select.options) > 1:
                select.select_by_index(random.randint(1, len(select.options) - 1))
                return True
            return False
    except Exception:
        return False


def fill_date_field(element, value):
    """
    Заполняет поле даты.
    
    Args:
        element: Selenium WebElement
        value: Дата в формате YYYY-MM-DD
    
    Returns:
        bool: True если успешно
    """
    try:
        input_field = element.find_element(By.TAG_NAME, "input")
        input_field.clear()
        input_field.send_keys(value)
        input_field.send_keys(Keys.TAB)
        time.sleep(0.3)
        return True
    except Exception:
        return False


def fill_scale_field(element, value):
    """
    Выбирает значение на шкале.
    
    Args:
        element: Selenium WebElement с шкалой
        value: Значение для выбора
    
    Returns:
        bool: True если успешно
    """
    try:
        radios = element.find_elements(By.TAG_NAME, "input")
        if radios:
            # Выбираем случайное или близкое к значению
            idx = min(int(value) - 1, len(radios) - 1) if value.isdigit() else random.randint(0, len(radios) - 1)
            radios[idx].click()
            time.sleep(0.2)
            return True
    except Exception:
        pass
    return False


def submit_form(driver):
    """
    Отправляет форму.
    
    Args:
        driver: WebDriver экземпляр
    
    Returns:
        bool: True если успешно отправлено
    """
    time.sleep(1)  # Пауза после заполнения
    
    try:
        # Ищем кнопку отправки - несколько селекторов
        submit_selectors = [
            "button[type='submit']",
            ".freebirdFormviewerViewNavigationSubmitButton",
            "span[role='button'].quantumWizButtonPaperButton",
            "div[role='button']",
        ]
        
        for selector in submit_selectors:
            buttons = driver.find_elements(By.CSS_SELECTOR, selector)
            for btn in buttons:
                try:
                    text = btn.text.strip().lower()
                    # Ищем кнопку по тексту
                    if any(word in text for word in ['отправить', 'submit', 'отпр', 'ready', 'send']):
                        btn.click()
                        time.sleep(1)
                        logger.info(f"✅ Кнопка найдена по селектору: {selector}")
                        return True
                except Exception:
                    continue
        
        # Если не нашли по тексту - пробуем все кнопки
        all_buttons = driver.find_elements(By.CSS_SELECTOR, "button, div[role='button'], span[role='button']")
        logger.debug(f"🔍 Найдено кнопок: {len(all_buttons)}")
        
        if all_buttons:
            # Кликаем на последнюю видимую кнопку (обычно это "Отправить")
            for btn in reversed(all_buttons):
                try:
                    if btn.is_displayed():
                        btn_text = btn.text.strip()[:30]
                        logger.info(f"📌 Клик по кнопке: {btn_text}")
                        btn.click()
                        time.sleep(1.5)
                        return True
                except Exception:
                    continue
        
    except Exception as e:
        logger.error(f"⚠ Ошибка отправки: {e}")
    
    # Пробуем отправить через Enter
    try:
        body = driver.find_element(By.TAG_NAME, "body")
        body.send_keys(Keys.ENTER)
        time.sleep(1)
        logger.info("✅ Отправка через Enter")
        return True
    except Exception:
        pass
    
    return False


def fill_form(driver):
    """
    Основная функция заполнения формы.
    
    Args:
        driver: WebDriver экземпляр
    
    Returns:
        bool: True если форма успешно заполнена и отправлена
    """
    logger.info("\n" + "="*50)
    logger.info("📋 Заполнение Google-формы с AI")
    logger.info("="*50)
    
    driver.get(Config.FORM_URL)
    
    # Ждём загрузки формы - явное ожидание
    logger.info("⏳ Ожидание загрузки формы...")
    try:
        WebDriverWait(driver, Config.WAIT_TIMEOUT).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "input[type='text'], input[type='radio'], textarea"))
        )
        logger.info("✅ Форма загружена")
    except Exception as e:
        logger.warning(f"⚠ Таймаут ожидания: {e}")
    
    time.sleep(Config.FORM_LOAD_DELAY)  # Дополнительная пауза для JS
    
    # Получаем контекст формы для AI
    form_context = get_form_context(driver)
    if len(form_context) > 300:
        logger.info(f"\n📝 Контекст формы:\n{form_context[:300]}...")
    else:
        logger.info(f"\n📝 Контекст формы:\n{form_context}")
    
    # Находим все элементы формы - используем разные селекторы
    selectors = [
        ".freebirdFormviewerViewItemsItemItem",
        ".freebirdFormviewerViewNumberedItemItem",
        "div[role='listitem']",
        "div.Item",
    ]
    
    form_items = []
    for selector in selectors:
        items = driver.find_elements(By.CSS_SELECTOR, selector)
        if items:
            form_items = items
            logger.info(f"📌 Селектор: {selector}")
            break
    
    if not form_items:
        # Пробуем найти по input элементам
        inputs = driver.find_elements(By.CSS_SELECTOR, "input[type='text'], input[type='radio'], input[type='checkbox'], textarea")
        form_items = inputs
        logger.info(f"📌 Найдено по input: {len(inputs)} элементов")
    
    logger.info(f"\n🔍 Найдено элементов: {len(form_items)}")
    
    filled_count = 0
    
    for idx, item in enumerate(form_items, 1):
        try:
            # Получаем текст вопроса/лейбла
            question_text = ""
            try:
                label = item.find_element(By.CSS_SELECTOR, 
                    ".freebirdFormviewerViewItemsItemItemTitle, .itemTitle, label, span")
                question_text = label.text.strip()
            except Exception:
                question_text = f"Вопрос {idx}"
            
            if not question_text:
                continue
            
            # Определяем тип поля
            field_type = detect_field_type(item)
            
            # Получаем варианты ответов если есть
            options = get_options_for_field(item)
            
            # Вывод информации о поле
            if len(question_text) > 60:
                logger.info(f"\n[{idx}] {question_text[:60]}...")
            else:
                logger.info(f"\n[{idx}] {question_text}")
            
            if options:
                logger.info(f"    Тип: {field_type} | Варианты: {options}")
            else:
                logger.info(f"    Тип: {field_type}")
            
            # Генерируем ответ через AI
            answer = generate_ai_response(question_text, field_type, options)
            logger.info(f"    💬 AI ответ: {answer}")
            
            # Заполняем поле в зависимости от типа
            success = False
            if field_type == "text":
                success = fill_text_field(item, answer)
            elif field_type == "radio":
                success = fill_radio_field(item, answer, form_items)
            elif field_type == "checkbox":
                success = fill_checkbox_field(item, answer, form_items)
            elif field_type == "dropdown":
                success = fill_dropdown_field(item, answer)
            elif field_type == "date":
                success = fill_date_field(item, answer)
            elif field_type == "time":
                success = fill_date_field(item, answer)
            elif field_type == "scale":
                success = fill_scale_field(item, answer)
            else:
                success = fill_text_field(item, answer)
            
            if success:
                filled_count += 1
                logger.info("    ✅ Заполнено")
            else:
                logger.warning("    ⚠ Не удалось заполнить")
                
        except Exception as e:
            logger.error(f"    ⚠ Ошибка: {e}")
            continue
    
    logger.info(f"\n📊 Заполнено полей: {filled_count}/{len(form_items)}")
    
    # Отправка формы
    logger.info("\n📤 Отправка формы...")
    if submit_form(driver):
        logger.info("✅ Форма успешно отправлена!")
        return True
    else:
        logger.warning("⚠ Не удалось отправить форму")
        return False


def main():
    """Главная функция."""
    logger.info("="*60)
    logger.info("🤖 Google Forms AI Auto-Filler (Groq API)")
    logger.info("="*60)
    logger.info(f"Форма: {Config.FORM_URL}")
    logger.info(f"Groq модель: {Config.GROQ_MODEL}")
    logger.info(f"Заполнений: {Config.SUBMISSIONS_COUNT}")
    logger.info("="*60)
    
    # Проверка API ключа
    if Config.GROQ_API_KEY == "YOUR_GROQ_API_KEY_HERE":
        logger.warning("⚠️ Groq API ключ не настроен! Будут использоваться fallback-ответы.")
        logger.warning("💡 Установите переменную окружения GROQ_API_KEY или отредактируйте скрипт.")
    
    driver = None
    
    try:
        driver = setup_driver(headless=Config.HEADLESS)
        
        for i in range(Config.SUBMISSIONS_COUNT):
            if Config.SUBMISSIONS_COUNT > 1:
                logger.info(f"\n{'='*60}")
                logger.info(f"📝 Заполнение #{i + 1}/{Config.SUBMISSIONS_COUNT}")
                logger.info(f"{'='*60}")
            
            success = fill_form(driver)
            
            if i < Config.SUBMISSIONS_COUNT - 1:
                logger.info(f"\n⏳ Пауза {Config.DELAY_BETWEEN_SUBMISSIONS} сек...")
                time.sleep(Config.DELAY_BETWEEN_SUBMISSIONS)
                
                # Перезагружаем страницу для следующего заполнения
                driver.get(Config.FORM_URL)
                time.sleep(2)
        
        logger.info("\n" + "="*60)
        logger.info("🎉 Все заполнения завершены!")
        logger.info("="*60)
        
    except KeyboardInterrupt:
        logger.warning("\n\n⚠ Прервано пользователем")
    except Exception as e:
        logger.error(f"\n❌ Ошибка: {e}")
    finally:
        if driver:
            logger.info("\n🔚 Закрытие браузера...")
            driver.quit()


if __name__ == "__main__":
    main()
