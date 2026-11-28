#!/usr/bin/env python3
"""
BOT ARCHITECT - Motor de Ejecucion de Maquina de Estados
Version: 2.5
"""

import sqlite3
import time
import pyautogui
import os
import sys
import random
from datetime import datetime

# PATCH CAPTURA: pyscreeze busca gnome-screenshot/scrot y no existen en SteamOS.
# Usamos Pillow directo (ImageGrab sobre X11/XCB).
import pyscreeze
from PIL import ImageGrab

_grab_orig = ImageGrab.grab

def _grab_todas_pantallas(**kwargs):
    kwargs["all_screens"] = True
    return _grab_orig(**kwargs)

ImageGrab.grab = _grab_todas_pantallas

def _grab_screenshot(*args, **kwargs):
    region = kwargs.get("region")
    if region:
        left, top, w, h = region
        return ImageGrab.grab(bbox=(left, top, left + w, top + h))
    return ImageGrab.grab()

pyscreeze.screenshot = _grab_screenshot

# ============================================================================
# CONFIGURACION
# ============================================================================
DB_NAME = "bot_architect.db"
if len(sys.argv) > 1 and os.path.exists(sys.argv[1]):
    DB_NAME = sys.argv[1]
elif os.path.exists("active_db.txt"):
    try:
        with open("active_db.txt", "r") as f:
            _saved = f.read().strip()
        if _saved and os.path.exists(_saved):
            DB_NAME = _saved
    except Exception:
        pass
UPLOAD_DIR = "uploads"
LOG_FILE = "bot_engine.log"
DB_TIMEOUT = 30.0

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

def rotate_log(max_bytes=1024*1024, keep_lines=5000):
    """Recorta el log a las ultimas lineas si excede 1 MB."""
    try:
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > max_bytes:
            with open(LOG_FILE, "r", encoding="utf-8", errors="ignore") as f:
                lines = f.readlines()
            with open(LOG_FILE, "w", encoding="utf-8") as f:
                f.writelines(lines[-keep_lines:])
    except Exception:
        pass

# ============================================================================
# UTILIDADES DE BASE DE DATOS
# ============================================================================
def get_db_connection():
    """Obtiene conexion segura con timeout."""
    try:
        conn = sqlite3.connect(DB_NAME, timeout=DB_TIMEOUT)
        return conn
    except sqlite3.Error as e:
        Logger.log("CRITICAL", f"Error al conectar a DB: {e}")
        return None

def close_db(conn):
    """Cierra conexion de forma segura."""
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
                if key in ['global_confidence', 'idle_timeout', 'start_delay', 'delta_percent']:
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

    def _refresh_config(self):
        """Hot-reload de config desde DB en cada iteracion del bucle."""
        self.config = self._load_config()
        self._validate_config()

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
                SELECT id, action_type, target_image_path, wait_time, next_state, alt_state, confidence, retry_count, step_order, text_value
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
                    'order': row[8],
                    'text': row[9]
                })
            return actions
        except sqlite3.Error as e:
            Logger.log("ERROR", f"Error leyendo acciones para {state_name}: {e}")
            return None
        finally:
            close_db(conn)

    def _locate_image(self, filename, confidence):
        """Busca imagen en pantalla usando pyautogui."""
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

            pyautogui.click(center_x, center_y)
            self.last_activity = time.time()
            self.action_count += 1
        except Exception as e:
            Logger.log("ERROR", f"Error ejecutando clic: {e}")
            raise

    def _wait(self, seconds):
        """Espera tiempo base con delta dinamico +/- delta_percent %."""
        if seconds <= 0:
            return
        delta = float(self.config.get('delta_percent', 0) or 0)
        if delta > 0:
            factor = 1.0 + random.uniform(-delta, delta) / 100.0
            seconds = round(seconds * factor, 3)
        Logger.log("INFO", f"Esperando {seconds}s")
        time.sleep(seconds)

    def _check_idle(self):
        """Verifica timeout de inactividad."""
        elapsed = time.time() - self.last_activity
        if elapsed > self.config['idle_timeout']:
            Logger.log("CRITICAL", f"Inactividad detectada: {elapsed:.1f}s > {self.config['idle_timeout']}s")
            Logger.log("CRITICAL", "Deteniendo bot por seguridad")
            sys.exit(1)

    def _execute_action_with_retry(self, action):
        """
        Ejecuta una accion con reintentos.
        Semantica:
        - Exito + next_state definido -> transicion (en JUMP_STATE o tras LOOKUP/CLICK).
        - Fallo tras agotar reintentos + alt_state definido -> transicion al estado
          de CONTROL/RECONCILIACION.
        - Fallo sin alt_state -> (False, None): el estado se reinicia desde el paso 1.
        Retorna: (success, next_state)
        """
        action_type = action['type']
        target = action['target']
        wait_time = float(action['wait']) if action['wait'] else 0.0
        next_state = action['next']
        alt_state = action.get('alt', None)
        confidence = float(action['conf']) if action['conf'] else self.config['global_confidence']
        retry_count = int(action.get('retry', 3))
        text_value = action.get('text', '') or ''

        self._check_idle()

        for attempt in range(retry_count):
            Logger.log("INFO", f"[Intento {attempt + 1}/{retry_count}] {action_type}: {target}")

            if action_type == 'LOOKUP':
                region = self._locate_image(target, confidence)
                if region:
                    Logger.log("SUCCESS", f"Encontrado en intento {attempt + 1}: {target}")
                    if wait_time > 0:
                        self._wait(wait_time)
                    return True, (next_state or None)
                Logger.log("FAIL", f"No encontrado en intento {attempt + 1}: {target}")

            elif action_type == 'CLICK':
                region = self._locate_image(target, confidence)
                if region:
                    self._click_at(region)
                    Logger.log("SUCCESS", f"Clic ejecutado en intento {attempt + 1}: {target}")
                    if wait_time > 0:
                        self._wait(wait_time)
                    return True, (next_state or None)
                Logger.log("FAIL", f"No encontrado para click en intento {attempt + 1}: {target}")

            elif action_type in ('DBLCLICK', 'TRIPLECLICK'):
                region = self._locate_image(target, confidence)
                if region:
                    x, y, w, h = region
                    if action_type == 'DBLCLICK':
                        pyautogui.doubleClick(x + w // 2, y + h // 2)
                    else:
                        pyautogui.tripleClick(x + w // 2, y + h // 2)
                    self.last_activity = time.time()
                    self.action_count += 1
                    Logger.log("SUCCESS", f"{action_type} en '{target}'")
                    if wait_time > 0:
                        self._wait(wait_time)
                    return True, (next_state or None)
                Logger.log("FAIL", f"No encontrado en intento {attempt + 1}: {target}")

            elif action_type == 'WAIT':
                self._wait(wait_time)
                return True, None

            elif action_type == 'JUMP_STATE':
                if next_state:
                    return True, next_state
                return True, None

            elif action_type == 'TYPE_TEXT':
                if not text_value:
                    Logger.log("FAIL", "TYPE_TEXT sin texto definido")
                    return False, None
                pyautogui.typewrite(text_value, interval=0.05)
                self.last_activity = time.time()
                self.action_count += 1
                Logger.log("SUCCESS", f"Texto escrito: '{text_value}'")
                if wait_time > 0:
                    self._wait(wait_time)
                return True, (next_state or None)

            elif action_type == 'BACKSPACE':
                try:
                    n = int(text_value)
                except ValueError:
                    Logger.log("FAIL", "BACKSPACE requiere la cantidad en Texto/Cant.")
                    return False, None
                if n > 0:
                    pyautogui.press('backspace', presses=n)
                    self.last_activity = time.time()
                    self.action_count += 1
                    Logger.log("SUCCESS", f"{n} caracteres borrados")
                if wait_time > 0:
                    self._wait(wait_time)
                return True, (next_state or None)

            else:
                Logger.log("ERROR", f"Tipo de accion desconocido: {action_type}")
                return False, None

            if attempt < retry_count - 1:
                self._wait(1.0)

        # Reintentos agotados
        Logger.log("WARN", f"Se agotaron {retry_count} intentos para: {target}")

        # Bifurcacion implicita: alt definido = estado de control; vacio = reinicio del flujo
        if alt_state:
            Logger.log("INFO", f"CONTROL: saltando a estado de reconciliacion '{alt_state}'")
            return True, alt_state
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

        Logger.log("INFO", f"Total acciones a ejecutar: {len(actions)}")

        for idx, action in enumerate(actions):
            Logger.log("INFO", f"[{idx + 1}/{len(actions)}] Ejecutando: {action['type']}")

            try:
                success, next_state = self._execute_action_with_retry(action)

                if not success:
                    self.error_count += 1
                    Logger.log("ERROR", f"Fallo en accion {idx + 1}: {action['type']}")
                    return False, None

                if next_state:
                    Logger.log("INFO", f"Transicion a estado: {next_state}")
                    return True, next_state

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
        Logger.log("INFO", "--- INICIANDO MOTOR DE ESTADOS v2.5 ---")
        Logger.log("INFO", "-" * 50)

        start_delay = self.config.get('start_delay', 5)
        Logger.log("INFO", f"Esperando {start_delay}s antes de iniciar...")
        time.sleep(start_delay)

        initial_state = str(self.config.get('start_state') or 'Town').strip() or 'Town'
        Logger.log("INFO", f"Estado inicial: {initial_state}")

        current_state = initial_state
        consecutive_errors = 0
        max_consecutive_errors = 3

        while True:
            try:
                # Rotacion periodica del log (sesiones largas)
                rotate_log()

                # Hot-reload de config (delta, confidence, on_fail, etc.)
                self._refresh_config()

                success, next_state = self.run_state(current_state)

                if success:
                    consecutive_errors = 0

                    if next_state:
                        current_state = next_state
                    else:
                        Logger.log("INFO", f"Estado {current_state} completado sin transicion")
                        Logger.log("INFO", "Reiniciando flujo en 2 segundos...")
                        time.sleep(2)

                else:
                    consecutive_errors += 1
                    Logger.log("ERROR", f"Errores consecutivos: {consecutive_errors}/{max_consecutive_errors}")

                    if consecutive_errors >= max_consecutive_errors:
                        on_fail = str(self.config.get('on_fail', 'stop')).strip().lower()
                        if on_fail == 'retry':
                            Logger.log("WARN", "on_fail=retry: reiniciando estado actual")
                            consecutive_errors = 0
                            time.sleep(3)
                        else:
                            Logger.log("CRITICAL", "Maximo de errores consecutivos alcanzado")
                            Logger.log("CRITICAL", "Deteniendo bot por seguridad")
                            break
                    else:
                        wait_time = consecutive_errors * 3
                        Logger.log("INFO", f"Reintentando flujo desde el inicio en {wait_time}s...")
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
    rotate_log()
    Logger.log("INFO", f"Iniciando engine (DB: {DB_NAME})")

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
