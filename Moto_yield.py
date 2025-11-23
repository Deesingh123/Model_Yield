import time
import datetime
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import UnexpectedAlertPresentException, TimeoutException, NoSuchElementException
from webdriver_manager.chrome import ChromeDriverManager
import pyodbc

# Configuration Constants
MAIN_PAGE_URL = "https://mqs.motorola.com/Collab_GridCpt/default.aspx?enc=DyJ232ifxtkKHA9i91yj9sqQMSLZOSLQurMRneg7xoGrf0gH/lvmjUBPRSLFgEDoimg2ixNrQoaOpqs8QO+/9Um5HOmxTwsJhGgxOQHfjBeBwCLrEJICAES7OPJ1rD2V"

# Database Configuration
DB_SERVER = ' 172.21.4.208,14700'
DB_NAME = 'realtime'
DB_TABLE = 'rld1'

# Global state variables
driver = None
initial_setup_complete = False

def log(message):
    """Log messages with timestamp."""
    print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {message}")

def initialize_driver():
    """Initialize Chrome WebDriver with specified options."""
    global driver
    try:
        options = webdriver.ChromeOptions()
        options.add_argument("--headless=new")  # Enable headless mode
        options.add_argument("--disable-gpu")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--log-level=3")
        # Add user-agent to mimic real browser
        options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
        # Disable automation detection
        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        options.add_experimental_option('useAutomationExtension', False)
        service = Service(ChromeDriverManager().install())
        driver = webdriver.Chrome(service=service, options=options)
        driver.set_page_load_timeout(600)  # Increased timeout
        driver.implicitly_wait(100)  # Reduced implicit wait
        driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
            "source": """
                Object.defineProperty(navigator, 'webdriver', {
                    get: () => undefined
                })
            """
        })  # Bypass webdriver detection
        log("Chrome WebDriver initialized successfully")
        return driver
    except Exception as e:
        log(f"Driver initialization failed: {str(e)}")
        raise

def connect_to_db():
    """Connect to the SQL Server database."""
    try:
        conn = pyodbc.connect(
            Driver='{ODBC Driver 17 for SQL Server}',
            Server=DB_SERVER,
            Database=DB_NAME,
            Trusted_Connection='yes',
            timeout=5
        )
        log("Database connection established")
        return conn
    except pyodbc.Error as ex:
        log(f"Database connection error: {ex}")
        return None

def clear_previous_data():
    """Clear previous data from the database table."""
    conn = connect_to_db()
    if conn:
        try:
            with conn.cursor() as cursor:
                cursor.execute(f"TRUNCATE TABLE {DB_TABLE}")
                conn.commit()
                log("Previous data cleared successfully")
        except Exception as ex:
            log(f"Error clearing data: {ex}")
        finally:
            conn.close()

def extract_model(family):
    """Extract model from family string."""
    if not family or not isinstance(family, str):
        return 'N/A'
    return family.split('_')[0] if '_' in family else family

def calculate_time_period(time_str):
    """Calculate minutes since 8:30 AM based on time string."""
    try:
        # Handle cases where time_str might be a datetime.time object
        if isinstance(time_str, datetime.time):
            time_obj = time_str
        else:
            # Parse the time string, handling microseconds if present
            try:
                time_obj = datetime.datetime.strptime(time_str.split('.')[0], "%H:%M:%S").time()
            except ValueError:
                # Try alternative format if the first one fails
                time_obj = datetime.datetime.strptime(time_str, "%H:%M:%S").time()
        
        # Create datetime objects for comparison
        now = datetime.datetime.now()
        today_830 = now.replace(hour=8, minute=30, second=0, microsecond=0)
        input_time = now.replace(hour=time_obj.hour, minute=time_obj.minute, 
                               second=time_obj.second, microsecond=0)
        
        # Calculate time difference
        if input_time >= today_830:
            time_diff = input_time - today_830
        else:
            # If before 8:30 AM, calculate from previous day's 8:30 AM
            time_diff = input_time - (today_830 - datetime.timedelta(days=1))
        
        return int(time_diff.total_seconds() // 60)
    except Exception as e:
        log(f"Error calculating time period for value '{time_str}': {str(e)}")
        return 0

def update_time_periods():
    """Update Timeperiod field in database based on Time values."""
    conn = connect_to_db()
    if not conn:
        return False
    
    try:
        with conn.cursor() as cursor:
            # First get all time values that need updating
            cursor.execute(f"SELECT Time FROM {DB_TABLE}")
            time_values = cursor.fetchall()
            
            if not time_values:
                log("No time values found to update")
                return True
                
            # Update each record with calculated time period
            updated_count = 0
            for time_val in time_values:
                # Handle both string and time objects
                if isinstance(time_val[0], str):
                    time_str = time_val[0].split('.')[0]  # Remove microseconds if present
                elif isinstance(time_val[0], datetime.time):
                    time_str = time_val[0].strftime("%H:%M:%S")
                else:
                    log(f"Skipping invalid time value: {time_val[0]}")
                    continue
                
                minutes = calculate_time_period(time_str)
                
                update_sql = f"""
                UPDATE {DB_TABLE}
                SET Timeperiod = {minutes}
                WHERE Time = ?
                """
                cursor.execute(update_sql, time_val[0])
                updated_count += 1
            
            conn.commit()
            log(f"Updated Timeperiod for {updated_count} records")
            return True
            
    except Exception as ex:
        log(f"Error updating time periods: {ex}")
        if conn:
            conn.rollback()
        return False
    finally:
        if conn:
            conn.close()

def save_to_database(data):
    """Save scraped data to the database."""
    if not data:
        log("No data to save")
        return False

    clear_previous_data()
    conn = connect_to_db()
    if not conn:
        return False

    try:
        with conn.cursor() as cursor:
            cursor.fast_executemany = True
            params = []
            current_time = datetime.datetime.now().time()
            time_period = calculate_time_period(str(current_time))

            for row in data:
                try:
                    process = str(row[0])[:50] if row[0] else 'N/A'
                    line = str(row[1])[:50] if row[1] else 'N/A'
                    family = str(row[2])[:50] if row[2] else 'N/A'
                    model = extract_model(family)

                    prime_pass = int(str(row[3]).replace(',', '')) if row[3] and str(row[3]).replace(',', '').isdigit() else 0
                    prime_fail = int(str(row[4]).replace(',', '')) if row[4] and str(row[4]).replace(',', '').isdigit() else 0
                    prime_handle = int(str(row[5]).replace(',', '')) if row[5] and str(row[5]).replace(',', '').isdigit() else 0

                    params.append((
                        process, line, family, model,
                        prime_pass, prime_fail, prime_handle,
                        datetime.datetime.now().date(),
                        current_time,
                        time_period
                    ))
                except Exception as e:
                    log(f"Skipping invalid row: {e}")
                    continue

            if not params:
                log("No valid data to insert")
                return False

            # Verify table structure
            cursor.execute(f"""
                SELECT COUNT(*) 
                FROM INFORMATION_SCHEMA.COLUMNS 
                WHERE TABLE_NAME = '{DB_TABLE}' 
                AND COLUMN_NAME IN ('Process', 'Line', 'Family', 'Model', 
                                  'Prime_Pass', 'Prime_Fail', 'Prime_Handle', 
                                  'Date', 'Time', 'TimePeriod')
            """)
            if cursor.fetchone()[0] != 10:
                log("Database table structure doesn't match expected columns")
                return False

            cursor.executemany(
                f"""INSERT INTO {DB_TABLE} 
                (Process, Line, Family, Model, Prime_Pass, Prime_Fail, 
                 Prime_Handle, Date, Time, TimePeriod) 
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                params
            )
            conn.commit()
            log(f"Successfully inserted {len(params)} records")
            
            # Update Timeperiod for all records based on their Time values
            if not update_time_periods():
                log("Warning: Timeperiod update failed for some records")
                
            return True

    except pyodbc.Error as ex:
        log(f"Database error: {ex}")
        if conn:
            conn.rollback()
        return False
    except Exception as ex:
        log(f"Unexpected error: {ex}")
        return False
    finally:
        if conn:
            conn.close()

def handle_alert():
    """Handle any alerts that may appear."""
    try:
        alert = driver.switch_to.alert
        alert_text = alert.text
        alert.accept()
        log(f"Alert handled: {alert_text}")
        return True
    except:
        return False

def wait_for_page_load(timeout=30):
    """Wait for the page to fully load."""
    try:
        WebDriverWait(driver, timeout).until(
            lambda d: d.execute_script("return document.readyState") == "complete"
        )
        return True
    except TimeoutException:
        log("Timeout waiting for page to load")
        return False

def switch_to_frame_with_element(by, value):
    """Check for element in iframes."""
    try:
        frames = driver.find_elements(By.TAG_NAME, "iframe")
        log(f"Found {len(frames)} iframes")
        for idx, frame in enumerate(frames):
            driver.switch_to.default_content()
            try:
                driver.switch_to.frame(frame)
                log(f"Checking iframe index {idx} for element {value}")
                WebDriverWait(driver, 300).until(EC.presence_of_element_located((by, value)))
                log(f"Switched to iframe index {idx} for element {value}")
                return True
            except TimeoutException:
                continue
        driver.switch_to.default_content()
        log(f"Could not find element {value} in any iframe")
        return False
    except Exception as e:
        log(f"Error checking iframes: {str(e)}")
        driver.switch_to.default_content()
        return False

def select_location():
    """Select location from dropdown."""
    try:
        # Handle any potential alert first
        handle_alert()
        
        # Wait for page to be fully loaded
        if not wait_for_page_load():
            return False

        # Check for login page
        login_indicators = [
            (By.XPATH, "//form[contains(@action, 'login')]"),
            (By.XPATH, "//input[@type='password']"),
            (By.XPATH, "//*[contains(text(), 'Sign In') or contains(text(), 'Login')]")
        ]
        for by, value in login_indicators:
            if driver.find_elements(by, value):
                log("Login page detected; authentication may be required")
                log("Please provide login form details (username field ID, password field ID, submit button ID)")
                driver.save_screenshot("login_page.png")
                with open("login_page_source.html", "w", encoding="utf-8") as f:
                    f.write(driver.page_source)
                return False
        log("No login form detected; proceeding with location selection")

        # Try finding LocationList with retries
        max_attempts = 3
        for attempt in range(1, max_attempts + 1):
            try:
                log(f"Trying to find LocationList (Attempt {attempt}/{max_attempts})")
                location_dropdown = WebDriverWait(driver, 3).until(
                    EC.presence_of_element_located((By.ID, "LocationList"))
                )
                location_dropdown = WebDriverWait(driver, 300).until(
                    EC.element_to_be_clickable((By.ID, "LocationList"))
                )
                log("Found LocationList in main content")
                break
            except TimeoutException:
                log("LocationList not found in main content. Trying iframes...")
                if switch_to_frame_with_element(By.ID, "LocationList"):
                    location_dropdown = WebDriverWait(driver, 300).until(
                        EC.element_to_be_clickable((By.ID, "LocationList"))
                    )
                    log("Found LocationList in iframe")
                    break
                log(f"Attempt {attempt} failed")
                if attempt < max_attempts:
                    log("Retrying immediately...")
                    driver.refresh()
                    wait_for_page_load()
                else:
                    log("Could not find LocationList after all attempts")
                    driver.save_screenshot("location_error.png")
                    with open("location_page_source.html", "w", encoding="utf-8") as f:
                        f.write(driver.page_source)
                    return False

        # JavaScript fallback
        log("Trying JavaScript fallback for location selection")
        driver.execute_script("""
            var dropdown = document.getElementById("LocationList");
            if (dropdown && dropdown.options.length > 1) {
                dropdown.selectedIndex = 1;
                var event = new Event('change', { bubbles: true });
                dropdown.dispatchEvent(event);
            }
        """)
        time.sleep(1)  # Reduced wait for page updates
        
        # Verify selection
        location_dropdown = driver.find_element(By.ID, "LocationList")
        if location_dropdown.get_attribute("selectedIndex") == "1":
            log("Location selected successfully")
            driver.switch_to.default_content()
            return True
        
        log("Location selection verification failed")
        driver.save_screenshot("location_error.png")
        with open("location_page_source.html", "w", encoding="utf-8") as f:
            f.write(driver.page_source)
        driver.switch_to.default_content()
        return False
        
    except Exception as e:
        log(f"Location selection failed: {str(e)}")
        driver.save_screenshot("location_error.png")
        with open("location_page_source.html", "w", encoding="utf-8") as f:
            f.write(driver.page_source)
        driver.switch_to.default_content()
        return False

def perform_initial_setup():
    """Perform initial page setup and location selection."""
    global initial_setup_complete
    try:
        log("Loading initial page")
        driver.get(MAIN_PAGE_URL)
        
        # Minimal wait after page load
        time.sleep(1)
        
        if not select_location():
            return False
            
        initial_setup_complete = True
        log("Initial setup completed successfully")
        return True
    except Exception as e:
        log(f"Setup failed: {str(e)}")
        driver.save_screenshot("setup_error.png")
        return False

def click_elements():
    """Click required form elements."""
    try:
        handle_alert()

        # Wait for page to stabilize
        time.sleep(1)
        
        first_element = WebDriverWait(driver, 200).until(
            EC.element_to_be_clickable((By.XPATH, '//*[@id="Panel7"]/table/tbody/tr[2]/td'))
        )
        first_element.click()
        log("Clicked Panel7 table element")

        second_element = WebDriverWait(driver, 200).until(
            EC.element_to_be_clickable((By.XPATH, '//*[@id="DPHU"]'))
        )
        second_element.click()
        log("Clicked DPHU")

        model_param = WebDriverWait(driver, 200).until(
            EC.element_to_be_clickable((By.XPATH, '//*[@id="ModelParam"]'))
        )
        model_param.click()
        log("Clicked ModelParam")

        line_checked = WebDriverWait(driver, 200).until(
            EC.element_to_be_clickable((By.XPATH, '//*[@id="Line_Checked"]'))
        )
        line_checked.click()
        log("Clicked Line_Checked")

        return True
    except Exception as e:
        log(f"Failed to click elements: {str(e)}")
        driver.save_screenshot("click_elements_error.png")
        return False

def update_time_fields():
    """Update time fields and submit the form."""
    try:
        now = datetime.datetime.now()
        current_time = now.strftime("%H:%M:%S")

        if now.time() < datetime.time(8, 30):
            start_date = (now - datetime.timedelta(days=1)).strftime("%m/%d/%Y")
        else:
            start_date = now.strftime("%m/%d/%Y")

        end_date = now.strftime("%m/%d/%Y")

        driver.execute_script(f"""
            document.getElementById("TextBox1").value = "{start_date}";
            document.getElementById("TextBox6").value = "08:30:00";
            document.getElementById("TextBox2").value = "{end_date}";
            document.getElementById("TextBox7").value = "{current_time}";
        """)
        log(f"Set TextBox1 to {start_date}, TextBox6 to 08:30:00, TextBox2 to {end_date}, TextBox7 to {current_time}")

        if not click_elements():
            return False

        generate_button = WebDriverWait(driver, 200).until(
            EC.element_to_be_clickable((By.ID, "Button3"))
        )
        generate_button.click()
        log("Clicked Button3")

        # Reduced wait for generation to complete
        time.sleep(2)
        return True
    except Exception as e:
        log(f"Time update failed: {str(e)}")
        driver.save_screenshot("time_fields_error.png")
        return False

def scrape_table_data():
    """Scrape data from GridView3."""
    try:
        log("Scraping table data")
        WebDriverWait(driver, 300).until(
            EC.presence_of_element_located((By.ID, "GridView3"))
        )
        
        # Minimal wait for data to load
        time.sleep(1)
        
        data = driver.execute_script("""
            const results = [];
            const table = document.getElementById("GridView3");
            if (!table) {
                console.error("Table not found");
                return [];
            }
            const headerRow = table.querySelector("tr");
            if (!headerRow) {
                console.error("Header row not found");
                return [];
            }
            const headers = Array.from(headerRow.querySelectorAll("th"));
            const primeFailIndex = headers.findIndex(th => th.textContent.trim() === "Prime Defect Count");
            if (primeFailIndex === -1) {
                console.error("Prime Defect Count column not found");
                return [];
            }
            const rows = Array.from(table.querySelectorAll("tr")).slice(1);
            for (const row of rows) {
                if (row.textContent.includes("Total")) continue;
                const cells = row.querySelectorAll("td");
                if (cells.length < 11) continue;
                results.push([
                    cells[1]?.textContent?.trim() || 'N/A',  // Process
                    cells[2]?.textContent?.trim() || 'N/A',  // Line
                    cells[4]?.textContent?.trim() || 'N/A',  // Family
                    cells[7]?.textContent?.replace(/,/g, '') || '0',  // Prime_Pass
                    cells[primeFailIndex]?.textContent?.replace(/,/g, '') || '0',  // Prime_Fail
                    cells[9]?.textContent?.replace(/,/g, '') || '0',  // Prime_Handle
                ]);
            }
            return results;
        """)
        log(f"Found {len(data or [])} rows of data")
        return data or []
    except Exception as e:
        log(f"Scraping failed: {str(e)}")
        driver.save_screenshot("scrape_error.png")
        return []

def execute_cycle():
    """Execute one cycle of data scraping and database update."""
    global initial_setup_complete
    try:
        if not initial_setup_complete:
            if not perform_initial_setup():
                return False
        else:
            log("Reloading main page")
            driver.get(MAIN_PAGE_URL)
            time.sleep(1)  # Minimal wait after navigation
            if not select_location():
                return False

        if not update_time_fields():
            return False

        data = scrape_table_data()
        if not data:
            return False

        return save_to_database(data)

    except Exception as e:
        log(f"Cycle failed: {str(e)}")
        driver.save_screenshot("cycle_error.png")
        return False

def main():
    """Main function to run the scraping cycles."""
    global driver
    log("PROGRAM STARTED")

    try:
        driver = initialize_driver()
        error_count = 0

        while True:
            cycle_start = time.time()

            try:
                if execute_cycle():
                    log(f"Cycle completed in {time.time() - cycle_start:.1f} seconds")
                    error_count = 0
                else:
                    error_count += 1
                    log(f"Cycle failed ({error_count}/3 attempts)")

                    if error_count >= 3:
                        log("Too many errors, restarting driver")
                        driver.quit()
                        driver = initialize_driver()
                        initial_setup_complete = False
                        error_count = 0

            except Exception as e:
                log(f"Unexpected error during cycle: {str(e)}")
                error_count += 1

    except KeyboardInterrupt:
        log("PROGRAM STOPPED BY USER")
    except Exception as e:
        log(f"Fatal error: {str(e)}")
    finally:
        if driver:
            driver.quit()
            log("WebDriver closed successfully")
        log("PROGRAM ENDED")

if __name__ == "__main__":
    main()