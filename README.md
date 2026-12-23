# Deadline Bot

A Telegram bot for task management, deadline tracking, and smart reminders.

**Current version:** `1.0.0`

[English](#english) | [Русский](#русский)

---

# English

## About

**Deadline Bot** is a Telegram bot designed to help you organize your tasks, manage deadlines, and stay productive.

The bot provides tools for personal task management, flexible reminders, progress tracking, and collaborative task management.

## Features

- **Task management** — create, edit, delete, complete, and view tasks.
- **Deadline tracking** — set specific dates and times for task completion.
- **Task priorities** — assign importance levels to tasks.
- **Categories** — organize tasks by categories.
- **Checklists** — break tasks into smaller steps and track their completion.
- **Calendar** — view your tasks and deadlines in a calendar.
- **Statistics** — track completed tasks and monitor your productivity.
- **Time zone support** — configure your local time zone.
- **Flexible reminders** — customize reminder schedules and notification settings.
- **Repeated reminders** — receive additional notifications about important upcoming deadlines.
- **Quiet hours** — configure periods when notifications should be paused.
- **Collaborative tasks** — work with other users through shared tasks and subscribers.
- **Persistent storage** — user settings and task data are stored in an SQLite database.
- **Reminder recovery** — scheduled reminders are restored after restarting the bot.

## Requirements

- Python 3.10+
- Telegram Bot Token
- pip

## Installation

1. Clone the repository:

   ```bash
   git clone https://github.com/YOUR_USERNAME/YOUR_REPOSITORY.git
   cd YOUR_REPOSITORY
   ```

2. Create a virtual environment:

   ```bash
   python -m venv .venv
   ```

3. Activate it:

   **Windows:**

   ```bash
   .venv\Scripts\activate
   ```

   **Linux / macOS:**

   ```bash
   source .venv/bin/activate
   ```

4. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

## Configuration

Create a `.env` file in the project root and add your Telegram Bot Token:

```env
BOT_TOKEN=your_telegram_bot_token
```

**Important:** Never share your bot token or commit your `.env` file to the repository.

## Running

Start the bot:

```bash
python bot.py
```

Open your bot in Telegram and send `/start`.

## Project Structure

```text
deadline-bot/
├── bot.py              # Application entry point
├── config.py           # Configuration and constants
├── database.py         # SQLite database operations
├── handlers.py         # Telegram command and callback handlers
├── keyboards.py        # Telegram keyboards
├── views.py            # Message and interface formatting
├── reminders.py        # Reminder scheduling and management
├── utils.py            # Helper functions
├── requirements.txt    # Project dependencies
├── .env                # Environment variables (not committed)
└── .gitignore
```

## Technologies

- **Python** — main programming language.
- **python-telegram-bot** — Telegram Bot API integration.
- **SQLite** — persistent data storage.
- **JobQueue** — scheduled tasks and reminders.

---

# Русский

## О проекте

**Deadline Bot** — это Telegram-бот для управления задачами, отслеживания дедлайнов и организации личного времени.

Бот помогает планировать дела, контролировать сроки выполнения, получать своевременные напоминания и отслеживать собственную продуктивность.

## Возможности

- **Управление задачами** — создание, редактирование, удаление, просмотр и выполнение задач.
- **Контроль дедлайнов** — установка конкретной даты и времени выполнения.
- **Приоритеты задач** — настройка уровня важности каждой задачи.
- **Категории** — распределение задач по категориям для удобной организации.
- **Чек-листы** — разделение больших задач на небольшие этапы с отслеживанием прогресса.
- **Календарь** — просмотр задач и дедлайнов в календарном формате.
- **Статистика** — отслеживание выполненных задач и анализ продуктивности.
- **Часовые пояса** — настройка локального часового пояса пользователя.
- **Гибкие напоминания** — настройка времени и параметров уведомлений.
- **Повторные напоминания** — дополнительные уведомления о приближающихся дедлайнах.
- **Тихие часы** — настройка периодов, в которые уведомления не отправляются.
- **Совместные задачи** — возможность взаимодействовать с другими пользователями через общие задачи и подписчиков.
- **Постоянное хранение данных** — информация о задачах и настройках пользователей сохраняется в SQLite.
- **Восстановление напоминаний** — запланированные уведомления восстанавливаются после перезапуска бота.

## Требования

- Python 3.10+
- Токен Telegram-бота
- pip

## Установка

1. Клонируйте репозиторий:

   ```bash
   git clone https://github.com/YOUR_USERNAME/YOUR_REPOSITORY.git
   cd YOUR_REPOSITORY
   ```

2. Создайте виртуальное окружение:

   ```bash
   python -m venv .venv
   ```

3. Активируйте его:

   **Windows:**

   ```bash
   .venv\Scripts\activate
   ```

   **Linux / macOS:**

   ```bash
   source .venv/bin/activate
   ```

4. Установите зависимости:

   ```bash
   pip install -r requirements.txt
   ```

## Настройка

Создайте файл `.env` в корневой папке проекта и добавьте токен Telegram-бота:

```env
BOT_TOKEN=your_telegram_bot_token
```

**Важно:** Никогда не публикуйте токен бота и не добавляйте файл `.env` в Git.

## Запуск

Запустите бота командой:

```bash
python bot.py
```

После запуска откройте бота в Telegram и отправьте команду `/start`.

## Структура проекта

```text
deadline-bot/
├── bot.py              # Точка входа в приложение
├── config.py           # Конфигурация и константы
├── database.py         # Работа с базой данных SQLite
├── handlers.py         # Обработчики команд и callback-запросов
├── keyboards.py        # Клавиатуры Telegram
├── views.py            # Формирование сообщений и интерфейса
├── reminders.py        # Планирование и управление напоминаниями
├── utils.py            # Вспомогательные функции
├── requirements.txt    # Зависимости проекта
├── .env                # Переменные окружения (не публикуется)
└── .gitignore
```

## Используемые технологии

- **Python** — основной язык программирования.
- **python-telegram-bot** — взаимодействие с Telegram Bot API.
- **SQLite** — хранение данных.
- **JobQueue** — планирование задач и напоминаний.

---

**Deadline Bot v1.0.0**