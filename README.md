# POE2 Trade Bot

Automated trade monitoring bot for Path of Exile 2 that tracks item listings and can automatically interact with the trade website.

## Features

- Monitor specific trade searches for new items
- Get notifications when new items appear
- Simulate clicking "Whisper" button on trade website
- Simulate clicking "Travel to Hideout" button (requires you to be logged in to POE website)

## Setup

1. Install dependencies:
```bash
pip install -r requirements.txt
```

2. Configure your settings in `config.json`

3. Run the bot:
```bash
python main.py
```

## How It Works

The bot uses Selenium to interact with the POE2 trade website just like a real browser. When logged into the POE website, clicking the trade buttons will send commands directly to your game client.

## Important Notes

- You must be logged into pathofexile.com in the browser session
- Your POE2 game client must be running and show you as "Online"
- The bot will check for new listings every 30 seconds (configurable)
