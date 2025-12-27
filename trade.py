"""
POE2 Trade Bot - Trade Monitor
Connects to existing browser and monitors for new items
"""
# pylint: disable=line-too-long,bare-except,broad-except,broad-exception-caught,missing-function-docstring,missing-module-docstring,missing-class-docstring
# flake8: noqa: E501,E722

# Standard library imports
import json
import random
import re
import threading
import time
from datetime import datetime

# Third-party imports
import cv2
import numpy as np
import pyautogui
import pygetwindow as gw
import pyperclip
from colorama import Fore, Style, init
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By

# Initialize colorama for Windows
init()

def parse_item_from_clipboard(clipboard_text):
    """
    Parse POE2 item data from clipboard
    Returns dict with rarity, price_quantity, price_currency
    """
    if not clipboard_text:
        return None

    result = {
        'rarity': None,
        'price_quantity': None,
        'price_currency': None
    }

    # Parse rarity
    rarity_match = re.search(r'Rarity:\s*(\w+)', clipboard_text)
    if rarity_match:
        rarity = rarity_match.group(1).lower()
        if rarity == 'normal':
            result['rarity'] = 'white'
        elif rarity == 'rare':
            result['rarity'] = 'yellow'
        elif rarity == 'magic':
            result['rarity'] = 'blue'

    # Parse price from "Note: ~b/o 100 exalted"
    price_match = re.search(r'Note:.*?(\d+)\s*(\w+)', clipboard_text, re.IGNORECASE)
    if price_match:
        result['price_quantity'] = int(price_match.group(1))
        result['price_currency'] = price_match.group(2).upper()

    return result

print(f"""
{Fore.CYAN}╔═══════════════════════════════════════╗
║     POE2 Trade Monitor (MT)           ║
╚═══════════════════════════════════════╝{Style.RESET_ALL}
""")

# Global state management
class BotState:
    def __init__(self):
        self.lock = threading.Lock()
        self.location = "unknown"  # unknown, own_hideout, loading, seller_hideout
        self.merchant_finished = False  # True when trade thread finishes processing merchant
        self.stop_threads = False

    def set_location(self, loc):
        with self.lock:
            if self.location != loc:
                print(f"{Fore.CYAN}[State] {self.location} → {loc}{Style.RESET_ALL}")
                self.location = loc

    def get_location(self):
        with self.lock:
            return self.location

    def set_merchant_finished(self, value):
        with self.lock:
            self.merchant_finished = value

    def is_merchant_finished(self):
        with self.lock:
            return self.merchant_finished

bot_state = BotState()

# Load config
with open('config.json', 'r', encoding='utf-8') as f:
    config = json.load(f)

# Load all templates once at startup
print(f"{Fore.CYAN}Loading template images...{Style.RESET_ALL}")
templates = {
    'edit': cv2.imread('edit.png'),
    'loading': cv2.imread('loading.png'),
    'locate_belt': cv2.imread('locate_belt.png'),  # Optimized 80% crop (1.3x faster)
    'leave_hideout': cv2.imread('leave_hideout.png'),
    'mana_deco': cv2.imread('mana_deco.png')
}

# Check which templates loaded successfully
missing_templates = [name for name, img in templates.items() if img is None]
if missing_templates:
    print(f"{Fore.YELLOW}⚠ Missing templates: {', '.join(missing_templates)}.png{Style.RESET_ALL}")
else:
    print(f"{Fore.GREEN}✓ All {len(templates)} templates loaded{Style.RESET_ALL}")

print(f"{Fore.YELLOW}Connecting to existing Chrome browser...{Style.RESET_ALL}")

# Configure Chrome to connect to existing instance
chrome_options = Options()
chrome_options.add_experimental_option("debuggerAddress", "127.0.0.1:9222")

try:
    driver = webdriver.Chrome(options=chrome_options)
    print(f"{Fore.GREEN}✓ Connected to browser!{Style.RESET_ALL}")
except Exception as e:
    print(f"{Fore.RED}✗ Could not connect to browser!{Style.RESET_ALL}")
    print(f"{Fore.RED}Make sure 'python open_browser.py' is running first!{Style.RESET_ALL}")
    print(f"{Fore.RED}Error: {e}{Style.RESET_ALL}")
    exit(1)

print(f"{Fore.YELLOW}Check Interval: {config['check_interval_seconds']}s{Style.RESET_ALL}")
print(f"{Fore.YELLOW}Max Items to Process: {config.get('max_items_to_process', 1)}{Style.RESET_ALL}")

print(f"{Fore.CYAN}Starting trade monitoring...{Style.RESET_ALL}")
print(f"{Fore.YELLOW}Press Ctrl+C to stop (browser will stay open){Style.RESET_ALL}\n")

# Track seen items
seen_items = set()
RUNNING = True

# Merchant pixel coordinates (relative to POE2 window top-left quarter)
MERCHANT_PIXELS = [
    {'x': 490, 'y': 233, 'color': (95, 81, 51)},  # top-left (RGB)
    {'x': 528, 'y': 239, 'color': (254, 236, 163)},  # center (RGB)
    {'x': 565, 'y': 245, 'color': (230, 197, 126)},  # bottom-right (RGB)
]

# Merchant inventory area offset from merchant pixel at (490, 233)
MERCHANT_INVENTORY_OFFSET = {
    'x': -440,
    'y': -31,
    'width': 915,
    'height': 978
}

def check_merchant_open():
    """Check if merchant window is open using pixel matching"""
    try:
        # Try to find POE2 window
        poe_windows = gw.getWindowsWithTitle('Path of Exile 2')

        if not poe_windows:
            print(f"{Fore.YELLOW}⚠ POE2 window not found{Style.RESET_ALL}")
            return False

        # Get the first POE window
        poe_window = poe_windows[0]

        # Get window position and size
        window_x, window_y = poe_window.left, poe_window.top
        width, height = poe_window.width, poe_window.height

        # Screenshot top-left quarter only (where merchant appears)
        search_width = width // 2
        search_height = height // 2
        screenshot = pyautogui.screenshot(region=(window_x, window_y, search_width, search_height))

        # Check if all 3 pixels match (with tolerance for slight variations)
        tolerance = 10
        matches = 0
        for pixel in MERCHANT_PIXELS:
            px_color = screenshot.getpixel((pixel['x'], pixel['y']))
            expected = pixel['color']

            # Check if color matches within tolerance
            if all(abs(px_color[i] - expected[i]) <= tolerance for i in range(3)):
                matches += 1

        # All 3 pixels must match
        if matches == 3:
            timestamp = datetime.now().strftime("%H:%M:%S")
            print(f"{Fore.GREEN}[{timestamp}] ✓ Found merchant (3/3 pixels matched)!{Style.RESET_ALL}")
            return True
        else:
            timestamp = datetime.now().strftime("%H:%M:%S")
            print(f"{Fore.YELLOW}[{timestamp}] ⚠ Merchant not found ({matches}/3 pixels matched){Style.RESET_ALL}")
            return False

    except Exception as e:
        print(f"{Fore.YELLOW}⚠ Error finding merchant: {e}{Style.RESET_ALL}")
        return False

def scan_and_click_belts():
    """Scan for belts and use clipboard to check if they should be bought"""
    try:
        # Get POE2 window
        poe_windows = gw.getWindowsWithTitle('Path of Exile 2')
        if poe_windows:
            poe_window = poe_windows[0]
            window_x, window_y = poe_window.left, poe_window.top

            # Scan ONLY merchant inventory area (1.60x faster than left half)
            # Calculate coordinates relative to merchant pixel
            merchant_x = window_x + MERCHANT_PIXELS[0]['x'] + MERCHANT_INVENTORY_OFFSET['x']
            merchant_y = window_y + MERCHANT_PIXELS[0]['y'] + MERCHANT_INVENTORY_OFFSET['y']
            merchant_w = MERCHANT_INVENTORY_OFFSET['width']
            merchant_h = MERCHANT_INVENTORY_OFFSET['height']

            screenshot = pyautogui.screenshot(region=(merchant_x, merchant_y, merchant_w, merchant_h))
            timestamp = datetime.now().strftime("%H:%M:%S")
            print(f"{Fore.CYAN}[{timestamp}] Scanning merchant inventory ({merchant_w}x{merchant_h}){Style.RESET_ALL}")
        else:
            screenshot = pyautogui.screenshot()
            window_x, window_y = 0, 0
            merchant_x, merchant_y = 0, 0

        screenshot_np = np.array(screenshot)
        screenshot_cv = cv2.cvtColor(screenshot_np, cv2.COLOR_RGB2BGR)

        # Load belt template
        template = templates.get('locate_belt')
        if template is None:
            print(f"{Fore.YELLOW}⚠ locate_belt.png not found{Style.RESET_ALL}")
            return False

        # Find belts using template matching
        result = cv2.matchTemplate(screenshot_cv, template, cv2.TM_CCOEFF_NORMED)
        belt_threshold = 0.80

        locations = np.where(result >= belt_threshold)
        all_matches = list(zip(*locations[::-1]))

        if len(all_matches) == 0:
            print(f"{Fore.YELLOW}⚠ No belts found in merchant inventory{Style.RESET_ALL}")
            return False

        # Filter overlapping matches
        template_h, template_w = template.shape[:2]
        unique_matches = []
        min_distance = 64  # Real item height in POE2

        sorted_matches = sorted(all_matches, key=lambda loc: result[loc[1], loc[0]], reverse=True)

        for loc in sorted_matches:
            is_unique = True
            for existing in unique_matches:
                distance = ((loc[0] - existing[0])**2 + (loc[1] - existing[1])**2)**0.5
                if distance < min_distance:
                    is_unique = False
                    break
            if is_unique:
                unique_matches.append(loc)

            if len(unique_matches) >= 10:
                break

        timestamp = datetime.now().strftime("%H:%M:%S")
        print(f"{Fore.GREEN}[{timestamp}] ✓ Found {len(unique_matches)} belt location(s){Style.RESET_ALL}")

        # Get max price from config
        max_exalted_price = config.get('max_exalted_price', 35)

        # Process each belt
        clicked_count = 0

        for idx, belt_loc in enumerate(unique_matches, 1):
            # Calculate center (add merchant area offset)
            center_x = belt_loc[0] + template_w // 2
            center_y = belt_loc[1] + template_h // 2
            screen_x = merchant_x + center_x
            screen_y = merchant_y + center_y

            # Clear clipboard to detect stale data
            pyperclip.copy('')

            # Move mouse to belt
            pyautogui.moveTo(screen_x, screen_y)

            # Focus POE2 window
            if poe_windows:
                poe_window.activate()
                time.sleep(0.1)

            # Copy item data to clipboard
            pyautogui.hotkey('ctrl', 'c')

            # Read clipboard and verify it changed
            clipboard_text = pyperclip.paste()

            if not clipboard_text:
                timestamp = datetime.now().strftime("%H:%M:%S")
                print(f"{Fore.RED}[{timestamp}] Belt #{idx}: Clipboard EMPTY (Ctrl+C failed or too fast){Style.RESET_ALL}")
                continue

            # Parse clipboard data
            data = parse_item_from_clipboard(clipboard_text)

            if not data or not data.get('rarity'):
                timestamp = datetime.now().strftime("%H:%M:%S")
                print(f"{Fore.RED}[{timestamp}] Belt #{idx}: Failed to parse clipboard{Style.RESET_ALL}")
                continue

            timestamp = datetime.now().strftime("%H:%M:%S")
            rarity = data['rarity']
            price_quantity = data.get('price_quantity', 999)
            price_currency = data.get('price_currency', 'UNKNOWN')

            print(f"{Fore.CYAN}[{timestamp}] Belt #{idx}: {rarity}, {price_quantity}X {price_currency}{Style.RESET_ALL}")

            # Check if should buy: white color AND price <= max AND EXALTED currency
            if (rarity == 'white' and
                price_quantity <= max_exalted_price and
                'EXALTED' in price_currency):

                timestamp = datetime.now().strftime("%H:%M:%S")
                print(f"{Fore.GREEN}[{timestamp}] ✓ BUY - Heavy Belt {price_quantity}X Exalted (white) - Ctrl+Click x2{Style.RESET_ALL}")
                pyautogui.keyDown('ctrl')
                pyautogui.click()
                time.sleep(random.uniform(0.02, 0.10))  # Random delay between clicks
                pyautogui.click()
                pyautogui.keyUp('ctrl')
                clicked_count += 1
                # time.sleep(0.1)
            else:
                skip_reason = []
                if rarity != 'white':
                    skip_reason.append(f"not white ({rarity})")
                if price_quantity > max_exalted_price:
                    skip_reason.append(f"price too high ({price_quantity}X > {max_exalted_price}X)")
                if 'EXALTED' not in price_currency:
                    skip_reason.append(f"wrong currency ({price_currency})")
                print(f"{Fore.YELLOW}[{timestamp}] Skip - {', '.join(skip_reason)}{Style.RESET_ALL}")

        timestamp = datetime.now().strftime("%H:%M:%S")
        print(f"{Fore.CYAN}[{timestamp}] Processed {len(unique_matches)} belts, clicked {clicked_count} heavy belts{Style.RESET_ALL}")
        return len(unique_matches) > 0

    except Exception as e:
        print(f"{Fore.RED}✗ Error scanning belts: {e}{Style.RESET_ALL}")
        return False

def leave_hideout():
    """Find and click leave_hideout.png to return to own hideout"""
    try:
        poe_windows = gw.getWindowsWithTitle('Path of Exile 2')

        if poe_windows:
            poe_window = poe_windows[0]
            window_x, window_y = poe_window.left, poe_window.top
            width, height = poe_window.width, poe_window.height

            # Search in BOTTOM RIGHT QUARTER of window for faster detection
            search_width = width // 2
            search_height = height // 2
            search_x = window_x + search_width  # Right half
            search_y = window_y + search_height  # Bottom half

            screenshot = pyautogui.screenshot(region=(search_x, search_y, search_width, search_height))
            print(f"{Fore.CYAN}Searching for leave hideout in bottom right ({search_width}x{search_height}){Style.RESET_ALL}")
        else:
            screenshot = pyautogui.screenshot()
            search_x, search_y = 0, 0

        screenshot_np = np.array(screenshot)
        screenshot_cv = cv2.cvtColor(screenshot_np, cv2.COLOR_RGB2BGR)

        # Load leave hideout template
        template = templates.get('leave_hideout')
        if template is None:
            print(f"{Fore.YELLOW}⚠ leave_hideout.png not found{Style.RESET_ALL}")
            return False

        # Template matching
        result = cv2.matchTemplate(screenshot_cv, template, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(result)

        threshold = 0.8
        if max_val >= threshold:
            template_height, template_width = template.shape[:2]
            center_x = max_loc[0] + template_width // 2
            center_y = max_loc[1] + template_height // 2
            screen_x = search_x + center_x  # Adjust for right half offset
            screen_y = search_y + center_y  # Adjust for bottom half offset

            # Focus POE2 window before clicking
            if poe_windows:
                poe_window.activate()
                time.sleep(0.1)

            pyautogui.moveTo(screen_x, screen_y)
            pyautogui.click()
            print(f"{Fore.GREEN}✓ Clicked leave hideout{Style.RESET_ALL}")
            time.sleep(2)  # Wait for travel to start

            # Move cursor to center of POE2 window to avoid covering UI elements
            if poe_windows:
                center_x = window_x + (width // 2)
                center_y = window_y + (height // 2)
                pyautogui.moveTo(center_x, center_y)

            return True
        else:
            print(f"{Fore.YELLOW}⚠ Leave hideout button not found{Style.RESET_ALL}")
            return False

    except Exception as e:
        print(f"{Fore.RED}✗ Error leaving hideout: {e}{Style.RESET_ALL}")
        return False

def get_current_listings():
    """Get all current listings on the page"""
    items = {}
    try:
        result_items = driver.find_elements(By.CSS_SELECTOR, ".resultset .row")

        for idx, item_element in enumerate(result_items[:2]):
            try:
                item_id = item_element.get_attribute("data-id")
                if not item_id:
                    item_id = f"item_{idx}"

                item_data = {
                    'id': item_id,
                    'element': item_element,
                    'index': idx
                }

                try:
                    name_elem = item_element.find_element(By.CSS_SELECTOR, ".item-name")
                    item_data['name'] = name_elem.text
                except:
                    item_data['name'] = f"Item {idx + 1}"

                try:
                    price_elem = item_element.find_element(By.CSS_SELECTOR, ".price")
                    item_data['price'] = price_elem.text
                except:
                    item_data['price'] = "Unknown"

                items[item_id] = item_data
            except:
                continue
    except Exception as e:
        print(f"{Fore.RED}Error getting listings: {e}{Style.RESET_ALL}")

    return items

# Location monitoring thread - runs frequently
# Own hideout monitor thread - checks if at own hideout
def own_hideout_monitor_thread():
    """Monitors if at own hideout every 0.1s"""
    print(f"{Fore.CYAN}[Thread] Own hideout monitor started{Style.RESET_ALL}")

    # Get preloaded template
    edit_template = templates.get('edit')
    if edit_template is None:
        print(f"{Fore.YELLOW}⚠ edit.png not found, own hideout detection disabled{Style.RESET_ALL}")
        return

    while not bot_state.stop_threads:
        try:
            # Take screenshot of BOTTOM HALF only (edit.png is in bottom)
            poe_windows = gw.getWindowsWithTitle('Path of Exile 2')
            if poe_windows:
                poe_window = poe_windows[0]
                window_x, window_y = poe_window.left, poe_window.top
                width, height = poe_window.width, poe_window.height

                # Scan bottom half only
                search_height = height // 2
                search_y = window_y + search_height
                screenshot = pyautogui.screenshot(region=(window_x, search_y, width, search_height))
            else:
                screenshot = pyautogui.screenshot()

            screenshot_np = np.array(screenshot)
            screenshot_cv = cv2.cvtColor(screenshot_np, cv2.COLOR_RGB2BGR)

            # Check for edit.png
            result = cv2.matchTemplate(screenshot_cv, edit_template, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, _ = cv2.minMaxLoc(result)

            if max_val >= 0.8:
                if bot_state.get_location() != "own_hideout":
                    bot_state.set_location("own_hideout")
                    # Reset merchant_finished when returning home for next trade
                    bot_state.set_merchant_finished(False)
        except Exception:
            pass  # Ignore errors

        time.sleep(0.1)
    print(f"{Fore.CYAN}[Thread] Own hideout monitor stopped{Style.RESET_ALL}")

# Loading screen detection thread
def loading_screen_thread():
    """Detects loading screen and sets loading status every 0.1s"""
    print(f"{Fore.CYAN}[Thread] Loading screen monitor started{Style.RESET_ALL}")

    # Get preloaded template
    loading_template = templates.get('loading')
    if loading_template is None:
        print(f"{Fore.YELLOW}⚠ loading.png not found, loading detection disabled{Style.RESET_ALL}")
        return

    while not bot_state.stop_threads:
        try:
            location = bot_state.get_location()

            # Check for loading screen when transitioning between locations
            if location in ["own_hideout", "seller_hideout", "loading"]:
                # Take screenshot of TOP HALF only (loading.png is at top)
                poe_windows = gw.getWindowsWithTitle('Path of Exile 2')
                if poe_windows:
                    poe_window = poe_windows[0]
                    window_x, window_y = poe_window.left, poe_window.top
                    width, height = poe_window.width, poe_window.height

                    # Scan top half only
                    search_height = height // 2
                    screenshot = pyautogui.screenshot(region=(window_x, window_y, width, search_height))
                else:
                    screenshot = pyautogui.screenshot()

                screenshot_np = np.array(screenshot)
                screenshot_cv = cv2.cvtColor(screenshot_np, cv2.COLOR_RGB2BGR)

                # Check for loading.png (visible during loading screen)
                result = cv2.matchTemplate(screenshot_cv, loading_template, cv2.TM_CCOEFF_NORMED)
                _, max_val, _, _ = cv2.minMaxLoc(result)

                loading_visible = max_val >= 0.8  # Higher threshold to avoid false positives

                if loading_visible and location in ["own_hideout", "seller_hideout"]:
                    # Loading screen appeared after leaving hideout
                    print(f"{Fore.GREEN}✓ Loading screen detected (confidence: {max_val:.2f}){Style.RESET_ALL}")
                    bot_state.set_location("loading")

                elif not loading_visible and location == "loading":
                    # Loading complete - other threads will determine final location
                    print(f"{Fore.GREEN}✓ Loading complete{Style.RESET_ALL}")

        except Exception:
            pass  # Ignore errors

        time.sleep(0.1)

    print(f"{Fore.CYAN}[Thread] Loading screen monitor stopped{Style.RESET_ALL}")

# Seller hideout monitor thread - handles detection and leaving
def seller_hideout_thread():
    """Monitors seller hideout arrival and handles leaving every 0.1s"""
    print(f"{Fore.CYAN}[Thread] Seller hideout monitor started{Style.RESET_ALL}")

    # Get preloaded templates
    edit_template = templates.get('edit')
    mana_deco_template = templates.get('mana_deco')

    if edit_template is None or mana_deco_template is None:
        print(f"{Fore.YELLOW}⚠ edit.png or mana_deco.png not found, seller detection disabled{Style.RESET_ALL}")
        return

    while not bot_state.stop_threads:
        try:
            location = bot_state.get_location()

            # Detect arrival at seller hideout (after loading completes)
            if location == "loading":
                poe_windows = gw.getWindowsWithTitle('Path of Exile 2')
                if poe_windows:
                    poe_window = poe_windows[0]
                    window_x, window_y = poe_window.left, poe_window.top
                    width, height = poe_window.width, poe_window.height

                    # Take screenshot of BOTTOM HALF for edit.png check (full width)
                    edit_search_height = height // 2
                    edit_search_y = window_y + edit_search_height
                    screenshot_edit = pyautogui.screenshot(region=(window_x, edit_search_y, width, edit_search_height))
                    screenshot_edit_cv = cv2.cvtColor(np.array(screenshot_edit), cv2.COLOR_RGB2BGR)

                    # Take screenshot of BOTTOM RIGHT QUARTER for mana_deco.png check
                    mana_search_width = width // 2
                    mana_search_height = height // 2
                    mana_search_x = window_x + mana_search_width  # Right half
                    mana_search_y = window_y + mana_search_height  # Bottom half
                    screenshot_mana = pyautogui.screenshot(region=(mana_search_x, mana_search_y, mana_search_width, mana_search_height))
                    screenshot_mana_cv = cv2.cvtColor(np.array(screenshot_mana), cv2.COLOR_RGB2BGR)
                else:
                    screenshot = pyautogui.screenshot()
                    screenshot_edit_cv = cv2.cvtColor(np.array(screenshot), cv2.COLOR_RGB2BGR)
                    screenshot_mana_cv = screenshot_edit_cv

                # Check for edit.png in BOTTOM HALF - should NOT be present
                result_edit = cv2.matchTemplate(screenshot_edit_cv, edit_template, cv2.TM_CCOEFF_NORMED)
                _, edit_val, _, _ = cv2.minMaxLoc(result_edit)

                # Check for mana_deco.png in BOTTOM RIGHT QUARTER - should be present
                result_mana_deco = cv2.matchTemplate(screenshot_mana_cv, mana_deco_template, cv2.TM_CCOEFF_NORMED)
                _, mana_deco_val, _, _ = cv2.minMaxLoc(result_mana_deco)

                # Debug: Print current values
                timestamp = datetime.now().strftime("%H:%M:%S")
                print(f"{Fore.CYAN}[{timestamp}] [Debug] Checking arrival: edit={edit_val:.2f}, mana_deco={mana_deco_val:.2f}{Style.RESET_ALL}")

                edit_not_found = edit_val < 0.8
                mana_deco_found = mana_deco_val >= 0.8

                if edit_not_found and mana_deco_found:
                    # Both conditions met = at seller hideout
                    print(f"{Fore.GREEN}✓ Arrived at seller hideout (edit.png: {edit_val:.2f}, mana_deco.png: {mana_deco_val:.2f}){Style.RESET_ALL}")
                    bot_state.set_location("seller_hideout")
                    bot_state.set_merchant_finished(False)

            # Handle leaving ONLY when merchant processing is done
            elif location == "seller_hideout" and bot_state.is_merchant_finished():

                # Try to find and click leave button
                if leave_hideout():
                    print(f"{Fore.GREEN}✓ Clicked leave hideout{Style.RESET_ALL}")
                    time.sleep(2)

                    # Check if we left (location should change)
                    if bot_state.get_location() != "seller_hideout":
                        print(f"{Fore.GREEN}✓ Successfully left seller hideout{Style.RESET_ALL}")
                        print(f"{Fore.GREEN}{'='*50}{Style.RESET_ALL}\n")
                else:
                    # Button not found - press ESC and it will retry next loop
                    print(f"{Fore.YELLOW}⚠ Leave button not found - pressing ESC{Style.RESET_ALL}")
                    pyautogui.press('esc')
                    time.sleep(1)

        except Exception:
            pass  # Ignore errors

        time.sleep(0.1)
    print(f"{Fore.CYAN}[Thread] Seller location monitor stopped{Style.RESET_ALL}")

# Browser monitoring thread - monitors listings and clicks travel
def browser_monitor_thread():
    """Monitors browser for new items and clicks travel when at own hideout"""
    print(f"{Fore.CYAN}[Thread] Browser monitor started{Style.RESET_ALL}")

    # Get initial listings
    initial_items = get_current_listings()
    tracked_item_ids = set(initial_items.keys())
    print(f"{Fore.GREEN}✓ Loaded {len(tracked_item_ids)} initial listings{Style.RESET_ALL}")

    while not bot_state.stop_threads:
        try:
            location = bot_state.get_location()

            # Only check for new items when at own hideout
            if location != "own_hideout":
                time.sleep(0.5)
                continue

            # Check for rate limit popup
            try:
                error_toasts = driver.find_elements(By.CSS_SELECTOR, ".toast.toast-error")
                for toast in error_toasts:
                    toast_text = toast.text.lower()
                    if 'rate limit' in toast_text or 'too many requests' in toast_text:
                        # Extract wait time from message (e.g., "wait 3600 seconds" or "wait 10 seconds")
                        wait_seconds = 10  # Default fallback
                        wait_match = re.search(r'wait (\d+) second', toast.text.lower())
                        if wait_match:
                            wait_seconds = int(wait_match.group(1))

                        timestamp = datetime.now().strftime("%H:%M:%S")
                        print(f"{Fore.RED}[{timestamp}] ⚠ Rate limit detected: {toast.text}{Style.RESET_ALL}")
                        print(f"{Fore.YELLOW}[{timestamp}] Pausing for {wait_seconds} seconds...{Style.RESET_ALL}")

                        # If wait time is short (<=10s), deactivate Live Search to avoid further rate limits
                        if wait_seconds <= 10:
                            try:
                                live_search_button = driver.find_element(By.CSS_SELECTOR, "button.livesearch-btn")
                                live_search_button.click()
                                print(f"{Fore.YELLOW}[{timestamp}] ✓ Deactivated Live Search due to rate limit{Style.RESET_ALL}")
                                time.sleep(10)
                                print(f"{Fore.YELLOW}[{timestamp}] Refreshing page to reset rate limit...{Style.RESET_ALL}")
                                driver.refresh()
                            except:
                                pass
                        else:
                            try:
                                live_search_button = driver.find_element(By.CSS_SELECTOR, "button.livesearch-btn")
                                button_text = live_search_button.text

                                if 'Activate' in button_text or 'ACTIVATE' in button_text:
                                    print(f"{Fore.GREEN}[{timestamp}] ✓ Live Search already deactivated{Style.RESET_ALL}")
                                else:
                                    live_search_button.click()
                                    print(f"{Fore.YELLOW}[{timestamp}] ✓ Deactivated Live Search due to long rate limit{Style.RESET_ALL}")
                            except:
                                pass

                            time.sleep(wait_seconds)
                            print(f"{Fore.GREEN}[{timestamp}] ✓ Resuming after {wait_seconds}s rate limit wait{Style.RESET_ALL}")
                            break
            except Exception:
                pass  # Ignore if toast not found

            # if not actiavte then activate Live Search
            try:
                live_search_button = driver.find_element(By.CSS_SELECTOR, "button.livesearch-btn")
                button_text = live_search_button.text

                if 'Activate' in button_text or 'ACTIVATE' in button_text:
                    live_search_button.click()
                    timestamp = datetime.now().strftime("%H:%M:%S")
                    print(f"{Fore.GREEN}[{timestamp}] ✓ Activated Live Search{Style.RESET_ALL}")
            except Exception:
                pass  # Ignore if button not found

            current_items = get_current_listings()
            new_item_ids = set(current_items.keys()) - tracked_item_ids

            if new_item_ids:
                max_to_process = config.get('max_items_to_process', 1)
                new_items_sorted = sorted(
                    [(item_id, current_items[item_id]) for item_id in new_item_ids],
                    key=lambda x: x[1]['index']
                )
                items_to_process = [item_id for item_id, _ in new_items_sorted[:max_to_process]]

                if len(new_item_ids) > max_to_process:
                    print(f"{Fore.CYAN}Found {len(new_item_ids)} new items, processing first {max_to_process}{Style.RESET_ALL}")

                for item_id in items_to_process:
                    # Double-check still at own hideout
                    if bot_state.get_location() != "own_hideout":
                        print(f"{Fore.YELLOW}⚠ Not at own hideout - stopping{Style.RESET_ALL}")
                        break

                    item_data = current_items[item_id]

                    print(f"\n{Fore.GREEN}{'='*50}{Style.RESET_ALL}")
                    print(f"{Fore.GREEN}🔔 New Item Found!{Style.RESET_ALL}")
                    print(f"{Fore.CYAN}Name: {item_data.get('name', 'Unknown')}{Style.RESET_ALL}")

                    try:
                        # Final check before clicking
                        if bot_state.get_location() != "own_hideout":
                            print(f"{Fore.YELLOW}⚠ Location changed - skipping{Style.RESET_ALL}")
                            continue

                        item_element = item_data['element']
                        travel_button = item_element.find_element(By.CSS_SELECTOR, "button.direct-btn")

                        travel_button.click()
                        print(f"{Fore.GREEN}✓ Clicked 'Travel to Hideout' button!{Style.RESET_ALL}")

                        # Wait for return (max 30s)
                        wait_time = 0
                        while bot_state.get_location() != "own_hideout" and wait_time < 30:
                            time.sleep(0.5)
                            wait_time += 0.5

                        if bot_state.get_location() == "own_hideout":
                            print(f"{Fore.GREEN}✓ Back at own hideout{Style.RESET_ALL}")
                        else:
                            print(f"{Fore.YELLOW}⚠ Timeout waiting for return{Style.RESET_ALL}")

                    except Exception as e:
                        error_msg = str(e)
                        if 'not interactable' in error_msg.lower():
                            print(f"{Fore.YELLOW}⚠ Element not interactable - skipping{Style.RESET_ALL}")
                        elif 'stale element' in error_msg.lower():
                            print(f"{Fore.YELLOW}⚠ Stale element - skipping{Style.RESET_ALL}")
                        else:
                            print(f"{Fore.RED}✗ Error: {e}{Style.RESET_ALL}")

                # Mark all new items as seen
                tracked_item_ids.update(new_item_ids)
            else:
                timestamp = datetime.now().strftime("%H:%M:%S")
                print(f"[{timestamp}] No new items (Tracking: {len(tracked_item_ids)})")

            time.sleep(config['check_interval_seconds'])

        except Exception as e:
            print(f"{Fore.RED}[Error] Browser monitor: {e}{Style.RESET_ALL}")
            time.sleep(1)

    print(f"{Fore.CYAN}[Thread] Browser monitor stopped{Style.RESET_ALL}")

# Trade processing thread - handles merchant scanning at seller hideout
def trade_processor_thread():
    """Processes merchant scanning and buying when at seller hideout"""
    print(f"{Fore.CYAN}[Thread] Trade processor started{Style.RESET_ALL}")

    while not bot_state.stop_threads:
        try:
            location = bot_state.get_location()

            # Skip if not at seller hideout
            if location != "seller_hideout":
                time.sleep(0.1)
                continue

            # Skip if merchant already processed
            if bot_state.is_merchant_finished():
                time.sleep(0.1)
                continue

            # Now we're at seller hideout and merchant not finished - process
            start_time = time.time()
            timestamp = datetime.now().strftime("%H:%M:%S")
            print(f"{Fore.CYAN}[{timestamp}] [Trade] Processing at seller hideout{Style.RESET_ALL}")

            # Check if merchant window is open
            merchant_found = check_merchant_open()

            if merchant_found:
                # No delay needed - merchant window already open
                scan_and_click_belts()
                elapsed = time.time() - start_time
                timestamp = datetime.now().strftime("%H:%M:%S")
                print(f"{Fore.GREEN}[{timestamp}] ✓ Merchant processing complete (took {elapsed:.2f}s){Style.RESET_ALL}")
            else:
                print(f"{Fore.YELLOW}⚠ Merchant not found{Style.RESET_ALL}")

            # Signal that merchant processing is done (whether found or not)
            bot_state.set_merchant_finished(True)
            print(f"{Fore.CYAN}[Trade] Merchant finished - seller thread will handle leaving{Style.RESET_ALL}")

        except Exception as e:
            print(f"{Fore.RED}[Error] Trade processor: {e}{Style.RESET_ALL}")
            bot_state.set_merchant_finished(True)
            time.sleep(0.1)

    print(f"{Fore.CYAN}[Thread] Trade processor stopped{Style.RESET_ALL}")

# Start all threads
print(f"{Fore.CYAN}Starting all threads...{Style.RESET_ALL}")
own_hideout_thread = threading.Thread(target=own_hideout_monitor_thread, daemon=True)
loading_detection_thread = threading.Thread(target=loading_screen_thread, daemon=True)
seller_location_thread = threading.Thread(target=seller_hideout_thread, daemon=True)
browser_thread = threading.Thread(target=browser_monitor_thread, daemon=True)
trade_thread = threading.Thread(target=trade_processor_thread, daemon=True)

own_hideout_thread.start()
loading_detection_thread.start()
seller_location_thread.start()
browser_thread.start()
trade_thread.start()
print(f"{Fore.GREEN}✓ All 5 threads started{Style.RESET_ALL}\n")

# Main thread just waits for keyboard interrupt
try:
    while RUNNING:
        time.sleep(1)

except KeyboardInterrupt:
    print(f"\n{Fore.YELLOW}Stopping all threads...{Style.RESET_ALL}")
    bot_state.stop_threads = True
    time.sleep(2)  # Let threads finish
    print(f"{Fore.GREEN}✓ All threads stopped (browser left open){Style.RESET_ALL}")
