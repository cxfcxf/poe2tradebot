"""
POE2 Trade Bot - Browser Opener
Opens and navigates to the trade page, leaves browser running
"""

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
import json
import time
from colorama import init, Fore, Style

# Initialize colorama for Windows
init()

print(f"""
{Fore.CYAN}╔═══════════════════════════════════════╗
║     POE2 Browser Opener               ║
╚═══════════════════════════════════════╝{Style.RESET_ALL}
""")

# Load config
with open('config.json', 'r', encoding='utf-8') as f:
    config = json.load(f)

print(f"{Fore.YELLOW}Setting up Chrome browser...{Style.RESET_ALL}")

# Configure Chrome options
chrome_options = Options()
chrome_options.add_argument('--window-size=1024,768')
chrome_options.add_argument('--disable-blink-features=AutomationControlled')
chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
chrome_options.add_experimental_option('useAutomationExtension', False)
chrome_options.add_argument(r'--user-data-dir=d:\poe2tradebot\chrome_profile')

# Enable remote debugging so trade.py can connect
chrome_options.add_argument('--remote-debugging-port=9222')

print(f"{Fore.YELLOW}Launching Chrome...{Style.RESET_ALL}")

# Create the browser
driver = webdriver.Chrome(options=chrome_options)
driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

# Get and display window size
size = driver.get_window_size()
print(f"{Fore.YELLOW}Browser window size: {size['width']}x{size['height']}{Style.RESET_ALL}")

# Go to POE trade
print(f"{Fore.CYAN}Opening POE2 Trade website...{Style.RESET_ALL}")
driver.get("https://www.pathofexile.com/trade2")

# Wait for user to login if needed
print(f"{Fore.YELLOW}If you're not logged in, please login now.{Style.RESET_ALL}")
input(f"{Fore.YELLOW}Press Enter after logging in...{Style.RESET_ALL}")

# Navigate to specific search
print(f"{Fore.CYAN}Loading your trade search...{Style.RESET_ALL}")
trade_url = f"{config['trade_base_url']}/{config['search_id']}"
print(f"{Fore.YELLOW}Target URL: {trade_url}{Style.RESET_ALL}")
driver.get(trade_url)
time.sleep(5)

print(f"{Fore.GREEN}✓ Browser is ready!{Style.RESET_ALL}")
print(f"{Fore.CYAN}Browser is running on debug port 9222{Style.RESET_ALL}")
print(f"{Fore.YELLOW}Now run 'python trade.py' in another terminal to start monitoring{Style.RESET_ALL}")
print(f"{Fore.YELLOW}Press Ctrl+C to close the browser{Style.RESET_ALL}\n")

# Keep browser open
try:
    while True:
        time.sleep(1)
except KeyboardInterrupt:
    print(f"\n{Fore.YELLOW}Closing browser...{Style.RESET_ALL}")
    driver.quit()
    print(f"{Fore.GREEN}✓ Browser closed{Style.RESET_ALL}")
