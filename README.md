# Deadline Bot

A Telegram bot for managing tasks, tracking deadlines, and receiving timely reminders.

**Current version:** `0.1.0`

[English](#english) | [Русский](#русский)

---

# English

## About

Deadline Bot is a Telegram bot that helps you organize your tasks, keep track of deadlines, and receive automatic reminders.

## Features

- **Task management** — create, view, and manage tasks.
- **Deadline tracking** — set deadlines with specific dates and times.
- **Automatic reminders** — receive notifications about upcoming deadlines.
- **Task priorities** — assign importance levels to tasks.
- **Time zone support** — configure your local time zone.
- **Persistent storage** — task data is stored in an SQLite database.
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

**Important:** Never share your bot token or commit your `.env` file.

## Running

Start the bot:

```bash
python bot.py
```

Open your bot in Telegram and send `/start`.

## Project Structure

```text
deadline-bot/
├── bot.py
├── config.py
├── database.py
├── handlers.py
├── keyboards.py
├── reminders.py
├── utils.py
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```

## Technologies

- Python
- python-telegram-bot
- SQLite
- JobQueue

---

# Русский

## О проекте

Deadline Bot — это Telegram-бот для управления задачами, отслеживания дедлайнов и получения автоматических напоминаний.

## Возможности

- **Управление задачами** — создание, просмотр и управление задачами.
- **Отслеживание дедлайнов** — установка даты и времени выполнения.
- **Автоматические напоминания** — уведомления о приближающихся дедлайнах.
- **Приоритеты задач** — возможность указывать важность задач.
- **Поддержка часовых поясов** — настройка локального часового пояса.
- **Хранение данных** — информация о задачах сохраняется в базе данных SQLite.
- **Восстановление напоминаний** — запланированные напоминания восстанавливаются после перезапуска бота.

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
├── bot.py
├── config.py
├── database.py
├── handlers.py
├── keyboards.py
├── reminders.py
├── utils.py
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```

## Используемые технологии

- Python
- python-telegram-bot
- SQLite
- JobQueue

---

**Deadline Bot v0.2.0**
