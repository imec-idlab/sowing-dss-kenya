# sms_manager.py

import sqlite3
import os
import logging
import time
from config import DB_PATHS, SMS_CONFIG

logger = logging.getLogger(__name__)

class SMSManager:
    def __init__(self):
        self.username = SMS_CONFIG['username']
        self.api_key = SMS_CONFIG['api_key']
        self.triggers_db_path = DB_PATHS['triggers_db']
        self.max_retries = SMS_CONFIG['max_retries']
        self.retry_delay = SMS_CONFIG['retry_delay']
        
        self.initialize_sms_service()
    
    def initialize_sms_service(self):
        """Initialize Africa's Talking (skipped in simulate mode)"""
        self.simulate = SMS_CONFIG['mode'] != 'live'
        if self.simulate:
            self.sms = 'simulated'
            return
        if not self.api_key or not SMS_CONFIG['test_phone']:
            logger.error("SMS_MODE=live but AT_API_KEY / AT_PHONE are not set")
            self.sms = None
            return
        try:
            import africastalking
            africastalking.initialize(self.username, self.api_key)
            self.sms = africastalking.SMS
            logger.info("Africa's Talking initialized successfully")
        except Exception as e:
            logger.error(f"Failed to initialize Africa's Talking: {e}")
            self.sms = None
    
    def get_db_connection(self):
        """Get database connection with better error handling"""
        max_retries = 5
        for attempt in range(max_retries):
            try:
                conn = sqlite3.connect(self.triggers_db_path, timeout=30.0)
                conn.execute("PRAGMA busy_timeout = 30000")
                return conn
            except sqlite3.OperationalError as e:
                if "database is locked" in str(e) and attempt < max_retries - 1:
                    time.sleep(1)
                else:
                    logger.error(f"Failed to get DB connection: {e}")
                    return None
        return None
    
    def send_sms_with_retry(self, message):
        """Send SMS with retry logic - can be called directly"""
        if not self.sms:
            logger.error("SMS service not available")
            return False
        
        phone_number = SMS_CONFIG['test_phone']
        if self.simulate:
            logger.info(f"[SIMULATED SMS] {message}")
            return True
        
        for attempt in range(self.max_retries):
            try:
                logger.info(f"SMS attempt {attempt + 1}: Sending to {phone_number}")
                logger.info(f"SMS Message: {message}")
                
                response = self.sms.send(message, [phone_number])
                
                if response['SMSMessageData']['Recipients'][0]['status'] == 'Success':
                    logger.info(f"SMS SENT SUCCESS: {message[:50]}...")
                    return True
                else:
                    logger.warning(f"SMS attempt {attempt + 1} failed: {response}")
                    
            except Exception as e:
                error_str = str(e)
                logger.warning(f"SMS attempt {attempt + 1} failed: {error_str}")
                
                if attempt < self.max_retries - 1:
                    sleep_time = self.retry_delay * (2 ** attempt)
                    logger.info(f"Retrying in {sleep_time} seconds...")
                    time.sleep(sleep_time)
        
        logger.error(f"Failed to send SMS after {self.max_retries} attempts: {message}")
        return False
    
    def process_pending_messages(self):
        """Process pending SMS messages with better error handling"""
        if not self.sms:
            logger.error("SMS service not available")
            return
        
        conn = self.get_db_connection()
        if not conn:
            logger.error("Cannot get database connection for SMS processing")
            return
            
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT id, message FROM triggers WHERE processed = 0")
            rows = cursor.fetchall()
            
            logger.info(f"Processing {len(rows)} pending SMS messages")
            
            for row in rows:
                trigger_id, message = row
                if self.send_sms_with_retry(message):
                    cursor.execute("UPDATE triggers SET processed = 1 WHERE id = ?", (trigger_id,))
                    logger.info(f"Sent and marked SMS for trigger {trigger_id}")
                else:
                    logger.error(f"Failed to send SMS for trigger {trigger_id}")
            
            conn.commit()
            
        except Exception as e:
            logger.error(f"Error processing pending messages: {e}")
        finally:
            conn.close()