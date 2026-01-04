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
from concurrent.futures import ThreadPoolExecutor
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

# Constants - Pixel coordinates for UI detection
MERCHANT_PIXELS = [
    {'x': 490, 'y': 233, 'color': (95, 81, 51)},  # top-left (RGB)
    {'x': 528, 'y': 239, 'color': (254, 236, 163)},  # center (RGB)
    {'x': 565, 'y': 245, 'color': (230, 197, 126)},  # bottom-right (RGB)
]

EDIT_PIXELS = [
    {'x': 687, 'y': 1349, 'color': (141, 139, 119)},  # top-left (RGB)
    {'x': 695, 'y': 1357, 'color': (178, 174, 145)},  # center (RGB)
    {'x': 704, 'y': 1366, 'color': (35, 32, 22)},  # bottom-right (RGB)
]

LEAVE_HIDEOUT_PIXELS = [
    {'x': 1440, 'y': 1219, 'color': (232, 226, 160)},  # top-left (RGB)
    {'x': 1516, 'y': 1224, 'color': (25, 23, 16)},  # center (RGB)
    {'x': 1592, 'y': 1229, 'color': (27, 23, 13)},  # bottom-right (RGB)
]

LOADING_PIXELS = [
    {'x': 1274, 'y': 281, 'color': (238, 174, 59)},  # top-left (RGB)
    {'x': 1304, 'y': 311, 'color': (155, 69, 32)},  # center (RGB)
    {'x': 1334, 'y': 341, 'color': (190, 102, 49)},  # bottom-right (RGB)
]

MERCHANT_INVENTORY_OFFSET = {
    'x': -440,
    'y': -31,
    'width': 915,
    'height': 978
}

BELT_SLOT_CONFIG = {
    'slot_size': 70,
    'grid_origin': (52, 124),  # Origin relative to merchant inventory area
}

# Main Bot class - manages state, config, and all monitoring threads
class Bot:
    def __init__(self, config, driver, templates):
        self.lock = threading.Lock()
        self.location = "unknown"  # unknown, own_hideout, loading, seller_hideout
        self.merchant_finished = False  # True when trade thread finishes processing merchant
        self.stop_threads = False

        # Resources
        self.config = config
        self.driver = driver
        self.templates = templates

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

    def start(self):
        """Start all monitoring threads and run until interrupted"""
        print(f"{Fore.CYAN}Starting all threads...{Style.RESET_ALL}")

        own_hideout_thread = threading.Thread(target=self.own_hideout_monitor_thread, daemon=True)
        own_hideout_thread.start()

        loading_detection = threading.Thread(target=self.loading_screen_thread, daemon=True)
        loading_detection.start()

        seller_location_thread = threading.Thread(target=self.seller_hideout_thread, daemon=True)
        seller_location_thread.start()

        browser_thread = threading.Thread(target=self.browser_monitor_thread, daemon=True)
        browser_thread.start()

        trade_thread = threading.Thread(target=self.trade_processor_thread, daemon=True)
        trade_thread.start()

        print(f"{Fore.GREEN}✓ All 5 threads started{Style.RESET_ALL}\n")

        try:
            # Main loop - keep program running
            while True:
                time.sleep(1)

        except KeyboardInterrupt:
            self.stop()

    def stop(self):
        """Stop all monitoring threads"""
        print(f"\n{Fore.YELLOW}Stopping all threads...{Style.RESET_ALL}")
        self.stop_threads = True
        time.sleep(2)  # Let threads finish
        print(f"{Fore.GREEN}✓ All threads stopped (browser left open){Style.RESET_ALL}")

    # Thread methods
    def own_hideout_monitor_thread(self):
        """Monitors if at own hideout every 0.1s"""
        print(f"{Fore.CYAN}[Thread] Own hideout monitor started{Style.RESET_ALL}")

        while not self.stop_threads:
            try:
                # Check edit button pixels
                poe_windows = gw.getWindowsWithTitle('Path of Exile 2')
                if poe_windows:
                    poe_window = poe_windows[0]
                    window_x, window_y = poe_window.left, poe_window.top

                    screenshot = pyautogui.screenshot()
                    tolerance = 10
                    matches = 0

                    for pixel in EDIT_PIXELS:
                        abs_x = window_x + pixel['x']
                        abs_y = window_y + pixel['y']
                        px_color = screenshot.getpixel((abs_x, abs_y))
                        expected = pixel['color']

                        if all(abs(px_color[i] - expected[i]) <= tolerance for i in range(3)):
                            matches += 1

                    # All 3 pixels must match
                    if matches == 3:
                        if self.get_location() != "own_hideout":
                            self.set_location("own_hideout")
                            # Reset merchant_finished when returning home for next trade
                            self.set_merchant_finished(False)
            except Exception:
                pass  # Ignore errors

            time.sleep(0.1)

    def loading_screen_thread(self):
        """Detects loading screen and sets loading status every 0.1s"""
        print(f"{Fore.CYAN}[Thread] Loading screen monitor started{Style.RESET_ALL}")

        while not self.stop_threads:
            try:
                location = self.get_location()

                # Check for loading screen when transitioning between locations
                if location in ["own_hideout", "seller_hideout", "loading"]:
                    poe_windows = gw.getWindowsWithTitle('Path of Exile 2')
                    if poe_windows:
                        poe_window = poe_windows[0]
                        window_x, window_y = poe_window.left, poe_window.top

                        screenshot = pyautogui.screenshot()
                        tolerance = 5  # Stricter tolerance for loading screen
                        loading_matches = 0

                        # Check loading screen pixels
                        for pixel in LOADING_PIXELS:
                            abs_x = window_x + pixel['x']
                            abs_y = window_y + pixel['y']
                            px_color = screenshot.getpixel((abs_x, abs_y))
                            expected = pixel['color']

                            if all(abs(px_color[i] - expected[i]) <= tolerance for i in range(3)):
                                loading_matches += 1

                        loading_visible = loading_matches == 3

                        if loading_visible and location in ["own_hideout", "seller_hideout"]:
                            # Loading screen appeared after leaving hideout
                            print(f"{Fore.GREEN}✓ Loading screen detected (pixels: {loading_matches}/3){Style.RESET_ALL}")
                            self.set_location("loading")

                        elif not loading_visible and location == "loading":
                            # Loading complete - other threads will determine final location
                            print(f"{Fore.GREEN}✓ Loading complete{Style.RESET_ALL}")

            except Exception:
                pass  # Ignore errors

            time.sleep(0.1)

        print(f"{Fore.CYAN}[Thread] Loading screen monitor stopped{Style.RESET_ALL}")

    def seller_hideout_thread(self):
        """Monitors seller hideout arrival and handles leaving every 0.1s"""
        print(f"{Fore.CYAN}[Thread] Seller hideout monitor started{Style.RESET_ALL}")

        while not self.stop_threads:
            try:
                location = self.get_location()

                # Detect arrival at seller hideout (after loading completes)
                if location == "loading":
                    poe_windows = gw.getWindowsWithTitle('Path of Exile 2')
                    if poe_windows:
                        poe_window = poe_windows[0]
                        window_x, window_y = poe_window.left, poe_window.top

                        screenshot = pyautogui.screenshot()
                        tolerance = 10
                        edit_matches = 0
                        loading_matches = 0

                        # Check edit button pixels
                        for pixel in EDIT_PIXELS:
                            abs_x = window_x + pixel['x']
                            abs_y = window_y + pixel['y']
                            px_color = screenshot.getpixel((abs_x, abs_y))
                            expected = pixel['color']

                            if all(abs(px_color[i] - expected[i]) <= tolerance for i in range(3)):
                                edit_matches += 1

                        # Check loading screen pixels (to ensure we're not still loading)
                        for pixel in LOADING_PIXELS:
                            abs_x = window_x + pixel['x']
                            abs_y = window_y + pixel['y']
                            px_color = screenshot.getpixel((abs_x, abs_y))
                            expected = pixel['color']

                            if all(abs(px_color[i] - expected[i]) <= 5 for i in range(3)):  # Stricter tolerance
                                loading_matches += 1

                        # Debug: Print current values
                        timestamp = datetime.now().strftime("%H:%M:%S")
                        print(f"{Fore.CYAN}[{timestamp}] [Debug] Checking arrival: edit_pixels={edit_matches}/3, loading_pixels={loading_matches}/3{Style.RESET_ALL}")

                        # If loading is done (loading pixels gone) AND edit button NOT found, we're at seller hideout
                        if loading_matches < 3 and edit_matches < 3:
                            print(f"{Fore.GREEN}✓ Arrived at seller hideout (edit pixels: {edit_matches}/3, loading done){Style.RESET_ALL}")
                            self.set_location("seller_hideout")
                            self.set_merchant_finished(False)

                # Handle leaving ONLY when merchant processing is done
                elif location == "seller_hideout" and self.is_merchant_finished():

                    # Try to find and click leave button
                    if leave_hideout():
                        print(f"{Fore.GREEN}✓ Clicked leave hideout{Style.RESET_ALL}")
                        time.sleep(2)

                        # Check if we left (location should change)
                        if self.get_location() != "seller_hideout":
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

    def browser_monitor_thread(self):
        """Monitors browser for new items and clicks travel when at own hideout"""
        print(f"{Fore.CYAN}[Thread] Browser monitor started{Style.RESET_ALL}")

        # Get initial listings
        initial_items = get_current_listings(self.driver)
        tracked_item_ids = set(initial_items.keys())
        print(f"{Fore.GREEN}✓ Loaded {len(tracked_item_ids)} initial listings{Style.RESET_ALL}")

        while not self.stop_threads:
            try:
                location = self.get_location()

                # Only check for new items when at own hideout
                if location != "own_hideout":
                    time.sleep(0.5)
                    continue

                # Check for rate limit popup
                try:
                    error_toasts = self.driver.find_elements(By.CSS_SELECTOR, ".toast.toast-error")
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
                                    live_search_button = self.driver.find_element(By.CSS_SELECTOR, "button.livesearch-btn")
                                    live_search_button.click()
                                    print(f"{Fore.YELLOW}[{timestamp}] ✓ Deactivated Live Search due to rate limit{Style.RESET_ALL}")
                                    time.sleep(10)
                                    print(f"{Fore.YELLOW}[{timestamp}] Refreshing page to reset rate limit...{Style.RESET_ALL}")
                                    self.driver.refresh()
                                except:
                                    pass
                            else:
                                try:
                                    live_search_button = self.driver.find_element(By.CSS_SELECTOR, "button.livesearch-btn")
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
                    live_search_button = self.driver.find_element(By.CSS_SELECTOR, "button.livesearch-btn")
                    button_text = live_search_button.text

                    if 'Activate' in button_text or 'ACTIVATE' in button_text:
                        live_search_button.click()
                        timestamp = datetime.now().strftime("%H:%M:%S")
                        print(f"{Fore.GREEN}[{timestamp}] ✓ Activated Live Search{Style.RESET_ALL}")
                except Exception:
                    pass  # Ignore if button not found

                current_items = get_current_listings(self.driver)
                new_item_ids = set(current_items.keys()) - tracked_item_ids

                if new_item_ids:
                    max_to_process = self.config.get('max_items_to_process', 1)
                    new_items_sorted = sorted(
                        [(item_id, current_items[item_id]) for item_id in new_item_ids],
                        key=lambda x: x[1]['index']
                    )
                    items_to_process = [item_id for item_id, _ in new_items_sorted[:max_to_process]]

                    if len(new_item_ids) > max_to_process:
                        print(f"{Fore.CYAN}Found {len(new_item_ids)} new items, processing first {max_to_process}{Style.RESET_ALL}")

                    for item_id in items_to_process:
                        # Double-check still at own hideout
                        if self.get_location() != "own_hideout":
                            print(f"{Fore.YELLOW}⚠ Not at own hideout - stopping{Style.RESET_ALL}")
                            break

                        item_data = current_items[item_id]

                        print(f"\n{Fore.GREEN}{'='*50}{Style.RESET_ALL}")
                        print(f"{Fore.GREEN}🔔 New Item Found!{Style.RESET_ALL}")
                        print(f"{Fore.CYAN}Name: {item_data.get('name', 'Unknown')}{Style.RESET_ALL}")

                        try:
                            # Final check before clicking
                            if self.get_location() != "own_hideout":
                                print(f"{Fore.YELLOW}⚠ Location changed - skipping{Style.RESET_ALL}")
                                continue

                            item_element = item_data['element']
                            travel_button = item_element.find_element(By.CSS_SELECTOR, "button.direct-btn")

                            travel_button.click()
                            print(f"{Fore.GREEN}✓ Clicked 'Travel to Hideout' button!{Style.RESET_ALL}")

                            # Wait for return (max 30s)
                            wait_time = 0
                            while self.get_location() != "own_hideout" and wait_time < 30:
                                time.sleep(0.5)
                                wait_time += 0.5

                            if self.get_location() == "own_hideout":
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

                time.sleep(self.config['check_interval_seconds'])

            except Exception as e:
                print(f"{Fore.RED}[Error] Browser monitor: {e}{Style.RESET_ALL}")
                time.sleep(1)

        print(f"{Fore.CYAN}[Thread] Browser monitor stopped{Style.RESET_ALL}")

    def trade_processor_thread(self):
        """Processes merchant scanning and buying when at seller hideout"""
        print(f"{Fore.CYAN}[Thread] Trade processor started{Style.RESET_ALL}")

        while not self.stop_threads:
            try:
                location = self.get_location()

                # Skip if not at seller hideout
                if location != "seller_hideout":
                    time.sleep(0.1)
                    continue

                # Skip if merchant already processed
                if self.is_merchant_finished():
                    time.sleep(0.1)
                    continue

                # Now we're at seller hideout and merchant not finished - process
                start_time = time.time()
                timestamp = datetime.now().strftime("%H:%M:%S")
                print(f"{Fore.CYAN}[{timestamp}] [Trade] Processing at seller hideout{Style.RESET_ALL}")

                # Wait for UI to load before checking merchant
                time.sleep(0.3)

                # Check if merchant window is open
                merchant_found = check_merchant_open()

                if merchant_found:
                    # No delay needed - merchant window already open
                    scan_and_click_belts(self.templates, self.config)
                    elapsed = time.time() - start_time
                    timestamp = datetime.now().strftime("%H:%M:%S")
                    print(f"{Fore.GREEN}[{timestamp}] ✓ Merchant processing complete (took {elapsed:.2f}s){Style.RESET_ALL}")
                else:
                    print(f"{Fore.YELLOW}⚠ Merchant not found{Style.RESET_ALL}")

                # Signal that merchant processing is done (whether found or not)
                self.set_merchant_finished(True)
                print(f"{Fore.CYAN}[Trade] Merchant finished - seller thread will handle leaving{Style.RESET_ALL}")

            except Exception as e:
                print(f"{Fore.RED}[Error] Trade processor: {e}{Style.RESET_ALL}")
                self.set_merchant_finished(True)
                time.sleep(0.1)

        print(f"{Fore.CYAN}[Thread] Trade processor stopped{Style.RESET_ALL}")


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
        'price_currency': None,
        'corrupted': False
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

    # Check if corrupted
    if re.search(r'\bCorrupted\b', clipboard_text, re.IGNORECASE):
        result['corrupted'] = True

    return result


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

def scan_and_click_belts(templates, config):
    """Scan for belts and use clipboard to check if they should be bought"""
    try:
        # Get POE2 window
        poe_windows = gw.getWindowsWithTitle('Path of Exile 2')
        if poe_windows:
            poe_window = poe_windows[0]
            window_x, window_y = poe_window.left, poe_window.top

            # Scan ONLY the 12×12 slot grid area (840×840 pixels)
            # Calculate merchant inventory base coordinates
            merchant_inv_x = window_x + MERCHANT_PIXELS[0]['x'] + MERCHANT_INVENTORY_OFFSET['x']
            merchant_inv_y = window_y + MERCHANT_PIXELS[0]['y'] + MERCHANT_INVENTORY_OFFSET['y']

            # Grid configuration
            grid_origin_x = BELT_SLOT_CONFIG['grid_origin'][0]
            grid_origin_y = BELT_SLOT_CONFIG['grid_origin'][1]
            slot_size = BELT_SLOT_CONFIG['slot_size']
            grid_size = 12 * slot_size  # 840 pixels (12 slots)

            # Calculate grid area coordinates (relative to screen)
            grid_x = merchant_inv_x + grid_origin_x
            grid_y = merchant_inv_y + grid_origin_y

            screenshot = pyautogui.screenshot(region=(grid_x, grid_y, grid_size, grid_size))
            timestamp = datetime.now().strftime("%H:%M:%S")
            print(f"{Fore.CYAN}[{timestamp}] Scanning 12×12 slot grid ({grid_size}×{grid_size}){Style.RESET_ALL}")
        else:
            screenshot = pyautogui.screenshot()
            window_x, window_y = 0, 0
            merchant_inv_x, merchant_inv_y = 0, 0
            grid_x, grid_y = 0, 0

        screenshot_np = np.array(screenshot)
        screenshot_cv = cv2.cvtColor(screenshot_np, cv2.COLOR_RGB2BGR)

        # Load belt template
        template = templates.get('locate_belt')
        if template is None:
            print(f"{Fore.YELLOW}⚠ locate_belt.png not found{Style.RESET_ALL}")
            return False

        # Grid slicing: check each possible belt position (2 slots wide × 1 slot tall)
        belt_width = 2 * slot_size  # 140 pixels
        belt_height = slot_size     # 70 pixels
        positions_per_row = 12 - 1  # 11 possible starting positions (0-10)
        belt_threshold = 0.95  # High threshold for locate_belt.png (small partial template)

        detected_belts = []

        # Helper function for concurrent template matching
        def check_position(row, col):
            belt_x = col * slot_size
            belt_y = row * slot_size

            # Extract region for this position
            region = screenshot_cv[belt_y:belt_y + belt_height, belt_x:belt_x + belt_width]

            # Skip if region is too small (edge case)
            if region.shape[0] < 65 or region.shape[1] < 135:
                return None

            # Pad region if needed (for boundary cases)
            if region.shape[0] < belt_height or region.shape[1] < belt_width:
                padded = cv2.copyMakeBorder(region,
                                            0, belt_height - region.shape[0],
                                            0, belt_width - region.shape[1],
                                            cv2.BORDER_CONSTANT, value=[0, 0, 0])
                region = padded

            # Template match this specific region
            result = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, _ = cv2.minMaxLoc(result)

            if max_val >= belt_threshold:
                return {
                    'x': belt_x,
                    'y': belt_y,
                    'row': row,
                    'col': col,
                    'score': max_val
                }
            return None

        # Generate all positions to check
        positions = [(row, col) for row in range(12) for col in range(positions_per_row)]

        # Process positions concurrently (ThreadPoolExecutor for I/O-bound cv2 operations)
        with ThreadPoolExecutor(max_workers=12) as executor:
            results = executor.map(lambda pos: check_position(pos[0], pos[1]), positions)

        # Collect non-None results
        detected_belts = [belt for belt in results if belt is not None]

        if len(detected_belts) == 0:
            print(f"{Fore.YELLOW}⚠ No belts found in merchant inventory{Style.RESET_ALL}")
            return False

        timestamp = datetime.now().strftime("%H:%M:%S")
        print(f"{Fore.GREEN}[{timestamp}] ✓ Found {len(detected_belts)} belt location(s){Style.RESET_ALL}")

        # Convert to format compatible with existing code
        unique_matches = [(belt['x'], belt['y']) for belt in detected_belts]

        # Get max price from config
        max_exalted_price = config.get('max_exalted_price', 35)

        # Process each belt
        clicked_count = 0

        for idx, belt_loc in enumerate(unique_matches, 1):
            # Calculate center (belt_loc is relative to grid area, convert to screen coordinates)
            center_x = belt_loc[0] + belt_width // 2
            center_y = belt_loc[1] + belt_height // 2
            screen_x = grid_x + center_x
            screen_y = grid_y + center_y

            # Clear clipboard to detect stale data
            pyperclip.copy('')

            # Move mouse to belt (instant movement)
            pyautogui.moveTo(screen_x, screen_y, duration=0)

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
            corrupted = data.get('corrupted', False)

            print(f"{Fore.CYAN}[{timestamp}] Belt #{idx}: {rarity}, {price_quantity}X {price_currency}{', CORRUPTED' if corrupted else ''}{Style.RESET_ALL}")

            # Check if should buy: white color AND price <= max AND EXALTED currency AND not corrupted
            if (rarity == 'white' and
                price_quantity <= max_exalted_price and
                'EXALTED' in price_currency and
                not corrupted):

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
                if corrupted:
                    skip_reason.append("corrupted")
                print(f"{Fore.YELLOW}[{timestamp}] Skip - {', '.join(skip_reason)}{Style.RESET_ALL}")

        timestamp = datetime.now().strftime("%H:%M:%S")
        print(f"{Fore.CYAN}[{timestamp}] Processed {len(unique_matches)} belts, clicked {clicked_count} heavy belts{Style.RESET_ALL}")
        return len(unique_matches) > 0

    except Exception as e:
        print(f"{Fore.RED}✗ Error scanning belts: {e}{Style.RESET_ALL}")
        return False

def leave_hideout():
    """Find and click leave hideout button using pixel detection"""
    try:
        poe_windows = gw.getWindowsWithTitle('Path of Exile 2')

        if poe_windows:
            poe_window = poe_windows[0]
            window_x, window_y = poe_window.left, poe_window.top
            width, height = poe_window.width, poe_window.height

            screenshot = pyautogui.screenshot()
            tolerance = 10
            matches = 0

            # Check leave hideout button pixels
            for pixel in LEAVE_HIDEOUT_PIXELS:
                abs_x = window_x + pixel['x']
                abs_y = window_y + pixel['y']
                px_color = screenshot.getpixel((abs_x, abs_y))
                expected = pixel['color']

                if all(abs(px_color[i] - expected[i]) <= tolerance for i in range(3)):
                    matches += 1

            # All 3 pixels must match
            if matches == 3:
                # Calculate click position (center of leave hideout button)
                # Button is 162×20, center pixel is at x=1516, y=1224
                screen_x = window_x + LEAVE_HIDEOUT_PIXELS[1]['x']
                screen_y = window_y + LEAVE_HIDEOUT_PIXELS[1]['y']

                # Focus POE2 window before clicking
                poe_window.activate()
                time.sleep(0.1)

                pyautogui.moveTo(screen_x, screen_y, duration=0)
                pyautogui.click()
                print(f"{Fore.GREEN}✓ Clicked leave hideout{Style.RESET_ALL}")
                time.sleep(2)  # Wait for travel to start

                # Move cursor to center of POE2 window to avoid covering UI elements
                center_x = window_x + (width // 2)
                center_y = window_y + (height // 2)
                pyautogui.moveTo(center_x, center_y, duration=0)

                return True
            else:
                print(f"{Fore.YELLOW}⚠ Leave hideout button not found ({matches}/3 pixels matched){Style.RESET_ALL}")
                return False
        else:
            print(f"{Fore.YELLOW}⚠ POE2 window not found{Style.RESET_ALL}")
            return False

    except Exception as e:
        print(f"{Fore.RED}✗ Error leaving hideout: {e}{Style.RESET_ALL}")
        return False

def get_current_listings(driver):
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


def main():
    print(f"""
{Fore.CYAN}╔═══════════════════════════════════════╗
║     POE2 Trade Monitor (MT)           ║
╚═══════════════════════════════════════╝{Style.RESET_ALL}
""")

    # Load config
    with open('config.json', 'r', encoding='utf-8') as f:
        config = json.load(f)

    # Load all templates once at startup
    print(f"{Fore.CYAN}Loading template images...{Style.RESET_ALL}")
    templates = {
        'locate_belt': cv2.imread('locate_belt.png'),  # Partial belt template for grid slicing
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

    # Initialize and start bot (blocks until interrupted)
    bot = Bot(config, driver, templates)
    bot.start()


if __name__ == "__main__":
    main()
