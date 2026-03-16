"""
Google Forms Auto-Filler с AI (Groq API)
Автоматически заполняет Google-форму, используя ИИ для генерации ответов.
Поддерживает все типы полей: текст, radio, checkbox, dropdown, дата, время, шкала.
"""

import time
import random
from datetime import datetime, timedelta
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait, Select
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from groq import Groq

# ==================== НАСТРОЙКИ ====================

# Groq API ключ (получите на https://console.groq.com/keys)
GROQ_API_KEY = "YOUR_GROQ_API_KEY_HERE"

# URL Google-формы
FORM_URL = "https://docs.google.com/forms/d/e/1FAIpQLSdawgsAEzFQXsQGG-asIg3BsTaDj4CJEpIFElLDmWzuDhHKGA/viewform"

# Модель Groq (быстрые модели: llama-3.1-8b-instant, mixtral-8x7b-32768)
GROQ_MODEL = "llama-3.1-8b-instant"

# Количество заполнений формы
SUBMISSIONS_COUNT = 1

# Задержка между заполнениями (секунды)
DELAY_BETWEEN_SUBMISSIONS = 5

# ==================== ИНИЦИАЛИЗАЦИЯ ====================

def setup_driver(headless=False):
    """Настройка Chrome WebDriver."""
    chrome_options = Options()
    if headless:
        chrome_options.add_argument("--headless=new")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--window-size=1920,1080")
    chrome_options.add_argument("--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
    chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
    chrome_options.add_experimental_option("useAutomationExtension", False)
    
    driver = webdriver.Chrome(options=chrome_options)
    driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
    return driver


def get_form_context(driver):
    """Извлекает контекст формы для отправки в AI."""
    context = []
    
    # Находим все видимые элементы формы
    elements = driver.find_elements(By.CSS_SELECTOR, 
        "div.freebirdFormviewerViewItemsItemItem, .freebirdFormviewerViewNumberedItemNumberLabel")
    
    for elem in elements[:10]:  # Ограничимся 10 элементами
        try:
            text = elem.text.strip()
            if text and len(text) < 500:
                context.append(text)
        except:
            pass
    
    return "\n".join(context)


def generate_ai_response(question_text, field_type, options=None):
    """Генерирует ответ на вопрос через Groq AI."""
    
    client = Groq(api_key=GROQ_API_KEY)
    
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
            model=GROQ_MODEL,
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
        return answer
        
    except Exception as e:
        print(f"  ⚠ Ошибка AI: {e}")
        return get_fallback_response(field_type, options)


def get_fallback_response(field_type, options=None):
    """Резервный ответ если AI недоступен."""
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
    """Определяет тип поля формы."""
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
    """Извлекает варианты ответов для поля выбора."""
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
    except:
        pass
    
    return options


def fill_text_field(element, value):
    """Заполняет текстовое поле."""
    try:
        # Ищем input внутри элемента
        input_field = element.find_element(By.TAG_NAME, "input")
        input_field.clear()
        input_field.send_keys(value)
        time.sleep(0.3)
        return True
    except:
        try:
            element.clear()
            element.send_keys(value)
            time.sleep(0.3)
            return True
        except:
            return False


def fill_radio_field(element, value, all_elements):
    """Выбирает radio button."""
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
            except:
                continue
        
        # Если не нашли точное совпадение - выбираем случайный
        for elem in all_elements:
            try:
                radio = elem.find_element(By.TAG_NAME, "input")
                radio.click()
                time.sleep(0.2)
                return True
            except:
                continue
    except:
        pass
    return False


def fill_checkbox_field(element, value, all_elements):
    """Отмечает checkbox."""
    try:
        for elem in all_elements:
            try:
                checkbox = elem.find_element(By.TAG_NAME, "input")
                if checkbox.is_selected():
                    continue
                checkbox.click()
                time.sleep(0.1)
            except:
                continue
        return True
    except:
        return False


def fill_dropdown_field(element, value):
    """Выбирает значение в dropdown."""
    try:
        select = Select(element)
        try:
            select.select_by_visible_text(value)
            return True
        except:
            # Если точного совпадения нет - выбираем по индексу
            select.select_by_index(random.randint(1, len(select.options) - 1))
            return True
    except:
        return False


def fill_date_field(element, value):
    """Заполняет поле даты."""
    try:
        input_field = element.find_element(By.TAG_NAME, "input")
        input_field.clear()
        input_field.send_keys(value)
        input_field.send_keys(Keys.TAB)
        time.sleep(0.3)
        return True
    except:
        return False


def fill_scale_field(element, value):
    """Выбирает значение на шкале."""
    try:
        # Ищем radio кнопки в шкале
        radios = element.find_elements(By.TAG_NAME, "input")
        if radios:
            # Выбираем случайное или близкое к значению
            idx = min(int(value) - 1, len(radios) - 1) if value.isdigit() else random.randint(0, len(radios) - 1)
            radios[idx].click()
            time.sleep(0.2)
            return True
    except:
        pass
    return False


def submit_form(driver):
    """Отправляет форму."""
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
                        print(f"✅ Кнопка найдена по селектору: {selector}")
                        return True
                except:
                    continue
        
        # Если не нашли по тексту - пробуем все кнопки
        all_buttons = driver.find_elements(By.CSS_SELECTOR, "button, div[role='button'], span[role='button']")
        print(f"🔍 Найдено кнопок: {len(all_buttons)}")
        
        if all_buttons:
            # Кликаем на последнюю видимую кнопку (обычно это "Отправить")
            for btn in reversed(all_buttons):
                try:
                    if btn.is_displayed():
                        btn_text = btn.text.strip()[:30]
                        print(f"📌 Клик по кнопке: {btn_text}")
                        btn.click()
                        time.sleep(1.5)
                        return True
                except:
                    continue
        
    except Exception as e:
        print(f"⚠ Ошибка отправки: {e}")
    
    # Пробуем отправить через Enter
    try:
        body = driver.find_element(By.TAG_NAME, "body")
        body.send_keys(Keys.ENTER)
        time.sleep(1)
        print("✅ Отправка через Enter")
        return True
    except:
        pass
    
    return False


def fill_form(driver):
    """Основная функция заполнения формы."""
    print("\n" + "="*50)
    print("📋 Заполнение Google-формы с AI")
    print("="*50)
    
    driver.get(FORM_URL)
    
    # Ждём загрузки формы - явное ожидание
    print("⏳ Ожидание загрузки формы...")
    try:
        WebDriverWait(driver, 15).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "input[type='text'], input[type='radio'], textarea"))
        )
        print("✅ Форма загружена")
    except Exception as e:
        print(f"⚠ Таймаут ожидания: {e}")
    
    time.sleep(2)  # Дополнительная пауза для JS
    
    # Получаем контекст формы для AI
    form_context = get_form_context(driver)
    print(f"\n📝 Контекст формы:\n{form_context[:300]}..." if len(form_context) > 300 else f"\n📝 Контекст формы:\n{form_context}")
    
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
            print(f"📌 Селектор: {selector}")
            break
    
    if not form_items:
        # Пробуем найти по input элементам
        inputs = driver.find_elements(By.CSS_SELECTOR, "input[type='text'], input[type='radio'], input[type='checkbox'], textarea")
        form_items = inputs
        print(f"📌 Найдено по input: {len(inputs)} элементов")
    
    print(f"\n🔍 Найдено элементов: {len(form_items)}")
    
    filled_count = 0
    
    for idx, item in enumerate(form_items, 1):
        try:
            # Получаем текст вопроса/лейбла
            question_text = ""
            try:
                label = item.find_element(By.CSS_SELECTOR, 
                    ".freebirdFormviewerViewItemsItemItemTitle, .itemTitle, label, span")
                question_text = label.text.strip()
            except:
                question_text = f"Вопрос {idx}"
            
            if not question_text:
                continue
            
            # Определяем тип поля
            field_type = detect_field_type(item)
            
            # Получаем варианты ответов если есть
            options = get_options_for_field(item)
            
            print(f"\n[{idx}] {question_text[:60]}..." if len(question_text) > 60 else f"\n[{idx}] {question_text}")
            print(f"    Тип: {field_type}" + (f" | Варианты: {options}" if options else ""))
            
            # Генерируем ответ через AI
            answer = generate_ai_response(question_text, field_type, options)
            print(f"    💬 AI ответ: {answer}")
            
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
                print(f"    ✅ Заполнено")
            else:
                print(f"    ⚠ Не удалось заполнить")
                
        except Exception as e:
            print(f"    ⚠ Ошибка: {e}")
            continue
    
    print(f"\n📊 Заполнено полей: {filled_count}/{len(form_items)}")
    
    # Отправка формы
    print("\n📤 Отправка формы...")
    if submit_form(driver):
        print("✅ Форма успешно отправлена!")
        return True
    else:
        print("⚠ Не удалось отправить форму")
        return False


def main():
    """Главная функция."""
    print("="*60)
    print("🤖 Google Forms AI Auto-Filler (Groq API)")
    print("="*60)
    print(f"Форма: {FORM_URL}")
    print(f"Groq модель: {GROQ_MODEL}")
    print(f"Заполнений: {SUBMISSIONS_COUNT}")
    print("="*60)
    
    driver = None
    
    try:
        driver = setup_driver(headless=False)  # Окно браузера для отладки
        print("✅ Браузер запущен\n")
        
        for i in range(SUBMISSIONS_COUNT):
            if SUBMISSIONS_COUNT > 1:
                print(f"\n{'='*60}")
                print(f"📝 Заполнение #{i + 1}/{SUBMISSIONS_COUNT}")
                print(f"{'='*60}")
            
            success = fill_form(driver)
            
            if i < SUBMISSIONS_COUNT - 1:
                print(f"\n⏳ Пауза {DELAY_BETWEEN_SUBMISSIONS} сек...")
                time.sleep(DELAY_BETWEEN_SUBMISSIONS)
                
                # Перезагружаем страницу для следующего заполнения
                driver.get(FORM_URL)
                time.sleep(2)
        
        print("\n" + "="*60)
        print("🎉 Все заполнения завершены!")
        print("="*60)
        
    except KeyboardInterrupt:
        print("\n\n⚠ Прервано пользователем")
    except Exception as e:
        print(f"\n❌ Ошибка: {e}")
    finally:
        if driver:
            print("\n🔚 Закрытие браузера...")
            driver.quit()


if __name__ == "__main__":
    main()
