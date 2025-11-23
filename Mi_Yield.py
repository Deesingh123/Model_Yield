import os
import sys
import time
import logging
import threading
from datetime import datetime, timedelta
import pyodbc
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.webdriver.chrome.options import Options as ChromeOptions
from selenium.webdriver.support.ui import Select
from selenium.common.exceptions import TimeoutException, NoSuchFrameException, ElementClickInterceptedException, ElementNotInteractableException, StaleElementReferenceException, WebDriverException
from selenium.webdriver.common.action_chains import ActionChains

# Configure logging with thread name for clarity
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(threadName)s - %(levelname)s - %(message)s')

# Global dictionary to track thread heartbeats
thread_heartbeats = {}
monitor_lock = threading.Lock()
program_running = True

def dismiss_sweet_alert(driver):
    """Attempt to dismiss SweetAlert overlay if present."""
    try:
        confirm_button = WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, ".sa-confirm-button-container .confirm"))
        )
        driver.execute_script("arguments[0].click();", confirm_button)
        time.sleep(2)
        logging.info("SweetAlert dismissed successfully.")
        return True
    except TimeoutException:
        logging.debug("No SweetAlert found.")
        return False
    except Exception as e:
        logging.error(f"Error dismissing SweetAlert: {str(e)}")
        return False

def click_element_with_retry(driver, by, value, max_attempts=3, timeout=15):
    """Click an element with retry logic, falling back to JavaScript click and handling dropdowns."""
    for attempt in range(max_attempts):
        try:
            element = WebDriverWait(driver, timeout).until(
                EC.element_to_be_clickable((by, value))
            )
            driver.execute_script("arguments[0].scrollIntoView({block: 'center', inline: 'center'});", element)
            ActionChains(driver).move_to_element(element).perform()
            time.sleep(0.5)
            try:
                element.click()
            except ElementNotInteractableException:
                driver.execute_script("arguments[0].click();", element)
            logging.info(f"Successfully clicked element: {value}")
            return True
        except ElementClickInterceptedException:
            logging.debug(f"Element {value} click intercepted, attempting to dismiss SweetAlert.")
            dismiss_sweet_alert(driver)
            time.sleep(1)
        except (TimeoutException, ElementNotInteractableException, StaleElementReferenceException) as e:
            logging.warning(f"Attempt {attempt + 1} failed for element {value}: {str(e)}")
            time.sleep(1)
        except Exception as e:
            logging.error(f"Unexpected error for element {value}: {str(e)}")
            return False
    logging.error(f"Failed to click element {value} after {max_attempts} attempts.")
    return False

def switch_to_iframe(driver, iframe_index, max_attempts=3):
    """Switch to iframe with retry logic."""
    for attempt in range(max_attempts):
        try:
            iframes = driver.find_elements(By.TAG_NAME, "iframe")
            if len(iframes) > iframe_index:
                driver.switch_to.frame(iframes[iframe_index])
                logging.info(f"Successfully switched to iframe {iframe_index}")
                return True
            else:
                logging.warning(f"Iframe index {iframe_index} not found, attempt {attempt + 1}/{max_attempts}")
                time.sleep(1)
        except (NoSuchFrameException, Exception) as e:
            logging.error(f"Failed to switch to iframe {iframe_index}: {str(e)}")
            time.sleep(1)
    logging.error(f"Failed to switch to iframe {iframe_index} after {max_attempts} attempts.")
    return False

def update_heartbeat(thread_id):
    """Update the heartbeat timestamp for a thread."""
    with monitor_lock:
        thread_heartbeats[thread_id] = datetime.now()

def thread_monitor(thread_configs):
    """Monitor threads, terminate at 08:31 AM and 12:00 AM, restart at 08:33 AM and 12:02 AM."""
    global program_running
    logging.info("Thread monitor started.")
   
    while True:
        current_time = datetime.now()
       
        if (current_time.hour == 8 and current_time.minute == 31 and current_time.second < 10) or \
           (current_time.hour == 0 and current_time.minute == 1 and current_time.second < 10):
            if program_running:
                logging.info(f"Scheduled termination at {current_time.strftime('%I:%M %p')} triggered.")
                program_running = False
                time.sleep(10)
           
        if (current_time.hour == 8 and current_time.minute == 33 and current_time.second < 10) or \
           (current_time.hour == 0 and current_time.minute == 2 and current_time.second < 10):
            if not program_running:
                logging.info(f"Scheduled restart at {current_time.strftime('%I:%M %p')} triggered.")
                program_running = True
                with monitor_lock:
                    thread_heartbeats.clear()
                for i, (collection_name, options_list) in enumerate(thread_configs, 1):
                    thread = threading.Thread(
                        target=run_thread,
                        args=(i, collection_name, options_list),
                        name=f"Thread-{i}"
                    )
                    thread.start()
                    logging.info(f"Restarted Thread-{i} for collection {collection_name}")
       
        if program_running:
            with monitor_lock:
                for thread_id in list(thread_heartbeats.keys()):
                    last_heartbeat = thread_heartbeats.get(thread_id)
                    if last_heartbeat and (datetime.now() - last_heartbeat).total_seconds() > 300:
                        logging.error(f"Thread-{thread_id} not responding. Restarting thread.")
                        collection_name, options_list = thread_configs[thread_id - 1]
                        new_thread = threading.Thread(
                            target=run_thread,
                            args=(thread_id, collection_name, options_list),
                            name=f"Thread-{thread_id}"
                        )
                        new_thread.start()
                        del thread_heartbeats[thread_id]
               
        time.sleep(30)

def fetch_table_data(driver, thread_name, max_attempts=3):
    """Fetch table data with enhanced scrolling to handle dynamic and lazy-loaded content."""
    for attempt in range(max_attempts):
        try:
            # Ensure we're in the correct iframe
            driver.switch_to.default_content()
            if not switch_to_iframe(driver, 2):
                raise Exception(f"{thread_name}: Failed to switch to iframe 2 for data fetch")

            # Wait for table elements to be present
            WebDriverWait(driver, 60).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, '[colname="OPCODE"]'))
            )
            time.sleep(1)  # Additional wait for DOM stability

            # Attempt to find the table container for scrolling
            try:
                table_container = driver.find_element(By.XPATH, "//div[contains(@class, 'table-responsive') or contains(@class, 'grid-body') or contains(@style, 'overflow')]")
                driver.execute_script("arguments[0].scrollTop = 0;", table_container)  # Reset scroll position
            except:
                logging.warning(f"{thread_name}: Could not find table container for scrolling. Falling back to row-based scrolling.")

            # Initialize lists to store data
            data_to_insert = []
            fixed_time = datetime.strptime("08:30 AM", "%I:%M %p").time()
            current_datetime = datetime.now()
            reference_date = current_datetime.date()
            if (current_datetime.hour < 8 or (current_datetime.hour == 8 and current_datetime.minute <= 30)):
                reference_date = current_datetime.date() - timedelta(days=1)
           
            fixed_datetime = datetime.combine(reference_date, fixed_time)
            time_difference = abs((current_datetime - fixed_datetime).total_seconds()) / 60

            # Fetch initial set of OPCODE elements to determine row count
            op_elements = WebDriverWait(driver, 60).until(
                EC.presence_of_all_elements_located((By.CSS_SELECTOR, '[colname="OPCODE"]'))
            )
            num_rows = len(op_elements)
            if num_rows == 0:
                logging.warning(f"{thread_name}: No rows found in table.")
                return []

            logging.info(f"{thread_name}: Found {num_rows} rows in the table.")

            # Gradually scroll to load all rows (for lazy-loaded tables)
            try:
                last_height = driver.execute_script("return document.documentElement.scrollHeight")
                while True:
                    driver.execute_script("window.scrollTo(0, document.documentElement.scrollHeight);")
                    time.sleep(1)  # Wait for new content to load
                    new_height = driver.execute_script("return document.documentElement.scrollHeight")
                    if new_height == last_height:
                        break  # No more content loaded
                    last_height = new_height
                    # Re-fetch OPCODE elements to check if more rows loaded
                    op_elements = WebDriverWait(driver, 10).until(
                        EC.presence_of_all_elements_located((By.CSS_SELECTOR, '[colname="OPCODE"]'))
                    )
                    num_rows = len(op_elements)
                    logging.info(f"{thread_name}: After scrolling, found {num_rows} rows.")
            except Exception as e:
                logging.warning(f"{thread_name}: Error during page scroll: {str(e)}. Continuing with row-based scrolling.")

            # Iterate through rows, scrolling each into view
            for i in range(num_rows):
                try:
                    # Re-fetch elements to avoid staleness
                    op_elements = WebDriverWait(driver, 10).until(
                        EC.presence_of_all_elements_located((By.CSS_SELECTOR, '[colname="OPCODE"]'))
                    )
                    input_elements = WebDriverWait(driver, 10).until(
                        EC.presence_of_all_elements_located((By.CSS_SELECTOR, '[colname="CESHIZONGSHU"]'))
                    )
                    output_elements = WebDriverWait(driver, 10).until(
                        EC.presence_of_all_elements_located((By.CSS_SELECTOR, '[colname="YICITONGGUOSHU"]'))
                    )
                    fail_elements = WebDriverWait(driver, 10).until(
                        EC.presence_of_all_elements_located((By.CSS_SELECTOR, '[colname="BULIANGZONGSHU"]'))
                    )

                    # Ensure the current row is still valid
                    if i >= min(len(op_elements), len(input_elements), len(output_elements), len(fail_elements)):
                        logging.warning(f"{thread_name}: Row {i} exceeds available elements. Stopping.")
                        break

                    # Scroll to the current OPCODE element
                    driver.execute_script("arguments[0].scrollIntoView({block: 'center', inline: 'center'});", op_elements[i])
                    time.sleep(0.3)  # Increased pause to ensure scrolling completes

                    # Extract data for the current row
                    data_to_insert.append((
                        op_elements[i].text,
                        input_elements[i].text,
                        output_elements[i].text,
                        fail_elements[i].text,
                        current_datetime.date(),
                        current_datetime.time(),
                        time_difference
                    ))

                except (StaleElementReferenceException, TimeoutException) as e:
                    logging.warning(f"{thread_name}: Error processing row {i}: {str(e)}. Skipping row.")
                    continue

            logging.info(f"{thread_name}: Successfully fetched {len(data_to_insert)} rows.")
            return data_to_insert

        except StaleElementReferenceException as e:
            logging.warning(f"{thread_name}: Stale element in attempt {attempt + 1}/{max_attempts}: {str(e)}")
            if attempt < max_attempts - 1:
                time.sleep(2)  # Wait before retrying
                driver.switch_to.default_content()
                continue
            else:
                logging.error(f"{thread_name}: Failed to fetch table data after {max_attempts} attempts.")
                raise
        except Exception as e:
            logging.error(f"{thread_name}: Unexpected error while fetching table data: {str(e)}")
            raise

def run_thread(thread_id, collection_name, options_list):
    """Main function for each thread with specific collection and options."""
    global program_running
    retry_count = 0
    max_retries = 100
    driver = None
    conn = None
    cursor = None
    thread_name = f"Thread-{thread_id}"
    logging.info(f"Starting {thread_name} for collection {collection_name}")

    # Validate ChromeDriver path
    chromedriver_path = r"C:\Users\Administrator\Downloads\chromedriver-win64 (2)\chromedriver-win64\chromedriver.exe"
    if not os.path.isfile(chromedriver_path):
        logging.error(f"{thread_name}: ChromeDriver not found at {chromedriver_path}")
        return
    if not os.access(chromedriver_path, os.X_OK):
        logging.error(f"{thread_name}: ChromeDriver at {chromedriver_path} is not executable")
        return

    # Create table if it doesn't exist
    try:
        conn = pyodbc.connect(
            Driver='{ODBC Driver 17 for SQL Server}',
            Server='172.21.4.208,14700',
            Database='MI_YIELD',
            UID='sa1',
            PWD='123456'
        )
        cursor = conn.cursor()
        cursor.execute(f"""
            IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = '{collection_name}')
            CREATE TABLE {collection_name} (
                ID INT IDENTITY(1,1) PRIMARY KEY,
                StationName NVARCHAR(255),
                Input NVARCHAR(50),
                Output NVARCHAR(50),
                Fail NVARCHAR(50),
                DateCol DATE,
                TimeCol TIME,
                TimePeriod FLOAT
            )
        """)
        conn.commit()
        logging.info(f"{thread_name}: Ensured table {collection_name} exists in SQL Server.")
    except Exception as e:
        logging.error(f"{thread_name}: Failed to create table {collection_name}: {str(e)}")
        return
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()

    while program_running:
        try:
            update_heartbeat(thread_id)
           
            chrome_options = ChromeOptions()
            chrome_options.add_argument("window-size=1920,1080")
            # Comment out headless mode for debugging
            chrome_options.add_argument("--headless=new")
            chrome_options.add_argument("--disable-gpu")
            chrome_options.add_argument("--no-sandbox")
            chrome_options.add_argument("--disable-dev-shm-usage")
            chrome_options.add_argument("--log-level=3")
            chrome_options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.7339.81 Safari/537.36")
            chrome_options.add_argument("--disable-blink-features=AutomationControlled")
            chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
            chrome_options.add_experimental_option('useAutomationExtension', False)

            logging.info(f"{thread_name}: Initializing ChromeDriver from {chromedriver_path}")
            service = ChromeService(executable_path=chromedriver_path)
            driver = webdriver.Chrome(service=service, options=chrome_options)

            # Navigate to login page
            try:
                driver.get('http://192.168.100.14:81/LongCheereMes/Login')
                time.sleep(2)
                logging.info(f"{thread_name}: Navigated to login page.")
            except WebDriverException as e:
                logging.error(f"{thread_name}: Failed to access URL: {str(e)}")
                raise

            # Perform login
            try:
                search = WebDriverWait(driver, 15).until(
                    EC.presence_of_element_located((By.ID, "txt_account"))
                )
                search.clear()
                search.send_keys("7948")
                logging.info(f"{thread_name}: Entered user ID.")

                search = WebDriverWait(driver, 15).until(
                    EC.presence_of_element_located((By.ID, "txt_password"))
                )
                search.clear()
                search.send_keys("Dixon@123")
                search.send_keys(Keys.RETURN)
                time.sleep(10)
                logging.info(f"{thread_name}: Login attempt completed.")

                try:
                    error_message = driver.find_element(By.CLASS_NAME, "error-message")
                    logging.error(f"{thread_name}: Login failed: {error_message.text}")
                    raise Exception("Login failed")
                except:
                    logging.info(f"{thread_name}: No login error detected.")
            except Exception as e:
                logging.error(f"{thread_name}: Login failed: {str(e)}")
                raise

            # Navigate to dropdown and sub-menu
            dropdown_xpath = "//*[@id='ulnav']/li[2]/a"
            if not click_element_with_retry(driver, By.XPATH, dropdown_xpath, timeout=120):
                raise Exception(f"{thread_name}: Failed to click dropdown menu")
            time.sleep(2)

            submenu_xpath = "/html/body/div[4]/div[1]/div/div/div[1]/div/ul/li[2]/ul/li[15]/a/span"
            if not click_element_with_retry(driver, By.XPATH, submenu_xpath, timeout=120):
                raise Exception(f"{thread_name}: Failed to click sub-menu item")
            time.sleep(3)
            logging.info(f"{thread_name}: Navigated to Yield and First Pass Yield Query Tool.")

            # Set initial date and time
            if not switch_to_iframe(driver, 2):
                raise Exception(f"{thread_name}: Failed to switch to iframe 2")
            if not click_element_with_retry(driver, By.ID, "dateTimePicker3", timeout=30):
                raise Exception(f"{thread_name}: Failed to click dateTimePicker3")
            time.sleep(5)
            driver.switch_to.default_content()

            if not switch_to_iframe(driver, 4):
                raise Exception(f"{thread_name}: Failed to switch to iframe 4")

            today = datetime.now()
            previous_date = today - timedelta(days=1)
            previous_date_str = str(previous_date.day)
            previous_month_str = str(previous_date.month)

            if today.hour < 8 or (today.hour == 8 and today.minute <= 30):
                previous_date_element = WebDriverWait(driver, 15).until(
                    EC.element_to_be_clickable((By.XPATH, f"//td[starts-with(@onclick, 'day_Click({previous_date.year},{previous_month_str},{previous_date_str})')]"))
                )
                if not click_element_with_retry(driver, By.XPATH, f"//td[starts-with(@onclick, 'day_Click({previous_date.year},{previous_month_str},{previous_date_str})')]"):
                    raise Exception(f"{thread_name}: Failed to click previous date")
                logging.info(f"{thread_name}: Set previous date.")

            if not click_element_with_retry(driver, By.XPATH, "/html/body/div/div[4]/table/tbody/tr[1]/td[1]/input[1]"):
                raise Exception(f"{thread_name}: Failed to set hour")
            button = driver.find_element(By.XPATH, "/html/body/div/div[4]/table/tbody/tr[1]/td[1]/input[1]")
            button.clear()
            button.send_keys("8")

            if not click_element_with_retry(driver, By.XPATH, "/html/body/div/div[4]/table/tbody/tr[1]/td[1]/input[3]"):
                raise Exception(f"{thread_name}: Failed to set minute")
            button = driver.find_element(By.XPATH, "/html/body/div/div[4]/table/tbody/tr[1]/td[1]/input[3]")
            button.send_keys("30")

            if not click_element_with_retry(driver, By.XPATH, "/html/body/div/div[4]/table/tbody/tr[1]/td[1]/input[5]"):
                raise Exception(f"{thread_name}: Failed to set second")
            button = driver.find_element(By.XPATH, "/html/body/div/div[4]/table/tbody/tr[1]/td[1]/input[5]")
            button.clear()
            button.send_keys("00")
            button.send_keys(Keys.RETURN)
            logging.info(f"{thread_name}: Set time to 08:30:00.")

            driver.switch_to.default_content()
            if not switch_to_iframe(driver, 2):
                raise Exception(f"{thread_name}: Failed to switch to iframe 2")

            if not click_element_with_retry(driver, By.CLASS_NAME, "fs-label"):
                raise Exception(f"{thread_name}: Failed to click fs-label")

            options = WebDriverWait(driver, 15).until(
                EC.presence_of_all_elements_located((By.CLASS_NAME, "fs-option-label"))
            )
            for option in options:
                if option.text in options_list:
                    driver.execute_script("arguments[0].click();", option)
            logging.info(f"{thread_name}: Selected options {options_list}")

            driver.find_element(By.TAG_NAME, "body").send_keys(Keys.ESCAPE)
            time.sleep(3)

            if not click_element_with_retry(driver, By.XPATH, "/html/body/div[1]/form/div[3]/label[1]/name[2]/input"):
                raise Exception(f"{thread_name}: Failed to click input checkbox")
            time.sleep(3)

            # Handle ISBACK dropdown
            try:
                select_element = WebDriverWait(driver, 15).until(
                    EC.presence_of_element_located((By.XPATH, "//*[@id='ISBACK']"))
                )
                select = Select(select_element)
                select.select_by_index(1)
                logging.info(f"{thread_name}: Selected ISBACK option 2.")
            except Exception as e:
                logging.error(f"{thread_name}: Failed to select ISBACK option: {str(e)}")
                raise Exception(f"{thread_name}: Failed to select ISBACK option")

            driver.switch_to.default_content()
            if not switch_to_iframe(driver, 2):
                raise Exception(f"{thread_name}: Failed to switch to iframe 2")
            time.sleep(5)

            # Initial search
            try:
                search_button = WebDriverWait(driver, 60).until(
                    EC.element_to_be_clickable((By.ID, "btn_search3"))
                )
                driver.execute_script("arguments[0].scrollIntoView({block: 'center', inline: 'center'});", search_button)
                ActionChains(driver).move_to_element(search_button).perform()
                time.sleep(0.5)
                try:
                    search_button.click()
                except ElementNotInteractableException:
                    driver.execute_script("arguments[0].click();", search_button)
                logging.info(f"{thread_name}: Successfully clicked btn_search3")
            except Exception as e:
                logging.error(f"{thread_name}: Failed to click btn_search3: {str(e)}")
                raise Exception(f"{thread_name}: Failed to click btn_search3")

            WebDriverWait(driver, 60).until(
                EC.invisibility_of_element_located((By.CLASS_NAME, "img"))
            )
            logging.info(f"{thread_name}: Element has disappeared.")
            time.sleep(3)

            iteration_count = 1
            while program_running:
                try:
                    conn = pyodbc.connect(
                        Driver='{ODBC Driver 17 for SQL Server}',
                        Server='172.21.4.208,14700',
                        Database='MI_YIELD',
                        UID='sa1',
                        PWD='123456'
                    )
                    cursor = conn.cursor()

                    try:
                        cursor.execute("SELECT 1")
                        result = cursor.fetchone()
                        logging.info(f"{thread_name}: SQL Server connection successful!")
                    except Exception as e:
                        logging.error(f"{thread_name}: SQL Server connection failed: {str(e)}")
                        raise

                    driver.switch_to.default_content()
                    start_time = time.time()

                    if not switch_to_iframe(driver, 2):
                        raise Exception(f"{thread_name}: Failed to switch to iframe 2")

                    dismiss_sweet_alert(driver)

                    if not click_element_with_retry(driver, By.ID, "dateTimePicker4"):
                        raise Exception(f"{thread_name}: Failed to click dateTimePicker4")

                    driver.switch_to.default_content()
                    if not switch_to_iframe(driver, 4):
                        raise Exception(f"{thread_name}: Failed to switch to iframe 4")

                    if not click_element_with_retry(driver, By.XPATH, "//*[@id='dpTodayInput']"):
                        raise Exception(f"{thread_name}: Failed to click dpTodayInput")

                    driver.switch_to.default_content()
                    if not switch_to_iframe(driver, 2):
                        raise Exception(f"{thread_name}: Failed to switch to iframe 2")

                    if not click_element_with_retry(driver, By.ID, "btn_search3"):
                        raise Exception(f"{thread_name}: Failed to click btn_search3")

                    WebDriverWait(driver, 60).until(
                        EC.invisibility_of_element_located((By.CLASS_NAME, "img"))
                    )
                    logging.info(f"{thread_name}: Element has disappeared in continuous loop.")
                    time.sleep(3)

                    # Fetch table data with enhanced scrolling
                    data_to_insert = fetch_table_data(driver, thread_name, max_attempts=3)

                    if data_to_insert:
                        cursor.execute(f"DELETE FROM {collection_name}")
                        for data in data_to_insert:
                            cursor.execute(
                                f"""
                                INSERT INTO {collection_name} (StationName, Input, Output, Fail, DateCol, TimeCol, TimePeriod)
                                VALUES (?, ?, ?, ?, ?, ?, ?)
                                """,
                                data
                            )
                        conn.commit()
                        logging.info(f"{thread_name}: Successfully inserted {len(data_to_insert)} records into SQL Server!")
                    else:
                        logging.warning(f"{thread_name}: No data to insert into SQL Server.")
                        cursor.execute(f"DELETE FROM {collection_name}")
                        conn.commit()

                    end_time = time.time()
                    logging.info(f"{thread_name}: Time taken to navigate to the webpage: {end_time - start_time} seconds")
                    iteration_count += 1
                    time.sleep(2)

                    update_heartbeat(thread_id)
                except Exception as e:
                    logging.error(f"{thread_name}: Error in continuous loop: {str(e)}")
                    retry_count += 1
                    if retry_count >= max_retries:
                        logging.error(f"{thread_name}: Max retries reached in continuous loop. Restarting.")
                        break
                    time.sleep(5)
                    driver.switch_to.default_content()
                    continue
                finally:a
                    if cursor:
                        cursor.close()
                    if conn:
                        conn.close()
                        logging.info(f"{thread_name}: SQL Server connection closed.")

            if driver:
                driver.quit()
                logging.info(f"{thread_name}: WebDriver closed.")
            time.sleep(10)

        except Exception as e:
            logging.error(f"{thread_name}: Error occurred on retry {retry_count + 1}/{max_retries}: {str(e)}")
            retry_count += 1
            if retry_count >= max_retries:
                logging.error(f"{thread_name}: Max retries reached. Waiting for next cycle.")
                if driver:
                    driver.quit()
                    logging.info(f"{thread_name}: WebDriver closed.")
                time.sleep(10)
                retry_count = 0
            time.sleep(5)

def main():
    """Main function to start 5 parallel threads with monitoring."""
    global program_running
    threads = []
    thread_configs = [
        ("Line01", [f"MI-A01", f"MI-D01", f"MI-P01", f"MI-T01"]),
        ("Line02", [f"MI-A02", f"MI-D02", f"MI-P02", f"MI-T02"]),
        ("Line03", [f"MI-A03", f"MI-D03", f"MI-P03", f"MI-T03"]),
        ("Line04", [f"MI-A04", f"MI-D04", f"MI-P04", f"MI-T04"]),
        ("Line05", [f"MI-A05", f"MI-D05", f"MI-P05", f"MI-T05"]),
    ]

    monitor_thread = threading.Thread(
        target=thread_monitor,
        args=(thread_configs,),
        name="Monitor-Thread"
    )
    monitor_thread.daemon = True
    monitor_thread.start()

    for i, (collection_name, options_list) in enumerate(thread_configs, 1):
        thread = threading.Thread(
            target=run_thread,
            args=(i, collection_name, options_list),
            name=f"Thread-{i}"
        )
        threads.append(thread)
        thread.start()

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        logging.info("Program interrupted by user. Shutting down.")
        program_running = False
        for thread in threads:
            thread.join()

if __name__ == '__main__':
    main()
