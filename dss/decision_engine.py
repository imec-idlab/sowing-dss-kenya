# decision_engine.py

import sqlite3
import time
import threading
from datetime import datetime, timedelta
import logging
from trigger_engine import TriggerEngine
from apsim_manager import ApsimManager
from config import DB_PATHS, WEATHER_PATHS, SIMULATION_CONFIG, SMS_TEMPLATES

logger = logging.getLogger(__name__)

class DecisionEngine:
    def __init__(self, triggers_db_path, weather_db_path, forecast_csv_path):
        self.triggers_db_path = triggers_db_path
        self.weather_db_path = weather_db_path
        self.forecast_csv_path = forecast_csv_path
        self.trigger_engine = TriggerEngine(weather_db_path, forecast_csv_path)
        self.apsim_manager = ApsimManager()
        self.maize_growth_days = 120
        self.sms_queue = []
        self.sms_lock = threading.Lock()
    
    def get_db_connection(self):
        """Get database connection with retry logic"""
        max_retries = 10
        for attempt in range(max_retries):
            try:
                conn = sqlite3.connect(self.triggers_db_path, timeout=60.0)
                conn.execute("PRAGMA busy_timeout = 60000")
                return conn
            except sqlite3.OperationalError as e:
                if "database is locked" in str(e) and attempt < max_retries - 1:
                    time.sleep(2)
                    logger.warning(f"Database locked, retry {attempt + 1}/{max_retries}")
                else:
                    logger.error(f"Failed to get DB connection: {e}")
                    raise e
        return None

    def get_alert_details(self, alert_id):
        """Get alert details from database"""
        conn = self.get_db_connection()
        if not conn:
            return None
            
        try:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT id, condition_detected_date, predicted_sowing_date, 
                       actual_sowing_date, trigger_type, rain_amount, rain_days, status, event_sim_date
                FROM sowing_alerts WHERE id = ?
            """, (alert_id,))
            result = cursor.fetchone()
            
            if result:
                return {
                    'id': result[0],
                    'condition_detected_date': result[1],
                    'predicted_sowing_date': result[2],
                    'actual_sowing_date': result[3],
                    'trigger_type': result[4],
                    'rain_amount': result[5],
                    'rain_days': result[6],
                    'status': result[7],
                    'event_sim_date': result[8]
                }
            return None
        finally:
            conn.close()
    
    def get_trigger_details_from_db(self, alert_id):
        """Get complete trigger details including original detection data"""
        conn = self.get_db_connection()
        if not conn:
            return None
            
        try:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT condition_detected_date, predicted_sowing_date, trigger_type, 
                       rain_amount, rain_days, event_sim_date
                FROM sowing_alerts WHERE id = ?
            """, (alert_id,))
            result = cursor.fetchone()
            
            if result:
                condition_date = datetime.strptime(result[0], '%Y-%m-%d')
                sowing_date = datetime.strptime(result[1], '%Y-%m-%d')
                
                # Rain window length comes from the pattern definition
                trigger_type = result[2]
                rain_days = TriggerEngine.pattern_days(trigger_type)

                # Rain period is the days BEFORE sowing date
                start_date = sowing_date - timedelta(days=rain_days)
                end_date = sowing_date - timedelta(days=1)
                
                return {
                    'pattern_name': result[2],
                    'start_date': start_date,
                    'end_date': end_date,
                    'sowing_date': sowing_date,
                    'rain_amount': result[3],
                    'rain_days': result[4],
                    'event_sim_date': result[5]
                }
            return None
        finally:
            conn.close()
    
    def is_field_available(self):
        """Check if field is available for new sowing"""
        conn = self.get_db_connection()
        if not conn:
            return True
            
        try:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT COUNT(*) FROM sowing_alerts 
                WHERE status = 'growing' 
                AND actual_sowing_date IS NOT NULL
            """)
            active_crops = cursor.fetchone()[0]
            
            available = active_crops == 0
            logger.info(f"Field availability: {active_crops} active crops, available: {available}")
            return available
                
        except Exception as e:
            logger.error(f"Error checking field availability: {e}")
            return True
        finally:
            conn.close()
    
    def process_new_triggers(self, triggers, current_date):
        """Process newly detected triggers"""
        logger.info(f"Processing {len(triggers)} new triggers for {current_date}")
        if not triggers:
            return

        if not self.is_field_available():
            logger.info("Field not available for new sowing")
            return

        if SIMULATION_CONFIG['one_active_alert']:
            # One open recommendation at a time: skip while an alert awaits verification,
            # otherwise issue only the earliest sowing opportunity.
            if self.has_pending_alert():
                logger.info("An alert is already pending verification; new triggers ignored")
                return
            triggers = triggers[:1]

        for trigger in triggers:
            if not self.is_duplicate_trigger(trigger, current_date):
                self.create_sowing_alert(trigger, current_date)
            else:
                logger.info(f"Skipping duplicate trigger: {trigger['pattern_name']}")
    
    def has_pending_alert(self):
        """True if any alert is still waiting for its verification day"""
        conn = self.get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM sowing_alerts WHERE status IN ('detected', 'prepared', 'amended')")
            return cursor.fetchone()[0] > 0
        finally:
            conn.close()

    def is_duplicate_trigger(self, trigger, current_date):
        """Check for duplicate triggers"""
        conn = self.get_db_connection()
        if not conn:
            return True
            
        try:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT id FROM sowing_alerts 
                WHERE trigger_type = ? 
                AND ABS(JULIANDAY(predicted_sowing_date) - JULIANDAY(?)) <= 2
                AND status IN ('detected', 'prepared', 'verified', 'amended', 'growing')
            """, (trigger['pattern_name'], trigger['sowing_date'].strftime('%Y-%m-%d')))
            
            return cursor.fetchone() is not None
        finally:
            conn.close()
    
    def create_sowing_alert(self, trigger, detection_date):
        """Create new sowing alert"""
        conn = self.get_db_connection()
        if not conn:
            return
            
        try:
            cursor = conn.cursor()
            
            # Check if event_sim_date column exists, if not alter table
            try:
                cursor.execute("SELECT event_sim_date FROM sowing_alerts LIMIT 1")
            except sqlite3.OperationalError:
                cursor.execute("ALTER TABLE sowing_alerts ADD COLUMN event_sim_date TEXT")
                logger.info("Added event_sim_date column to sowing_alerts table")
            
            cursor.execute("""
                INSERT INTO sowing_alerts
                (condition_detected_date, predicted_sowing_date, trigger_type,
                 rain_amount, rain_days, status, event_sim_date, stage, strategy)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                detection_date.strftime('%Y-%m-%d'),
                trigger['sowing_date'].strftime('%Y-%m-%d'),
                trigger['pattern_name'],
                trigger['rain_amount'],
                trigger['rain_days'],
                'detected',
                trigger.get('event_sim_date', detection_date.strftime('%Y-%m-%d')),
                trigger.get('stage'),
                self.trigger_engine.strategy
            ))
            
            alert_id = cursor.lastrowid
            conn.commit()
            logger.info(f"? CREATED sowing alert {alert_id} for {trigger['pattern_name']} on {trigger['sowing_date'].date()}")
            
            # Queue preparation SMS
            self.queue_sms(alert_id, 'preparation', trigger)
        finally:
            conn.close()
    
    def check_verifications_due(self, current_date):
        """Check alerts that need verification today"""
        conn = self.get_db_connection()
        if not conn:
            return
            
        try:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT id FROM sowing_alerts 
                WHERE predicted_sowing_date = ? 
                AND status IN ('detected', 'prepared', 'amended')
            """, (current_date.strftime('%Y-%m-%d'),))
            
            alerts_to_verify = cursor.fetchall()
            logger.info(f"Found {len(alerts_to_verify)} alerts to verify for {current_date}")
            
            for alert_row in alerts_to_verify:
                self.verify_sowing_conditions(alert_row[0], current_date)
        finally:
            conn.close()
    
    def verify_sowing_conditions(self, alert_id, verification_date):
        """SIMPLIFIED VERIFICATION: Just check if we have enough rain"""
        try:
            alert = self.get_alert_details(alert_id)
            if not alert:
                logger.error(f"Alert {alert_id} not found")
                return
            
            logger.info(f"?? VERIFYING alert {alert_id}: {alert['trigger_type']} for {alert['predicted_sowing_date']}")
            
            # A crop is already growing: this alert is superseded, not a rain failure
            if not self.is_field_available():
                logger.info(f"Field not available for alert {alert_id}, marking as superseded")
                self.set_alert_outcome(alert_id, 'superseded', 0, 'Field occupied by a growing crop', None)
                return
            
            # Get the original trigger details from database
            trigger_details = self.get_trigger_details_from_db(alert_id)
            if not trigger_details:
                logger.error(f"Could not get trigger details for alert {alert_id}")
                self.handle_verification_failure(alert_id, verification_date, "Could not retrieve trigger details")
                return
            
            logger.info(f"Trigger details: {trigger_details['pattern_name']} from {trigger_details['start_date'].date()} to {trigger_details['end_date'].date()}")
            
            conditions_met = self.trigger_engine.verify_trigger_conditions(trigger_details, verification_date)
            observed = self.trigger_engine.last_verification.get('observed_mm')

            if conditions_met:
                self.handle_verification_success(alert_id, verification_date, observed)
            else:
                reason = self.trigger_engine.last_verification.get('reason', 'Rain conditions not met')
                self.handle_verification_failure(alert_id, verification_date, reason, observed)

        except Exception as e:
            logger.error(f"Error in verification for alert {alert_id}: {e}")
            self.handle_verification_failure(alert_id, verification_date, f"Error: {str(e)}")
    
    def set_alert_outcome(self, alert_id, status, passed, reason, observed_mm):
        """Record the verification outcome of an alert"""
        conn = self.get_db_connection()
        try:
            conn.execute("""
                UPDATE sowing_alerts
                SET status = ?, verification_passed = ?, failure_reason = ?, observed_rain = ?
                WHERE id = ?
            """, (status, passed, reason, observed_mm, alert_id))
            conn.commit()
        finally:
            conn.close()

    def handle_verification_success(self, alert_id, verification_date, observed_mm=None):
        """Handle successful verification"""
        conn = self.get_db_connection()
        if not conn:
            return

        try:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE sowing_alerts
                SET status = 'verified', verification_passed = 1, actual_sowing_date = ?,
                    observed_rain = ?, failure_reason = NULL
                WHERE id = ?
            """, (verification_date.strftime('%Y-%m-%d'), observed_mm, alert_id))
            # Commit before queue_sms opens its own connection (otherwise SQLite self-deadlocks)
            conn.commit()

            logger.info(f"VERIFICATION PASSED for alert {alert_id}")
            self.queue_sms(alert_id, 'sowing_confirmation', {})

            # Start APSIM simulation
            self.start_apsim_simulation(alert_id, verification_date)
            self.start_phenology_monitoring(alert_id)
            
        except Exception as e:
            logger.error(f"Error handling verification success: {e}")
        finally:
            conn.close()
    
    def handle_verification_failure(self, alert_id, verification_date, failure_reason, observed_mm=None):
        """Handle verification failure"""
        conn = None
        try:
            # FIRST: Send SMS immediately without waiting for database
            alert = self.get_alert_details(alert_id)
            if alert:
                failure_data = {
                    'predicted_date': alert['predicted_sowing_date'],
                    'failure_reason': failure_reason
                }
                logger.info(f"CRITICAL: Sending failure SMS for alert {alert_id}")
                self.emergency_sms_send(alert_id, 'verification_failed', failure_data)
            
            # THEN: Update database with retries
            max_db_retries = 5
            for db_attempt in range(max_db_retries):
                try:
                    conn = self.get_db_connection()
                    if not conn:
                        continue
                        
                    cursor = conn.cursor()
                    cursor.execute("""
                        UPDATE sowing_alerts
                        SET status = 'failed', verification_passed = 0,
                            failure_reason = ?, observed_rain = ?
                        WHERE id = ?
                    """, (failure_reason, observed_mm, alert_id))
                    
                    logger.info(f"? VERIFICATION FAILED for alert {alert_id}: {failure_reason}")
                    conn.commit()
                    break
                    
                except Exception as e:
                    logger.error(f"DB update failed attempt {db_attempt + 1}: {e}")
                    if conn:
                        conn.close()
                        conn = None
                    if db_attempt < max_db_retries - 1:
                        time.sleep(2)
            
            # FINALLY: Re-analyze for new opportunities
            if alert:
                condition_date = datetime.strptime(alert['condition_detected_date'], '%Y-%m-%d')
                predicted_date = datetime.strptime(alert['predicted_sowing_date'], '%Y-%m-%d')
                
                alert_dict = {
                    'pattern_name': alert['trigger_type'],
                    'start_date': condition_date,
                    'sowing_date': predicted_date
                }
                
                new_trigger = self.trigger_engine.reanalyze_after_failure(alert_dict, verification_date)
                
                if new_trigger:
                    logger.info(f"? Re-analysis found new trigger: {new_trigger['pattern_name']}")
                    self.create_amended_alert(new_trigger, verification_date, alert_id)
                else:
                    logger.info("Re-analysis found no new triggers")
            
        except Exception as e:
            logger.error(f"Error in handle_verification_failure: {e}")
        finally:
            if conn:
                conn.close()

    # ... (keep all other methods the same as previous version)

    def emergency_sms_send(self, alert_id, sms_type, extra_data=None):
        """EMERGENCY SMS SEND - Multiple fallback methods to ensure delivery"""
        message = self.generate_sms_message(alert_id, sms_type, extra_data)
        logger.info(f"EMERGENCY SMS ATTEMPT: {message}")
        
        # Method 1: Try database first
        if self.try_database_sms(alert_id, sms_type, message):
            return True
            
        # Method 2: Try in-memory queue
        if self.try_memory_queue(alert_id, sms_type, message):
            return True
            
        # Method 3: Direct SMS send (bypass queue)
        if self.try_direct_sms(message):
            return True
            
        # Method 4: Log as critical failure
        logger.critical(f"FAILED TO SEND CRITICAL SMS: {message}")
        return False

    def try_database_sms(self, alert_id, sms_type, message):
        """Try to queue SMS via database with aggressive retry"""
        max_retries = 8
        for attempt in range(max_retries):
            try:
                conn = self.get_db_connection()
                if not conn:
                    continue
                    
                cursor = conn.cursor()
                cursor.execute(
                    "INSERT INTO triggers (event, message, processed) VALUES (?, ?, 0)", 
                    (f"{sms_type}_alert_{alert_id}", message)
                )
                conn.commit()
                conn.close()
                
                logger.info(f"SUCCESS: Database SMS queued for alert {alert_id}: {message}")
                return True
                    
            except Exception as e:
                logger.warning(f"Database SMS attempt {attempt + 1} failed: {e}")
                if attempt < max_retries - 1:
                    time.sleep(3)
                    
        return False

    def try_memory_queue(self, alert_id, sms_type, message):
        """Fallback: Use in-memory queue"""
        try:
            with self.sms_lock:
                self.sms_queue.append({
                    'alert_id': alert_id,
                    'sms_type': sms_type,
                    'message': message,
                    'timestamp': datetime.now()
                })
            logger.info(f"SUCCESS: Memory queue SMS for alert {alert_id}")
            return True
        except Exception as e:
            logger.error(f"Memory queue failed: {e}")
            return False

    def try_direct_sms(self, message):
        """Last resort: Try to send SMS directly"""
        try:
            from sms_manager import SMSManager
            sms_manager = SMSManager()
            if sms_manager.send_sms_with_retry(message):
                logger.info(f"SUCCESS: Direct SMS sent: {message}")
                return True
        except Exception as e:
            logger.error(f"Direct SMS failed: {e}")
        return False

    def process_memory_queue(self):
        """Process any SMS messages stuck in memory queue"""
        try:
            with self.sms_lock:
                if not self.sms_queue:
                    return
                    
                processed = []
                for sms_item in self.sms_queue:
                    if self.try_database_sms(sms_item['alert_id'], sms_item['sms_type'], sms_item['message']):
                        processed.append(sms_item)
                
                for item in processed:
                    self.sms_queue.remove(item)
                    
                if processed:
                    logger.info(f"Processed {len(processed)} queued SMS messages")
                    
        except Exception as e:
            logger.error(f"Error processing memory queue: {e}")

    def queue_sms(self, alert_id, sms_type, extra_data=None):
        """Queue SMS for sending - URGENT messages get priority"""
        try:
            message = self.generate_sms_message(alert_id, sms_type, extra_data)
            
            # CRITICAL: Failure messages get emergency handling
            if sms_type == 'verification_failed':
                logger.critical(f"URGENT: Queueing failure SMS for alert {alert_id}")
                return self.emergency_sms_send(alert_id, sms_type, extra_data)
            
            # Normal messages use standard queue
            max_retries = 5
            for attempt in range(max_retries):
                try:
                    conn = self.get_db_connection()
                    if not conn:
                        if attempt < max_retries - 1:
                            time.sleep(1)
                            continue
                        else:
                            logger.error(f"Failed to get DB connection after {max_retries} attempts")
                            return self.try_memory_queue(alert_id, sms_type, message)
                    
                    cursor = conn.cursor()
                    cursor.execute(
                        "INSERT INTO triggers (event, message, processed) VALUES (?, ?, 0)", 
                        (f"{sms_type}_alert_{alert_id}", message)
                    )
                    conn.commit()
                    conn.close()
                    
                    logger.info(f"Successfully queued SMS: {sms_type} for alert {alert_id}")
                    logger.info(f"SMS Message: {message}")
                    return True
                        
                except sqlite3.OperationalError as e:
                    if "database is locked" in str(e) and attempt < max_retries - 1:
                        logger.warning(f"Database locked, retry {attempt + 1}/{max_retries}")
                        time.sleep(2)
                    else:
                        logger.error(f"Database error queuing SMS: {e}")
                        return self.try_memory_queue(alert_id, sms_type, message)
                except Exception as e:
                    logger.error(f"Error queuing SMS: {e}")
                    if attempt < max_retries - 1:
                        time.sleep(1)
                    else:
                        return self.try_memory_queue(alert_id, sms_type, message)
            
            return False
            
        except Exception as e:
            logger.error(f"Critical error in queue_sms: {e}")
            return self.try_memory_queue(alert_id, sms_type, self.generate_sms_message(alert_id, sms_type, extra_data))

    def generate_sms_message(self, alert_id, sms_type, extra_data=None):
        """Generate SMS message"""
        try:
            alert = self.get_alert_details(alert_id)
            if not alert:
                return "Agricultural advisory message."
            
            predicted_date = alert.get('predicted_sowing_date')
            trigger_type = alert.get('trigger_type')
            
            if sms_type == 'preparation':
                if trigger_type in SMS_TEMPLATES:
                    return SMS_TEMPLATES[trigger_type].format(date=predicted_date)
                else:
                    return f"Prepare to start sowing on {predicted_date}. {trigger_type} pattern detected."
            
            elif sms_type == 'sowing_confirmation':
                return SMS_TEMPLATES['sowing_confirmation']
            
            elif sms_type == 'verification_failed':
                failure_reason = extra_data.get('failure_reason', 'Conditions not met') if extra_data else 'Conditions not met'
                return SMS_TEMPLATES['verification_failed'].format(date=predicted_date)
            
            elif sms_type == 'amended_preparation':
                if trigger_type in SMS_TEMPLATES:
                    return SMS_TEMPLATES[trigger_type].format(date=predicted_date)
                else:
                    return f"New Opportunity: Prepare to start sowing on {predicted_date}. Amended {trigger_type} pattern."
            
            elif sms_type == 'phenology_update' and extra_data:
                stage = extra_data.get('stage', 'Unknown')
                return f"You are now starting the {stage} stage of the crop planting."
            
            elif sms_type == 'crop_failure' and extra_data:
                return f"Crop Failure: {extra_data.get('failure_reason', 'Unknown reason')}. Field available for new planting."
            
            elif sms_type == 'crop_harvest' and extra_data:
                # APSIM Maize.Grain.Wt is in g/m2; 1 g/m2 = 10 kg/ha
                yield_kg_ha = (extra_data.get('final_grain_weight') or 0) * 10
                return f"Congratulations you can harvest your crops today. Yield: {yield_kg_ha:.0f} kg/ha."
            
            return "Agricultural advisory message."
        except Exception as e:
            logger.error(f"Error generating SMS: {e}")
            return "Agricultural advisory message."

    def start_apsim_simulation(self, alert_id, sowing_date):
        """Start APSIM simulation for verified sowing"""
        try:
            sowing_date_str = sowing_date.strftime('%Y-%m-%d')
            logger.info(f"Starting APSIM simulation for alert {alert_id} on {sowing_date_str}")
            
            conn = self.get_db_connection()
            if conn:
                cursor = conn.cursor()
                cursor.execute("UPDATE sowing_alerts SET status = 'growing' WHERE id = ?", (alert_id,))
                conn.commit()
                conn.close()
            
            logger.info(f"APSIM simulation started for alert {alert_id}")
            
        except Exception as e:
            logger.error(f"Error starting APSIM simulation: {e}")
    
    def create_amended_alert(self, trigger, current_date, original_alert_id):
        """Create amended alert after re-analysis"""
        conn = self.get_db_connection()
        if not conn:
            return
            
        try:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO sowing_alerts
                (condition_detected_date, predicted_sowing_date, trigger_type,
                 rain_amount, rain_days, status, parent_alert_id, event_sim_date, stage, strategy)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                current_date.strftime('%Y-%m-%d'),
                trigger['sowing_date'].strftime('%Y-%m-%d'),
                trigger['pattern_name'],
                trigger['rain_amount'],
                trigger['rain_days'],
                'amended',
                original_alert_id,
                trigger.get('event_sim_date', current_date.strftime('%Y-%m-%d')),
                trigger.get('stage'),
                self.trigger_engine.strategy
            ))
            
            alert_id = cursor.lastrowid
            conn.commit()
            logger.info(f"Created amended alert {alert_id}")
            self.queue_sms(alert_id, 'amended_preparation', trigger)
        finally:
            conn.close()
    
    def start_phenology_monitoring(self, alert_id):
        """Start phenology monitoring"""
        try:
            alert = self.get_alert_details(alert_id)
            if alert and alert['actual_sowing_date']:
                sowing_date = datetime.strptime(alert['actual_sowing_date'], '%Y-%m-%d')
                first_check = sowing_date + timedelta(days=SIMULATION_CONFIG['phenology_check_interval'])
                
                conn = self.get_db_connection()
                if conn:
                    cursor = conn.cursor()
                    cursor.execute("""
                        INSERT INTO phenology_stages 
                        (sowing_alert_id, check_date, days_after_sowing)
                        VALUES (?, ?, ?)
                    """, (alert_id, first_check.strftime('%Y-%m-%d'), SIMULATION_CONFIG['phenology_check_interval']))
                    conn.commit()
                    conn.close()
                
                logger.info(f"Started phenology monitoring for alert {alert_id}")
                
        except Exception as e:
            logger.error(f"Error starting phenology monitoring: {e}")
    
    def check_phenology_updates(self, current_date):
        """Check for phenology updates due today"""
        conn = self.get_db_connection()
        if not conn:
            return
            
        try:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT ps.id, ps.sowing_alert_id, sa.actual_sowing_date 
                FROM phenology_stages ps
                JOIN sowing_alerts sa ON ps.sowing_alert_id = sa.id
                WHERE ps.check_date = ? AND ps.sms_sent = 0
                AND sa.status = 'growing'
            """, (current_date.strftime('%Y-%m-%d'),))
            
            for check in cursor.fetchall():
                self.run_phenology_check(check, current_date)
        finally:
            conn.close()
    
    def run_phenology_check(self, phenology_check, current_date):
        """Run phenology check"""
        try:
            check_id, alert_id, sowing_date = phenology_check
            
            if not sowing_date:
                return
            
            sowing_dt = datetime.strptime(sowing_date, '%Y-%m-%d')
            if isinstance(current_date, datetime):
                current_dt = current_date
            else:
                current_dt = datetime.combine(current_date, datetime.min.time())
            
            days_after_sowing = (current_dt - sowing_dt).days
            logger.info(f"Running phenology check for alert {alert_id}, Day {days_after_sowing}")
            
            result = self.apsim_manager.run_phenology_check(alert_id, sowing_date, current_date.strftime('%Y-%m-%d'))
            
            if result and result.get('phenology_data'):
                phenology_data = result['phenology_data']
                current_stage = phenology_data['stage']
                previous_stage = self.get_previous_stage(alert_id)
                
                if result['status'] == 'failed':
                    self.handle_crop_failure(alert_id, sowing_date, current_date, phenology_data)
                    return
                elif result['status'] == 'harvested':
                    self.handle_crop_harvest(alert_id, sowing_date, current_date, phenology_data)
                    return
                
                if current_stage != previous_stage:
                    self.update_phenology_stage(check_id, current_stage, phenology_data)
                    self.queue_sms(alert_id, 'phenology_update', phenology_data)
                    logger.info(f"Stage change: {previous_stage} -> {current_stage}")
                    
                    next_check = current_date + timedelta(days=SIMULATION_CONFIG['phenology_check_interval'])
                    self.schedule_next_phenology_check(alert_id, next_check)
                else:
                    logger.info(f"No stage change: {current_stage}")
                    next_check = current_date + timedelta(days=SIMULATION_CONFIG['phenology_check_interval'])
                    self.schedule_next_phenology_check(alert_id, next_check)
            else:
                # APSIM run failed: keep monitoring instead of leaving the crop stuck as 'growing'
                logger.error(f"Phenology check returned no data for alert {alert_id} on day {days_after_sowing}")
                if days_after_sowing >= SIMULATION_CONFIG['max_crop_days']:
                    self.release_field(alert_id, 'harvest_unknown')
                else:
                    next_check = current_date + timedelta(days=SIMULATION_CONFIG['phenology_check_interval'])
                    self.schedule_next_phenology_check(alert_id, next_check)

        except Exception as e:
            logger.error(f"Error in phenology check: {e}")
    
    def handle_crop_failure(self, alert_id, sowing_date, current_date, phenology_data):
        """Handle crop failure"""
        try:
            conn = self.get_db_connection()
            if conn:
                cursor = conn.cursor()
                cursor.execute("UPDATE sowing_alerts SET status = 'crop_failed' WHERE id = ?", (alert_id,))
                conn.commit()
                conn.close()

            self.queue_sms(alert_id, 'crop_failure', {
                'sowing_date': sowing_date,
                'failure_reason': phenology_data.get('failure_reason', 'Crop failure detected'),
                'final_grain_weight': phenology_data['grain_weight']
            })
            
            logger.info(f"Handled crop failure for alert {alert_id}")
            
        except Exception as e:
            logger.error(f"Error handling crop failure: {e}")
    
    def handle_crop_harvest(self, alert_id, sowing_date, current_date, phenology_data):
        """Handle crop harvest"""
        try:
            conn = self.get_db_connection()
            if conn:
                cursor = conn.cursor()
                cursor.execute("UPDATE sowing_alerts SET status = 'harvested' WHERE id = ?", (alert_id,))
                conn.commit()
                conn.close()

            self.queue_sms(alert_id, 'crop_harvest', {
                'sowing_date': sowing_date,
                'harvest_date': current_date.strftime('%Y-%m-%d'),
                'final_grain_weight': phenology_data['grain_weight'],
                'final_biomass': phenology_data['biomass']
            })
            
            logger.info(f"Handled crop harvest for alert {alert_id}")
            
        except Exception as e:
            logger.error(f"Error handling crop harvest: {e}")
    
    def check_crop_failures(self, current_date):
        """Check for crop failures and harvests needing SMS"""
        try:
            conn = self.get_db_connection()
            if not conn:
                return
                
            cursor = conn.cursor()
            
            cursor.execute("""
                SELECT cf.id, cf.alert_id, cf.failure_reason, sa.actual_sowing_date, cf.final_grain_weight
                FROM crop_failures cf
                JOIN sowing_alerts sa ON cf.alert_id = sa.id
                WHERE cf.sms_sent = 0
            """)
            
            for failure in cursor.fetchall():
                failure_id, alert_id, failure_reason, sowing_date, grain_weight = failure
                self.queue_sms(alert_id, 'crop_failure', {
                    'sowing_date': sowing_date,
                    'failure_reason': failure_reason,
                    'final_grain_weight': grain_weight
                })
                cursor.execute("UPDATE crop_failures SET sms_sent = 1 WHERE id = ?", (failure_id,))
                conn.commit()
                logger.info(f"Sent crop failure SMS for alert {alert_id}")
            
            cursor.execute("""
                SELECT ch.id, ch.alert_id, ch.harvest_date, sa.actual_sowing_date, 
                       ch.final_grain_weight, ch.final_biomass
                FROM crop_harvests ch
                JOIN sowing_alerts sa ON ch.alert_id = sa.id
                WHERE ch.sms_sent = 0
            """)
            
            for harvest in cursor.fetchall():
                harvest_id, alert_id, harvest_date, sowing_date, grain_weight, biomass = harvest
                self.queue_sms(alert_id, 'crop_harvest', {
                    'sowing_date': sowing_date,
                    'harvest_date': harvest_date,
                    'final_grain_weight': grain_weight,
                    'final_biomass': biomass
                })
                cursor.execute("UPDATE crop_harvests SET sms_sent = 1 WHERE id = ?", (harvest_id,))
                conn.commit()
                logger.info(f"Sent crop harvest SMS for alert {alert_id}")
                
            conn.close()
                
        except Exception as e:
            logger.error(f"Error checking crop failures: {e}")
    
    def get_previous_stage(self, alert_id):
        """Get previous phenology stage"""
        conn = self.get_db_connection()
        if not conn:
            return None
            
        try:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT detected_stage FROM phenology_stages 
                WHERE sowing_alert_id = ? AND sms_sent = 1 
                ORDER BY check_date DESC LIMIT 1
            """, (alert_id,))
            result = cursor.fetchone()
            return result[0] if result else None
        finally:
            conn.close()
    
    def update_phenology_stage(self, check_id, stage, phenology_data):
        """Update phenology stage"""
        conn = self.get_db_connection()
        if not conn:
            return
            
        try:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE phenology_stages 
                SET detected_stage = ?, grain_weight = ?, biomass = ?, sms_sent = 1 
                WHERE id = ?
            """, (stage, phenology_data.get('grain_weight', 0), phenology_data.get('biomass', 0), check_id))
            conn.commit()
            logger.info(f"Updated phenology stage to {stage}")
        finally:
            conn.close()
    
    def schedule_next_phenology_check(self, alert_id, next_date):
        """Schedule next phenology check"""
        conn = self.get_db_connection()
        if not conn:
            return
            
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT MAX(days_after_sowing) FROM phenology_stages WHERE sowing_alert_id = ?", (alert_id,))
            result = cursor.fetchone()
            next_days = (result[0] if result[0] else 0) + SIMULATION_CONFIG['phenology_check_interval']
            
            cursor.execute("""
                INSERT INTO phenology_stages 
                (sowing_alert_id, check_date, days_after_sowing)
                VALUES (?, ?, ?)
            """, (alert_id, next_date.strftime('%Y-%m-%d'), next_days))
            conn.commit()
        finally:
            conn.close()

    def process_daily_decisions(self, current_date):
        """Process daily decisions with memory queue processing"""
        logger.info(f"Processing decisions for {current_date}")
        
        try:
            # First, process any stuck SMS messages from memory queue
            self.process_memory_queue()
            
            # Check for sowing opportunities
            triggers = self.trigger_engine.check_sowing_conditions(current_date)
            self.process_new_triggers(triggers, current_date)
            
            # Check verifications due today
            self.check_verifications_due(current_date)
            
            # Check active simulations
            self.check_active_simulations(current_date)
            
            # Check for crop failures
            self.check_crop_failures(current_date)
            
            logger.info("Daily decision processing completed")
            
        except Exception as e:
            logger.error(f"Error in daily decisions: {e}")

    def release_field(self, alert_id, status):
        conn = self.get_db_connection()
        try:
            conn.execute("UPDATE sowing_alerts SET status = ? WHERE id = ?", (status, alert_id))
            conn.commit()
        finally:
            conn.close()

    def check_active_simulations(self, current_date):
        """Check active crop simulations"""
        try:
            conn = self.get_db_connection()
            if not conn:
                return
                
            cursor = conn.cursor()
            cursor.execute("SELECT id, actual_sowing_date FROM sowing_alerts WHERE status = 'growing'")
            
            for alert_id, sowing_date in cursor.fetchall():
                if sowing_date:
                    sowing_dt = datetime.strptime(sowing_date, '%Y-%m-%d').date()
                    days_after_sowing = (current_date - sowing_dt).days
                    
                    if days_after_sowing >= SIMULATION_CONFIG['max_crop_days']:
                        logger.warning(f"Alert {alert_id}: no harvest detected after {days_after_sowing} days, releasing field")
                        self.release_field(alert_id, 'harvest_unknown')

            conn.close()
            
        except Exception as e:
            logger.error(f"Error checking active simulations: {e}")