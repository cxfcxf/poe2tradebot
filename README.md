# POE2 Trade Bot

Fully automated bot for Path of Exile 2 that monitors trade listings, automatically travels to seller hideouts, scans merchant inventory using computer vision, and purchases items based on configurable criteria.

## Features

- **Automated Trade Monitoring**: Watches trade website for new belt listings
- **Automatic Travel**: Clicks "Travel to Hideout" button and manages location transitions
- **State Machine**: Tracks player location (own hideout → loading → seller hideout)
- **Computer Vision**: Uses OpenCV grid slicing to detect belts in merchant inventory
- **Smart Purchasing**: Automatically buys white (normal) Heavy Belts under price threshold
- **Pixel-Based UI Detection**: Detects game UI elements without template images
- **Multi-threaded Architecture**: Separate threads for location monitoring, browser monitoring, and trade processing
- **Rate Limit Handling**: Automatically detects and handles trade website rate limits
- **Corrupted Item Filtering**: Skips corrupted belts even if price matches

## Architecture

The bot uses a multi-threaded OOP design with the `Bot` class managing 5 daemon threads:

1. **Own Hideout Monitor** (0.1s): Detects edit button pixels to confirm player is in own hideout
2. **Loading Screen Monitor** (0.1s): Detects loading screen during transitions
3. **Seller Hideout Monitor** (0.1s): Detects arrival at seller hideout and handles leaving after trade
4. **Browser Monitor** (configurable): Checks for new trade listings and clicks "Travel to Hideout"
5. **Trade Processor**: Scans merchant inventory, checks item properties via clipboard, and purchases qualifying items

## Setup

1. **Install dependencies**:
```bash
pip install -r requirements.txt
```

2. **Configure settings** in `config.json`:
```json
{
  "check_interval_seconds": 2,
  "max_items_to_process": 1,
  "max_exalted_price": 35
}
```

3. **Start Chrome with remote debugging**:
```bash
python open_browser.py
```
   - Manually log into pathofexile.com
   - Navigate to your trade search (e.g., Heavy Belt listings)

4. **Run the bot**:
```bash
python trade.py
```

## How It Works

### State Machine
```
unknown → own_hideout → loading → seller_hideout → loading → own_hideout
```

### Detection Methods

- **Pixel Detection**: UI elements (edit button, leave hideout, loading screen, merchant window) detected using 3-pixel color matching with tolerance
- **Grid Slicing**: Merchant inventory scanned as 12×12 grid (70px slots), belts detected via template matching on 2×1 slot regions
- **Clipboard Parsing**: Item properties (rarity, price, corrupted status) read via Ctrl+C

### Purchase Logic

Belts are purchased if ALL conditions met:
- Rarity: Normal (white)
- Price: ≤ configured max (default 35 Exalted)
- Currency: Exalted
- Not corrupted

## Configuration

### `config.json` Options

- `check_interval_seconds`: How often to check for new listings (default: 2)
- `max_items_to_process`: Max number of new items to process per cycle (default: 1)
- `max_exalted_price`: Maximum price in Exalted Orbs to purchase (default: 35)

### Pixel Coordinates

If your game resolution differs from 1920×1080, you may need to update pixel coordinates in `trade.py`:
- `EDIT_PIXELS`: Own hideout edit button
- `LEAVE_HIDEOUT_PIXELS`: Leave hideout button
- `LOADING_PIXELS`: Loading screen indicator
- `MERCHANT_PIXELS`: Merchant window header
- `MERCHANT_INVENTORY_OFFSET`: Merchant inventory position

## Template Images

- `locate_belt.png`: Partial belt template for grid slicing detection (must be exact pixel match from game)

## Requirements

- Windows OS (uses pygetwindow for window detection)
- Path of Exile 2 running in windowed/borderless mode
- Chrome browser
- Python 3.8+
- Logged into pathofexile.com in Chrome
- POE2 game client showing as "Online"

## Important Notes

- The bot uses **pixel-based detection** - game window must be visible and unobstructed
- Must be standing in your own hideout when starting the bot
- Browser must have an active trade search page open
- The bot will **automatically** travel, scan, buy, and return - no manual intervention needed
- Press **Ctrl+C** to stop (browser and game stay open)

## Safety Features

- Graceful shutdown on Ctrl+C
- Skips corrupted items
- Rate limit detection and auto-pause
- Validates item properties before purchase
- Thread-safe state management with locks
