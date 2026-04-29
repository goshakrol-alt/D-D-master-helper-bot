"""
D&D 5e API Client - Просмотр монстров, заклинаний и классов
Оптимизированная версия с кэшированием и защитой от зависаний
Версия: 2.0 | Автор: Vitalisimus
"""

# =============================================================================
# ИМПОРТ БИБЛИОТЕК
# =============================================================================

import FreeSimpleGUI as sg          # Создание графического интерфейса
import requests                     # HTTP-запросы к API
import translators as ts            # Перевод текста через Google Translate
import hashlib                      # Создание хэшей для кэширования
import json                         # Работа с JSON-данными
import time                         # Работа со временем (TTL кэша)
import concurrent.futures           # Потоки для таймаутов перевода
from functools import lru_cache     # Кэширование результатов функций


# =============================================================================
# КОНФИГУРАЦИОННЫЕ ПАРАМЕТРЫ (изменяются пользователем)
# =============================================================================

API_BASE_URL = "https://dnd5eapi.co/api/2014/"     # Базовый адрес API D&D
REQUEST_TIMEOUT = 10                               # Таймаут запросов (сек)
TRANSLATION_TIMEOUT = 15                           # Таймаут перевода (сек)
CACHE_TTL = 3600                                   # Время жизни кэша (1 час)
MAX_LIST_ITEMS = 100                               # Максимум элементов в списке
MAX_ACTIONS = 10                                   # Максимум действий монстра
MAX_DESC_LENGTH = 200                              # Максимальная длина описания


# =============================================================================
# СЛОВАРИ ДЛЯ ПЕРЕВОДА (локальная замена без API)
# =============================================================================

# Перевод характеристик персонажа (статов)
# Используется для мгновенного отображения без обращения к переводчику
STATS_TRANSLATION = {
    "strength": "СИЛ",       # Сила - влияет на атаку в ближнем бою
    "dexterity": "ЛОВ",      # Ловкость - влияет на инициативу и броню
    "constitution": "ТЕЛ",   # Телосложение - влияет на здоровье
    "intelligence": "ИНТ",   # Интеллект - влияет на магию (волшебник)
    "wisdom": "МУД",         # Мудрость - влияет на магию (жрец, друид)
    "charisma": "ХАР"        # Харизма - влияет на магию (бард, колдун)
}

# Соответствие категорий (русское название → путь в API)
CATEGORIES = {
    "Монстры": "monsters",        # Существа и чудовища
    "Заклинания": "spells",       # Магические заклинания
    "Классы": "classes",          # Игровые классы
    "Особенности": "features",    # Классовые особенности
    "Черты рас": "traits",        # Расовые черты
    "Расы": "races"               # Игровые расы
}

# Локальный словарь для быстрого перевода игровых терминов
# Экономит время и интернет-трафик
GAMING_DICTIONARY = {
    # Существа
    "dragon": "дракон", "lich": "лич", "vampire": "вампир",
    "goblin": "гоблин", "orc": "орк", "troll": "тролль",
    "demon": "демон", "angel": "ангел", "elemental": "элементаль",
    
    # Действия и атаки
    "attack": "атака", "bite": "укус", "claw": "коготь",
    "breath": "дыхание", "magic": "магия", "spell": "заклинание",
    
    # Состояния
    "stunned": "оглушён", "poisoned": "отравлен", 
    "paralyzed": "парализован", "frightened": "напуган",
    
    # Характеристики
    "strength": "сила", "dexterity": "ловкость",
    "constitution": "телосложение", "intelligence": "интеллект",
    "wisdom": "мудрость", "charisma": "харизма",
    
    # Прочее
    "damage": "урон", "healing": "лечение", "resistance": "сопротивление"
}


# =============================================================================
# КЛАСС 1: TTLCache (Кэш с автоматическим удалением)
# =============================================================================

class TTLCache:
    """
    Кэш с временем жизни элементов (Time-To-Live).
    
    Автоматически удаляет данные, которые старше заданного времени,
    и ограничивает максимальное количество элементов.
    
    Пример:
        cache = TTLCache(ttl=3600, max_size=100)
        cache.set("ключ", "данные")
        data = cache.get("ключ")  # Вернёт "данные" если не устарело
    """
    
    def __init__(self, ttl=CACHE_TTL, max_size=200):
        """
        Создаёт новый кэш.
        
        Аргументы:
            ttl: Время жизни элемента в секундах (по умолчанию 3600)
            max_size: Максимальное количество элементов (по умолчанию 200)
        """
        self._cache = {}          # {ключ: (значение, время_создания)}
        self._ttl = ttl           # Время жизни в секундах
        self._max_size = max_size # Лимит количества элементов
    
    def _is_fresh(self, timestamp):
        """
        Проверяет, не устарели ли данные.
        
        Аргументы:
            timestamp: Время создания элемента (в секундах)
        
        Возвращает:
            True если данные актуальны, False если устарели
        """
        return time.time() - timestamp < self._ttl
    
    def get(self, key):
        """
        Получает значение из кэша.
        
        Аргументы:
            key: Ключ для поиска
        
        Возвращает:
            Значение из кэша или None, если данных нет или они устарели
        """
        if key in self._cache:
            value, timestamp = self._cache[key]
            if self._is_fresh(timestamp):
                return value
            # Удаляем устаревшие данные
            del self._cache[key]
        return None
    
    def set(self, key, value):
        """
        Сохраняет значение в кэш.
        
        Аргументы:
            key: Ключ для сохранения
            value: Сохраняемое значение
        """
        # При переполнении удаляем самый старый элемент
        if len(self._cache) >= self._max_size:
            oldest = min(self._cache.keys(), 
                        key=lambda k: self._cache[k][1])
            del self._cache[oldest]
        
        self._cache[key] = (value, time.time())
    
    def clear(self):
        """Полностью очищает кэш (удаляет все элементы)"""
        self._cache.clear()
    
    def size(self):
        """Возвращает текущее количество элементов в кэше"""
        return len(self._cache)


# =============================================================================
# ГЛОБАЛЬНЫЕ ЭКЗЕМПЛЯРЫ КЭШЕЙ
# =============================================================================

api_cache = TTLCache(max_size=50)      # Кэш для ответов API
translation_cache = TTLCache(max_size=300)  # Кэш для переводов


# =============================================================================
# ФУНКЦИИ РАБОТЫ С API
# =============================================================================

@lru_cache(maxsize=128)
def fetch_from_api(endpoint):
    """
    Загружает данные из API D&D.
    
    Аргументы:
        endpoint: Путь к сущности (например, "monsters/dragon")
    
    Возвращает:
        Словарь с данными или None при ошибке
    
    Особенности:
        - Кэширует результаты для повторных вызовов
        - Обрабатывает таймауты и ошибки сети
    """
    cache_key = f"api:{endpoint}"
    
    # Проверяем кэш
    cached = api_cache.get(cache_key)
    if cached:
        return cached
    
    try:
        # Выполняем запрос
        url = f"{API_BASE_URL}{endpoint}"
        response = requests.get(url, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()  # Проверяем статус ответа
        
        # Парсим JSON
        data = response.json()
        
        # Сохраняем в кэш
        api_cache.set(cache_key, data)
        return data
        
    except requests.exceptions.Timeout:
        print(f"[Ошибка] Таймаут при запросе: {endpoint}")
        return None
    except requests.exceptions.RequestException as e:
        print(f"[Ошибка] Сеть: {e}")
        return None
    except json.JSONDecodeError as e:
        print(f"[Ошибка] JSON: {e}")
        return None


# =============================================================================
# ФУНКЦИИ ПЕРЕВОДА (С ЗАЩИТОЙ ОТ ЗАВИСАНИЙ)
# =============================================================================

def quick_local_translate(text):
    """
    Быстрый перевод с использованием локального словаря.
    Работает мгновенно, без обращения к интернету.
    
    Аргументы:
        text: Текст для перевода
    
    Возвращает:
        Текст с заменёнными словами из словаря
    """
    if not text:
        return text
    
    result = text
    # Сортируем по длине (сначала длинные фразы)
    sorted_words = sorted(GAMING_DICTIONARY.items(), 
                         key=lambda x: len(x[0]), reverse=True)
    
    for english, russian in sorted_words:
        # Заменяем с учётом регистра
        result = result.replace(english, russian)
        result = result.replace(english.capitalize(), russian.capitalize())
        result = result.replace(english.upper(), russian.upper())
    
    return result


def translate_with_timeout(text, enabled, timeout=TRANSLATION_TIMEOUT):
    """
    Переводит текст с защитой от зависаний.
    
    Алгоритм работы:
        1. Проверяет включён ли перевод
        2. Ищет перевод в кэше
        3. Запускает перевод в отдельном потоке
        4. Ждёт результат не более timeout секунд
        5. При таймауте возвращает оригинал
    
    Аргументы:
        text: Текст для перевода
        enabled: Включён ли перевод (True/False)
        timeout: Максимальное время ожидания в секундах
    
    Возвращает:
        Переведённый текст или оригинал при ошибке/таймауте
    """
    # Перевод выключен или текст пустой
    if not enabled or not text or len(text) < 2:
        return text
    
    # Проверяем кэш переводов
    cache_key = hashlib.md5(text.encode()).hexdigest()
    cached = translation_cache.get(cache_key)
    if cached:
        return cached
    
    # Для коротких текстов используем локальный словарь
    if len(text) < 100:
        local_result = quick_local_translate(text)
        if local_result != text:
            translation_cache.set(cache_key, local_result)
            return local_result
    
    # Функция перевода для выполнения в потоке
    def do_online_translate():
        try:
            return ts.translate_text(
                text,
                translator='google',
                from_language='en',
                to_language='ru'
            )
        except Exception as e:
            print(f"[Ошибка перевода] {e}")
            return text
    
    # Запускаем с таймаутом
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(do_online_translate)
            translated = future.result(timeout=timeout)
            
            # Сохраняем успешный перевод в кэш
            if translated and translated != text:
                translation_cache.set(cache_key, translated)
                return translated
            return text
            
    except concurrent.futures.TimeoutError:
        print(f"[Таймаут] Перевод отменён ({timeout} сек): {text[:50]}...")
        return text
    except Exception as e:
        print(f"[Ошибка] {e}")
        return text


def translate(text, enabled):
    """
    Основная функция перевода (обёртка с таймаутом).
    
    Аргументы:
        text: Текст для перевода
        enabled: Включён ли перевод
    
    Возвращает:
        Переведённый текст или оригинал
    """
    return translate_with_timeout(text, enabled)


# =============================================================================
# ФУНКЦИИ ФОРМАТИРОВАНИЯ ДАННЫХ
# =============================================================================

def parse_armor_class(data):
    """
    Преобразует класс брони (AC) из API в читаемую строку.
    
    API может вернуть:
    - Число (простой монстр)
    - Словарь (один тип брони)
    - Список словарей (несколько способов защиты)
    
    Аргументы:
        data: Сырые данные AC от API
    
    Возвращает:
        Отформатированную строку (например: "17 (natural armor)")
    """
    if not data:
        return "Н/Д"
    
    # Случай 1: Список словарей
    if isinstance(data, list) and data and isinstance(data[0], dict):
        return f"{data[0].get('value', '?')} ({data[0].get('type', 'обычный')})"
    
    # Случай 2: Один словарь
    if isinstance(data, dict):
        return f"{data.get('value', '?')} ({data.get('type', 'обычный')})"
    
    # Случай 3: Простое число или строка
    return str(data)


def format_monster_stats(raw_data, translate_flag):
    """
    Форматирует базовую статистику монстра.
    
    Аргументы:
        raw_data: Сырые данные монстра от API
        translate_flag: Включён ли перевод
    
    Возвращает:
        Список строк с отформатированными характеристиками
    """
    lines = []
    
    # Очки здоровья и кости хитов
    hp = raw_data.get('hit_points', '?')
    hit_dice = raw_data.get('hit_dice', '')
    if hit_dice:
        lines.append(f"❤️ ОЗ: {hp} ({hit_dice})")
    else:
        lines.append(f"❤️ ОЗ: {hp}")
    
    # Класс брони
    lines.append(f"🛡 КБ: {parse_armor_class(raw_data.get('armor_class'))}")
    
    # Характеристики (статы) с модификаторами
    stats = []
    for eng, rus in STATS_TRANSLATION.items():
        value = raw_data.get(eng, 10)
        modifier = (value - 10) // 2
        sign = '+' if modifier >= 0 else ''
        stats.append(f"{rus}: {value} ({sign}{modifier})")
    lines.append(f"📊 ХАРАКТЕРИСТИКИ: {' | '.join(stats)}")
    
    return lines


def format_monster_actions(raw_data, translate_flag):
    """
    Форматирует действия и атаки монстра.
    
    Аргументы:
        raw_data: Сырые данные монстра от API
        translate_flag: Включён ли перевод
    
    Возвращает:
        Список строк с действиями монстра
    """
    lines = []
    actions = raw_data.get('actions', [])
    
    if not actions:
        return lines
    
    # Заголовок секции
    title = "⚔️ ДЕЙСТВИЯ:" if translate_flag else "⚔️ ACTIONS:"
    lines.append(f"\n{title}")
    
    # Перебираем действия (ограниченное количество)
    for action in actions[:MAX_ACTIONS]:
        name = action.get('name', '?')
        desc = action.get('desc', '')
        
        # Переводим описание действия
        if translate_flag and desc:
            desc = translate(desc[:MAX_DESC_LENGTH], True)
            if len(desc) > MAX_DESC_LENGTH:
                desc = desc[:MAX_DESC_LENGTH] + "..."
        
        lines.append(f" • {name}: {desc}")
    
    return lines


def format_race_info(raw_data, translate_flag):
    """
    Форматирует информацию о расе.
    
    Аргументы:
        raw_data: Сырые данные расы от API
        translate_flag: Включён ли перевод
    
    Возвращает:
        Список строк с информацией о расе
    """
    lines = []
    
    # Скорость передвижения
    speed = raw_data.get('speed', '?')
    lines.append(f"🏃 СКОРОСТЬ: {speed} футов")
    
    # Бонусы к характеристикам
    bonuses = raw_data.get('ability_bonuses', [])
    if bonuses:
        bonus_texts = []
        for bonus in bonuses:
            ability = bonus['ability_score']['name']
            if translate_flag:
                ability = translate(ability, True)
            bonus_texts.append(f"+{bonus['bonus']} {ability}")
        lines.append(f"🎭 БОНУСЫ: {', '.join(bonus_texts)}")
    
    return lines


def format_class_info(raw_data, translate_flag):
    """
    Форматирует информацию об игровом классе.
    
    Аргументы:
        raw_data: Сырые данные класса от API
        translate_flag: Включён ли перевод
    
    Возвращает:
        Список строк с информацией о классе
    """
    lines = []
    
    # Кость хитов (определяет здоровье)
    hit_die = raw_data.get('hit_die', '?')
    lines.append(f"🎲 КОСТЬ ХИТОВ: d{hit_die}")
    
    # Владения (броня, оружие, инструменты)
    proficiencies = raw_data.get('proficiencies', [])
    if proficiencies:
        prof_names = []
        for prof in proficiencies[:15]:
            name = prof.get('name', '?')
            if translate_flag:
                name = translate(name, True)
            prof_names.append(name)
        lines.append(f"📚 ВЛАДЕНИЕ: {', '.join(prof_names)}")
    
    # Спасброски (характеристики с преимуществом)
    saving_throws = raw_data.get('saving_throws', [])
    if saving_throws:
        save_names = []
        for save in saving_throws:
            name = save.get('name', '?')
            # Переводим названия характеристик
            for eng, rus in STATS_TRANSLATION.items():
                if eng in name.lower():
                    name = rus
                    break
            if translate_flag and name == save.get('name', '?'):
                name = translate(name, True)
            save_names.append(name)
        lines.append(f"🛡 СПАСБРОСКИ: {', '.join(save_names)}")
    
    return lines


def format_general_description(raw_data, translate_flag):
    """
    Форматирует общее описание (для заклинаний, особенностей и т.д.).
    
    Аргументы:
        raw_data: Сырые данные от API
        translate_flag: Включён ли перевод
    
    Возвращает:
        Список строк с описанием
    """
    lines = []
    description = raw_data.get('desc', [])
    
    if not description:
        return lines
    
    title = "\n📖 ОПИСАНИЕ:" if translate_flag else "\n📖 DESCRIPTION:"
    lines.append(title)
    
    # Преобразуем описание в строку
    if isinstance(description, list):
        text = '\n'.join(description)
    else:
        text = str(description)
    
    # Переводим, если нужно
    if translate_flag:
        text = translate(text[:1000], True)  # Ограничиваем длину
    
    lines.append(text)
    return lines


def build_display_text(raw_data, category_key, translate_flag):
    """
    Собирает итоговый текст для отображения в интерфейсе.
    
    Аргументы:
        raw_data: Сырые данные от API
        category_key: Категория сущности (monsters, classes, races)
        translate_flag: Включён ли перевод
    
    Возвращает:
        Готовый текст для показа пользователю
    """
    # Проверка наличия данных
    if not raw_data:
        return "\n".join([
            "⚠️ ДАННЫЕ НЕ НАЙДЕНЫ",
            "═" * 75,
            "Возможные причины:",
            "• Отсутствует подключение к интернету",
            "• API временно недоступно",
            "• Неверный идентификатор сущности",
            "═" * 75
        ])
    
    # Формируем заголовок
    name = raw_data.get('name', 'БЕЗ НАЗВАНИЯ')
    header = f"🌟 {name.upper()}"
    if translate_flag:
        translated_name = translate(name, True)
        if translated_name != name:
            header += f" ({translated_name})"
    
    # Собираем содержимое
    lines = [header, "═" * 75]
    
    # Выбираем форматтер в зависимости от категории
    if category_key == "monsters":
        lines.extend(format_monster_stats(raw_data, translate_flag))
        lines.extend(format_monster_actions(raw_data, translate_flag))
        lines.extend(format_general_description(raw_data, translate_flag))
    
    elif category_key == "races":
        lines.extend(format_race_info(raw_data, translate_flag))
        lines.extend(format_general_description(raw_data, translate_flag))
    
    elif category_key == "classes":
        lines.extend(format_class_info(raw_data, translate_flag))
        lines.extend(format_general_description(raw_data, translate_flag))
    
    else:  # spells, features, traits
        lines.extend(format_general_description(raw_data, translate_flag))
    
    # Завершающая линия
    lines.append("═" * 75)
    
    return '\n'.join(lines)


def get_filtered_item_list(category_name, first_letter):
    """
    Получает список элементов категории, отфильтрованный по первой букве.
    
    Аргументы:
        category_name: Русское название категории (из CATEGORIES)
        first_letter: Буква для фильтрации (a-z)
    
    Возвращает:
        Отсортированный список идентификаторов элементов
    """
    # Получаем путь к API
    api_path = CATEGORIES.get(category_name)
    if not api_path:
        return []
    
    # Загружаем список
    data = fetch_from_api(api_path)
    if not data:
        return []
    
    # Фильтруем по букве
    letter = first_letter.lower().strip()
    results = data.get('results', [])
    
    filtered = [
        item['index'] for item in results
        if item['index'].startswith(letter)
    ]
    
    filtered.sort()
    return filtered[:MAX_LIST_ITEMS]


# =============================================================================
# ПОСТРОЕНИЕ ГРАФИЧЕСКОГО ИНТЕРФЕЙСА
# =============================================================================

def create_main_window():
    """
    Создаёт и настраивает главное окно приложения.
    
    Возвращает:
        Объект окна PySimpleGUI
    """
    # Устанавливаем тему оформления
    sg.theme('LightGrey1')
    
    # Описание расположения элементов (layout)
    layout = [
        # Строка 1: Заголовок
        [sg.Text("📚 D&D 5e Library Pro", font=("Arial", 20, "bold"))],
        
        # Строка 2: Выбор категории и перевод
        [
            sg.Combo(
                list(CATEGORIES.keys()),
                key="-CATEGORY-",
                readonly=True,
                expand_x=True,
                default_value="Монстры"
            ),
            sg.Checkbox(
                "Переводить на русский",
                key="-TRANSLATE-",
                default=False,  # Выключен по умолчанию для быстрого запуска
                tooltip="Включите для перевода (может работать медленно)"
            ),
        ],
        
        # Строка 3: Фильтр по букве и кнопки
        [
            sg.Text("Первая буква (a-z) искомого объекта:", size=(16, 3)),
            sg.Input(
                key="-LETTER-",
                size=(5, 1),
                tooltip="Введите английскую букву для фильтрации"
            ),
            sg.Button("Показать список", bind_return_key=True),
            sg.Button("Очистить кэш", key="-CLEAR_CACHE-"),
        ],
        
        # Строка 4: Основная панель (список слева, текст справа)
        [
            sg.Pane([
                # Левая колонка: список элементов
                sg.Column([
                    [sg.Listbox(
                        values=[],
                        key="-ITEM_LIST-",
                        size=(35, 25),
                        enable_events=True,
                        expand_y=True
                    )]
                ], expand_y=True),
                
                # Правая колонка: многострочное поле вывода
                sg.Column([
                    [sg.Multiline(
                        size=(80, 25),
                        key="-OUTPUT-",
                        font=("Consolas", 10),
                        disabled=True,
                        expand_x=True,
                        expand_y=True
                    )]
                ], expand_x=True, expand_y=True)
            ], orientation='h', expand_x=True, expand_y=True),
        ],
        
        # Строка 5: Статус-бар и кнопка выхода
        [
            sg.StatusBar(
                "✅ Готов к работе. Выберите категорию и букву",
                key="-STATUS-",
                expand_x=True
            ),
            sg.Button("Выход", button_color="red")
        ]
    ]
    
    # Создаём окно
    window = sg.Window("D&D master's helper" , layout, resizable=True, finalize=True)
    window.maximize()  # Разворачиваем на весь экран
    
    return window


# =============================================================================
# ГЛАВНЫЙ ЦИКЛ ПРОГРАММЫ
# =============================================================================

def main():
    """
    Главная функция приложения.
    Обрабатывает все события пользователя и управляет интерфейсом.
    """
    # Создаём окно
    window = create_main_window()
    
    # Флаг для предотвращения повторных вызовов при загрузке
    is_loading = False
    
    # Основной цикл обработки событий
    while True:
        # Ожидаем событие с таймаутом 100 мс (для отзывчивости)
        event, values = window.read(timeout=100)
        
        # Закрытие окна
        if event in (sg.WIN_CLOSED, "Выход"):
            break
        
        # Очистка кэша
        if event == "-CLEAR_CACHE-":
            api_cache.clear()
            translation_cache.clear()
            window["-STATUS-"].update("🧹 Кэш очищен")
            window["-ITEM_LIST-"].update(values=[])
            window["-OUTPUT-"].update("")
            continue
        
        # Загрузка списка элементов
        if event == "Показать список" and not is_loading:
            category = values["-CATEGORY-"]
            if not category:
                sg.popup_error("Пожалуйста, выберите категорию!")
                continue
            
            # Обновляем статус
            window["-STATUS-"].update(f"📥 Загрузка списка {category}...")
            window.refresh()
            
            # Получаем список
            letter = values["-LETTER-"]
            items = get_filtered_item_list(category, letter)
            
            # Обновляем интерфейс
            window["-ITEM_LIST-"].update(values=items)
            
            if items:
                window["-STATUS-"].update(f"✅ Найдено: {len(items)} элементов")
            else:
                window["-STATUS-"].update("❌ Ничего не найдено. Попробуйте другую букву.")
        
        # Показ детальной информации
        if event == "-ITEM_LIST-" and values["-ITEM_LIST-"] and not is_loading:
            category = values["-CATEGORY-"]
            if not category:
                continue
            
            # Получаем данные
            item_id = values["-ITEM_LIST-"][0]
            translate_flag = values["-TRANSLATE-"]
            api_path = f"{CATEGORIES[category]}/{item_id}"
            
            # Обновляем статус
            window["-STATUS-"].update(f"📖 Загрузка {item_id}...")
            window["-OUTPUT-"].update("⌛ Загрузка данных...")
            window.refresh()
            
            # Устанавливаем флаг загрузки
            is_loading = True
            
            try:
                # Загружаем данные из API
                data = fetch_from_api(api_path)
                
                # Форматируем текст для отображения
                text = build_display_text(data, CATEGORIES[category], translate_flag)
                window["-OUTPUT-"].update(text)
                window["-STATUS-"].update(f"✅ {item_id}")
                
            except Exception as e:
                # Обработка ошибок
                error_text = f"❌ Ошибка при загрузке {item_id}:\n\n{str(e)}"
                window["-OUTPUT-"].update(error_text)
                window["-STATUS-"].update(f"❌ Ошибка: {item_id}")
            
            finally:
                is_loading = False
    
    # Закрываем окно
    window.close()


# =============================================================================
# ТОЧКА ВХОДА В ПРОГРАММУ
# =============================================================================

if __name__ == "__main__":
    main()


# =============================================================================
# ГЛОССАРИЙ ПЕРЕМЕННЫХ И ФУНКЦИЙ
# =============================================================================

"""
┌─────────────────────────────────────────────────────────────────────────────┐
│                         ГЛОССАРИЙ ПЕРЕМЕННЫХ                                │
└─────────────────────────────────────────────────────────────────────────────┘

ГЛОБАЛЬНЫЕ КОНСТАНТЫ (настройки приложения)
============================================
API_BASE_URL         - Базовый адрес API D&D 5e (https://dnd5eapi.co/api/2014/)
REQUEST_TIMEOUT      - Таймаут для HTTP-запросов в секундах (по умолчанию 10)
TRANSLATION_TIMEOUT  - Таймаут для перевода в секундах (по умолчанию 15)
CACHE_TTL            - Время жизни элементов кэша в секундах (1 час = 3600)
MAX_LIST_ITEMS       - Максимум элементов в выпадающем списке (100)
MAX_ACTIONS          - Максимум действий монстра для отображения (10)
MAX_DESC_LENGTH      - Максимальная длина описания в символах (200)

СЛОВАРИ ДЛЯ ЛОКАЛИЗАЦИИ
=======================
STATS_TRANSLATION    - Перевод названий характеристик (strength → СИЛ)
CATEGORIES           - Соответствие категорий (Монстры → monsters)
GAMING_DICTIONARY    - Локальный словарь игровых терминов

КЛАССЫ
======
TTLCache            - Кэш с автоматическим удалением устаревших данных
  _cache            - Словарь для хранения {ключ: (значение, timestamp)}
  _ttl              - Время жизни элемента в секундах
  _max_size         - Максимальное количество элементов
  _is_fresh()       - Проверка актуальности данных
  get()             - Получение значения из кэша
  set()             - Сохранение значения в кэш
  clear()           - Очистка кэша
  size()            - Количество элементов в кэше

ГЛОБАЛЬНЫЕ ЭКЗЕМПЛЯРЫ
=====================
api_cache           - Кэш для ответов API
translation_cache   - Кэш для результатов переводов

ФУНКЦИИ API
===========
fetch_from_api()    - Загрузка данных из API с кэшированием
  endpoint          - Путь к сущности в API
  cache_key         - Ключ для кэша (api:monsters/dragon)
  url               - Полный URL для запроса

ФУНКЦИИ ПЕРЕВОДА
================
quick_local_translate()    - Быстрый перевод из локального словаря
  text                     - Исходный текст
  result                   - Результат с заменёнными словами

translate_with_timeout()   - Перевод с защитой от зависаний
  enabled                  - Флаг включения перевода
  timeout                  - Максимальное время ожидания (сек)
  cache_key                - MD5-хэш текста для кэша

translate()                - Основная функция перевода (обёртка)

ФУНКЦИИ ФОРМАТИРОВ
======================
parse_armor_class()        - Парсинг класса брони из разных форматов
format_monster_stats()     - Базовые характеристики монстра
format_monster_actions()   - Действия и атаки монстра
format_race_info()         - Информация о расе
format_class_info()        - Информация о классе
format_general_description() - Общее описание сущности
build_display_text()       - Сборка итогового текста
get_filtered_item_list()   - Получение отфильтрованного списка

ПЕРЕМЕННЫЕ GUI
==============
window                     - Главное окно приложения
layout                     - Описание расположения элементов
event                      - Событие от пользователя
values                     - Значения всех элементов ввода

КЛЮЧИ ЭЛЕМЕНТОВ GUI
===================
-CATEGORY-                 - Выпадающий список категорий
-TRANSLATE-                - Чекбокс включения перевода
-LETTER-                   - Поле ввода буквы для фильтрации
-CLEAR_CACHE-              - Кнопка очистки кэша
-ITEM_LIST-                - Список элементов (Listbox)
-OUTPUT-                   - Поле вывода текста (Multiline)
-STATUS-                   - Статус-бар

ПРОЧИЕ ПЕРЕМЕННЫЕ
================
is_loading                 - Флаг загрузки (защита от повторных вызовов)
item_id                    - Идентификатор выбранного элемента
category                   - Выбранная категория
translate_flag             - Флаг включения перевода

┌─────────────────────────────────────────────────────────────────────────────┐
│                         КОНЕЦ ГЛОССАРИЯ                                     │
└─────────────────────────────────────────────────────────────────────────────┘
"""