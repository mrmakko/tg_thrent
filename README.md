# tg_rentbot

Dependency-free Telegram bot MVP for rental requests. It uses only Python stdlib, long polling, and SQLite.

## Files

- `bot.py`: Telegram long-polling bot and conversation flow
- `db.py`: SQLite helpers for sessions and submitted requests
- `config.example.json`: local config template
- `.gitignore`: ignores local config and SQLite files

## Setup

1. Copy `config.example.json` to `config.json`.
2. Fill in your bot token.
3. Optionally set `publication_chat_id` to a channel or chat where submissions should be posted.
4. Run:

```bash
python bot.py
```

The bot keeps a single editable summary message in the chat, stores submitted requests in SQLite, and forwards completed submissions to `publication_chat_id` when configured.

## Flow

- Choose `housing`, `transport`, or `both`
- Enter the common rental period as `DD.MM.YY - DD.MM.YY`
- Fill the relevant housing and/or transport fields
- Review the summary
- Use `Edit` to jump back to any previous field
- Use `Send` to store the request and optionally publish it

## Fields

Housing requests collect island, multi-area coverage, house or condo type, bedrooms, budget range, and optional requirements.

Transport requests collect type (`motorbike` or `car`), class, an optional model, optional requirements, and pickup vs delivery details when delivery is needed.

Car classes: `small`, `SUV`, `premium`, `7-seater`, `pickup`.

Motorbike classes: `small`, `mid size`, `sport`.

Delivery uses fixed 2-hour slots from `09:00-11:00` through `19:00-21:00`. Places are `Airport`, `Raja Ferry`, `Seatran Ferry`, or a Google Maps/Telegram location.

## Storage

The SQLite file defaults to `rentbot.sqlite3` in the project directory. Sessions are persisted so the bot can resume after a restart.
