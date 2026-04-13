#!/usr/bin/env python3
"""
BOT ARCHITECT - Motor de Ejecucion de Maquina de Estados
Version: 2.1 (Corregido: Transaccionalidad y Cierre de DB)
Descripcion: Interpreta estados y acciones desde SQLite, ejecuta acciones en pantalla
"""

import sqlite3
import time
import pyautogui
import os
import sys
import random
from datetime import datetime

# ============================================================================
# CONFIGURACION
# ============================================================================
DB_NAME = "bot_architect.db"
UPLOAD_DIR = "uploads"
LOG_FILE = "bot_engine.log"
DB_TIMEOUT = 30.0  # Segundos de espera para obtener lock de DB

# ============================================================================
# LOGGING
# ============================================================================
class Logger:
    """Sistema de logging simple a consola y archivo."""
    
    @staticmethod
    def log(level, message):
        timestamp = datetime.now().strftime("%H:%M:%S")
        log_line = f"[{timestamp}] [{level}] {message}"
        print(log_line)
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(log_line + "\n")
        except Exception as e:
            print(f"[ERROR] No se pudo escribir en log: {e}")

# ============================================================================
# UTILIDADES DE BASE DE DATOS
# ============================================================================
def get_db_connection():
    """Obtiene conexión segura con timeout."""
    try:
        conn = sqlite3.connect(DB_NAME, timeout=DB_TIMEOUT)
        return conn
    except sqlite3.Error as e:
        Logger.log("CRITICAL", f"Error al conectar a DB: {e}")
        return None

def close_db(conn):
    """Cierra conexión de forma segura."""
    if conn:
        try:
            conn.close()
        except Exception as e:
            Logger.log("WARN", f"Error al cerrar DB: {e}")

# ============================================================================
# MOTOR DE ESTADOS
# ============================================================================
class StateMachineBot:
    """Motor FSM que ejecuta estados y acciones desde SQLite."""
    
    def __init__(self):
        self.last_activity = time.time()
        self.current_state = None
        self.state_history = []
        self.action_count = 0
        self.error_count = 0
        self.config = self._load_config()
        self._validate_config()
        Logger.log("INFO", "Motor de Estados inicializado")
        Logger.log("INFO", f"Configuracion cargada: {self.config}")
    
    def _load_config(self):
        """Carga configuracion global desde DB con cierre seguro."""
        conn = None
        config = {}
        try:
            conn = get_db_connection()
            if not conn:
                Logger.log("CRITICAL", "No se pudo cargar configuracion. DB inaccesible.")
                sys.exit(1)
            
            c = conn.cursor()
            c.execute("SELECT key, value FROM config")
            for key, value in c.fetchall():
                if key in ['global_confidence', 'idle_timeout', 'start_delay']:
                    try:
                        config[key] = float(value)
                    except ValueError:
                        config[key] = 0.0 if key != 'start_delay' else 5.0
                else:
                    config[key] = value
        except sqlite3.Error as e:
            Logger.log("ERROR", f"Error leyendo config: {e}")
        finally:
            close_db(conn)
        
        return config
    
    def _validate_config(self):
        """Valida valores criticos de configuracion."""
        if self.config.get('global_confidence', 0.85) < 0.5:
            Logger.log("WARN", "Confidence muy bajo (< 0.5), ajustando a 0.5")
            self.config['global_confidence'] = 0.5
        if self.config.get('idle_timeout', 120) < 30:
            Logger.log("WARN", "Idle timeout muy bajo (< 30s), ajustando a 30")
            self.config['idle_timeout'] = 30
    
    def _get_state_id(self, state_name):
        """Obtiene ID de estado por nombre con cierre seguro."""
        conn = None
        try:
            conn = get_db_connection()
            if not conn:
                return None
            c = conn.cursor()
            c.execute("SELECT id FROM states WHERE name=?", (state_name,))
            res = c.fetchone()
            return res[0] if res else None
        except sqlite3.Error as e:
            Logger.log("ERROR", f"Error buscando estado {state_name}: {e}")
            return None
        finally:
            close_db(conn)
   
    def _get_state_actions(self, state_name):
        """Obtiene todas las acciones de un estado ordenadas con cierre seguro."""
        state_id = self._get_state_id(state_name)
        if not state_id:
            Logger.log("ERROR", f"Estado '{state_name}' no encontrado en DB")
            return None
        
        conn = None
        actions = []
        try:
            conn = get_db_connection()
            if not conn:
                return None
            
            c = conn.cursor()
            c.execute("""
                SELECT id, action_type, target_image_path, wait_time, next_state, alt_state, confidence, retry_count, condition_flag, step_order
                FROM actions 
                WHERE state_id = ?
                ORDER BY step_order ASC
            """, (state_id,))
            
            rows = c.fetchall()
            for row in rows:
                actions.append({
                    'id': row[0],
                    'type': row[1],
                    'target': row[2],
                    'wait': row[3],
                    'next': row[4],
                    'alt': row[5],
                    'conf': row[6],
                    'retry': row[7],
                    'cond': row[8],
                    'order': row[9]
                })
            return actions
        except sqlite3.Error as e:
            Logger.log("ERROR", f"Error leyendo acciones para {state_name}: {e}")
            return None
        finally:
            close_db(conn)
    
    def _locate_image(self, filename, confidence):
        """Busca imagen en pantalla usando pyautogui."""
        # Construir ruta completa
        full_path = os.path.join(UPLOAD_DIR, filename)
        
        if not os.path.exists(full_path):
            Logger.log("WARN", f"Imagen no existe en disco: {full_path}")
            return None
        
        try:
            region = pyautogui.locateOnScreen(
                full_path,
                confidence=confidence,
                grayscale=True
            )
            return region
        except Exception as e:
            Logger.log("ERROR", f"Error buscando imagen {filename}: {e}")
            return None
    
    def _click_at(self, region):
        """Ejecuta clic en region especificada."""
        try:
            x, y, w, h = region
            center_x = x + w // 2
            center_y = y + h // 2
            
            # Movimiento con variacion aleatoria para simular humano
            offset_x = 0 
            offset_y = 0 
            
            pyautogui.click(center_x + offset_x, center_y + offset_y)
            self.last_activity = time.time()
            self.action_count += 1
        except Exception as e:
            Logger.log("ERROR", f"Error ejecutando clic: {e}")
            raise
    
    def _wait(self, seconds):
        """Espera tiempo especificado."""
        if seconds <= 0:
            return
        Logger.log("INFO", f"Esperando {seconds}s")
        time.sleep(seconds)
    
    def _check_idle(self):
        """Verifica timeout de inactividad."""
        elapsed = time.time() - self.last_activity
        if elapsed > self.config['idle_timeout']:
            Logger.log("CRITICAL", f"Inactividad detectada: {elapsed:.1f}s > {self.config['idle_timeout']}s")
            Logger.log("CRITICAL", "Deteniendo bot por seguridad")
            sys.exit(1)
    
    def _execute_action(self, action):
        """Ejecuta una accion individual. Retorna (success, next_state)."""
        action_type = action['type']
        target = action['target']
        wait_time = float(action['wait']) if action['wait'] else 0.0
        next_state = action['next']
        confidence = float(action['conf']) if action['conf'] else self.config['global_confidence']
        
        # Verificar idle antes de cada accion
        self._check_idle()
        
        if action_type == 'LOOKUP':
            Logger.log("INFO", f"LOOKUP: {target} (conf: {confidence})")
            region = self._locate_image(target, confidence)
            if region:
                Logger.log("SUCCESS", f"Encontrado: {target}")
                if wait_time > 0:
                    self._wait(wait_time)
                return True, None
            else:
                Logger.log("FAIL", f"No encontrado: {target}")
                return False, None
        
        elif action_type == 'CLICK':
            Logger.log("INFO", f"CLICK: {target} (conf: {confidence})")
            region = self._locate_image(target, confidence)
            if region:
                self._click_at(region)
                Logger.log("SUCCESS", f"Clic ejecutado: {target}")
                if wait_time > 0:
                    self._wait(wait_time)
                return True, None
            else:
                Logger.log("FAIL", f"No encontrado para click: {target}")
                return False, None
        
        elif action_type == 'WAIT':
            Logger.log("INFO", f"WAIT: {wait_time}s")
            self._wait(wait_time)
            return True, None
        
        elif action_type == 'JUMP_STATE':
            if next_state:
                Logger.log("INFO", f"JUMP_STATE: {next_state}")
                return True, next_state
            else:
                Logger.log("WARN", "JUMP_STATE sin estado destino especificado")
                return True, None
        
        else:
            Logger.log("ERROR", f"Tipo de accion desconocido: {action_type}")
            return False, None

    def _execute_action_with_retry(self, action):
        """
        Ejecuta acción con sistema de reintentos y bifurcación.
        Retorna: (success, next_state)
        """
        action_type = action['type']
        target = action['target']
        wait_time = float(action['wait']) if action['wait'] else 0.0
        next_state = action['next']
        alt_state = action.get('alt', None)  # Estado alternativo para bifurcación
        confidence = float(action['conf']) if action['conf'] else self.config['global_confidence']
        retry_count = int(action.get('retry', 3))
        condition_flag = int(action.get('cond', 0))
        
        # Verificar idle antes de cada intento
        self._check_idle()
        
        # Intentar acción hasta retry_count veces
        for attempt in range(retry_count):
            Logger.log("INFO", f"[Intento {attempt + 1}/{retry_count}] {action_type}: {target}")
            
            if action_type == 'LOOKUP':
                region = self._locate_image(target, confidence)
                if region:
                    Logger.log("SUCCESS", f"Encontrado en intento {attempt + 1}: {target}")
                    if wait_time > 0:
                        self._wait(wait_time)
                    return True, None
                else:
                    Logger.log("FAIL", f"No encontrado en intento {attempt + 1}: {target}")
                    if attempt < retry_count - 1:
                        self._wait(1.0)  # Pequeña pausa entre intentos
                    continue
            
            elif action_type == 'CLICK':
                region = self._locate_image(target, confidence)
                if region:
                    self._click_at(region)
                    Logger.log("SUCCESS", f"Clic ejecutado en intento {attempt + 1}: {target}")
                    if wait_time > 0:
                        self._wait(wait_time)
                    return True, None
                else:
                    Logger.log("FAIL", f"No encontrado para click en intento {attempt + 1}: {target}")
                    if attempt < retry_count - 1:
                        self._wait(1.0)
                    continue
            
            elif action_type == 'WAIT':
                self._wait(wait_time)
                return True, None
            
            elif action_type == 'JUMP_STATE':
                if next_state:
                    return True, next_state
                return True, None
        
        # Si llegamos aquí, se agotaron los intentos
        Logger.log("WARN", f"Se agotaron {retry_count} intentos para: {target}")
        
        # Evaluar bifurcación booleana
        if condition_flag == 1 and alt_state:
            Logger.log("INFO", f"BIFURCACIÓN: Activando estado alternativo '{alt_state}'")
            return True, alt_state
        
        # Si no hay bifurcación, retornar False para que el estado se reinicie
        return False, None
    
    def run_state(self, state_name):
        """
        Ejecuta un estado completo.
        Retorna: (success, next_state_or_None)
        """
        Logger.log("INFO", "=" * 50)
        Logger.log("INFO", f">>> ENTRANDO AL ESTADO: {state_name} <<<")
        Logger.log("INFO", "=" * 50)
        
        self.current_state = state_name
        self.state_history.append({
            'state': state_name,
            'timestamp': datetime.now().isoformat(),
            'actions_executed': 0
        })
        
        actions = self._get_state_actions(state_name)
        if not actions:
            Logger.log("ERROR", f"No hay acciones definidas para estado: {state_name}")
            return False, None
        
        if len(actions) == 0:
            Logger.log("WARN", f"Estado {state_name} tiene 0 acciones")
            return True, None
        
        Logger.log("INFO", f"Total acciones a ejecutar: {len(actions)}")
        
        for idx, action in enumerate(actions):
            Logger.log("INFO", f"[{idx + 1}/{len(actions)}] Ejecutando: {action['type']}")
            
            try:
                success, next_state = self._execute_action_with_retry(action)  # ← DESPUÉS
                
                if not success:
                    self.error_count += 1
                    Logger.log("ERROR", f"Fallo en accion {idx + 1}: {action['type']}")
                    return False, None
                
                # Si hay next_state, transicionar inmediatamente
                if next_state:
                    Logger.log("INFO", f"Transicion a estado: {next_state}")
                    return True, next_state
                
                # Actualizar contador de acciones del estado actual
                if self.state_history:
                    self.state_history[-1]['actions_executed'] += 1
            except Exception as e:
                Logger.log("ERROR", f"Excepcion en accion {idx + 1}: {e}")
                self.error_count += 1
                return False, None

        return True, None
    
    def run_loop(self):
        """Bucle principal de ejecucion del bot."""
        Logger.log("INFO", "-" * 50)
        Logger.log("INFO", "--- INICIANDO MOTOR DE ESTADOS v2.1 ---")
        Logger.log("INFO", "-" * 50)
        
        # Espera inicial
        start_delay = self.config.get('start_delay', 5)
        Logger.log("INFO", f"Esperando {start_delay}s antes de iniciar...")
        time.sleep(start_delay)
        
        # Estado inicial
        initial_state = "Town"
        Logger.log("INFO", f"Estado inicial: {initial_state}")
        
        current_state = initial_state
        consecutive_errors = 0
        max_consecutive_errors = 3
        
        while True:
            try:
                # Ejecutar estado actual
                success, next_state = self.run_state(current_state)
                
                if success:
                    consecutive_errors = 0
                    
                    if next_state:
                        # Transicion explicita a otro estado
                        current_state = next_state
                    else:
                        # Estado completado sin transicion, reintentar o esperar
                        Logger.log("INFO", f"Estado {current_state} completado sin transicion")
                        Logger.log("INFO", "Reintentando estado en 2 segundos...")
                        time.sleep(2)
                
                else:
                    # Fallo en el estado
                    consecutive_errors += 1
                    Logger.log("ERROR", f"Errores consecutivos: {consecutive_errors}/{max_consecutive_errors}")
                    
                    if consecutive_errors >= max_consecutive_errors:
                        Logger.log("CRITICAL", "Maximo de errores consecutivos alcanzado")
                        Logger.log("CRITICAL", "Deteniendo bot por seguridad")
                        break
                    
                    # Esperar antes de reintentar
                    wait_time = consecutive_errors * 3
                    Logger.log("INFO", f"Reintentando en {wait_time}s...")
                    time.sleep(wait_time)
            
            except KeyboardInterrupt:
                Logger.log("INFO", "Interrupcion manual recibida (Ctrl+C)")
                break
            
            except Exception as e:
                Logger.log("ERROR", f"Excepcion no manejada en bucle: {e}")
                import traceback
                traceback.print_exc()
                consecutive_errors += 1
                if consecutive_errors >= max_consecutive_errors:
                    break
                time.sleep(5)
        
        # Finalizacion
        Logger.log("INFO", "-" * 50)
        Logger.log("INFO", "--- BOT DETENIDO ---")
        Logger.log("INFO", f"Total acciones ejecutadas: {self.action_count}")
        Logger.log("INFO", f"Total errores: {self.error_count}")
        Logger.log("INFO", f"Historial de estados: {len(self.state_history)} entradas")
        Logger.log("INFO", "-" * 50)

# ============================================================================
# INICIALIZACION
# ============================================================================
if __name__ == "__main__":
    Logger.log("INFO", "Iniciando bot_engine.py")
    
    bot = StateMachineBot()
    
    try:
        bot.run_loop()
    except KeyboardInterrupt:
        Logger.log("INFO", "Detenido por usuario")
    except Exception as e:
        Logger.log("CRITICAL", f"Error fatal: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
    finally:
        Logger.log("INFO", "Proceso finalizado")
