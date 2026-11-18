#!/usr/bin/env python3

import http.server
import socketserver
import sqlite3
import json
import time
import os
import sys
import subprocess
import urllib.parse
from datetime import datetime

# ============================================================================
# CONFIGURACION
# ============================================================================
PORT = 8000
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ENGINE_ERR_LOG = "engine_stderr.log"
DB_NAME = "bot_architect.db"
ACTIVE_DB_FILE = "active_db.txt"
ENGINE_LOG = "bot_engine.log"
UPLOAD_DIR = "uploads"
TEMPLATES_DIR = "templates"

# DB DINAMICA: nombre de archivo activo, persistido en active_db.txt
ACTIVE_DB = DB_NAME
ENGINE_PROC = None

os.makedirs(UPLOAD_DIR, exist_ok=True)
if not os.access(UPLOAD_DIR, os.R_OK | os.W_OK):
    print(f"[ERROR] Sin permisos de lectura/escritura en {UPLOAD_DIR}")
    print(f"[ERROR] Ejecuta: chmod 755 {UPLOAD_DIR}")
    sys.exit(1)

print(f"[INFO] Permisos verificados en {UPLOAD_DIR}")

# ============================================================================
# BASE DE DATOS - GESTION DE CONEXIONES SEGURA
# ============================================================================
def init_db():
    """Inicializa la base de datos activa con tablas y valores por defecto."""
    conn = sqlite3.connect(ACTIVE_DB, timeout=30.0)
    c = conn.cursor()

    c.execute('''CREATE TABLE IF NOT EXISTS states (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE NOT NULL,
        description TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS actions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        state_id INTEGER NOT NULL,
        step_order INTEGER NOT NULL,
        action_type TEXT NOT NULL,
        target_image_path TEXT,
        wait_time REAL DEFAULT 0.0,
        next_state TEXT,
        alt_state TEXT,
        confidence REAL DEFAULT 0.8,
        retry_count INTEGER DEFAULT 3,
        condition_flag INTEGER DEFAULT 0,
        FOREIGN KEY(state_id) REFERENCES states(id) ON DELETE CASCADE
    )''')
    # Migracion idempotente: campo de texto para TYPE_TEXT / cantidad para BACKSPACE
    c.execute("PRAGMA table_info(actions)")
    if 'text_value' not in [r[1] for r in c.fetchall()]:
        c.execute("ALTER TABLE actions ADD COLUMN text_value TEXT")

    c.execute('''CREATE TABLE IF NOT EXISTS images (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        filename TEXT UNIQUE NOT NULL,
        type TEXT,
        uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS config (
        key TEXT PRIMARY KEY,
        value TEXT
    )''')

    defaults = [
        ('global_confidence', '0.85'),
        ('idle_timeout', '120'),
        ('start_delay', '5'),
        ('delta_percent', '5'),
        ('start_state', 'Town'),
        ('on_fail', 'stop')
    ]
    c.executemany("INSERT OR IGNORE INTO config (key, value) VALUES (?, ?)", defaults)

    conn.commit()
    conn.close()

def get_db():
    """Retorna conexión a la DB activa con timeout de lock de 30 segundos."""
    conn = sqlite3.connect(ACTIVE_DB, timeout=30.0)
    return conn

def close_db(conn):
    """Cierra conexión de forma segura."""
    if conn:
        try:
            conn.close()
        except:
            pass

def list_dbs():
    """Lista archivos SQLite seleccionables en el directorio de trabajo."""
    valid_ext = ('.db', '.sqlite', '.sql')
    return sorted(
        f for f in os.listdir('.')
        if f.endswith(valid_ext) and os.path.isfile(f)
    )

def read_saved_db():
    """Lee la DB guardada en active_db.txt. None si no existe o es inválida."""
    try:
        with open(ACTIVE_DB_FILE, 'r') as f:
            name = f.read().strip()
        if name and os.path.exists(name):
            return name
    except FileNotFoundError:
        pass
    except Exception:
        pass
    return None

def write_saved_db(name):
    """Persiste la DB activa en active_db.txt (archivo de texto plano)."""
    try:
        with open(ACTIVE_DB_FILE, 'w') as f:
            f.write(name)
    except Exception as e:
        print(f"[WARN] No se pudo escribir {ACTIVE_DB_FILE}: {e}")

def get_log_incremental(offset=None, tail_lines=200):
    """Lectura incremental del log del engine por byte offset.
    - offset=None: devuelve las ultimas tail_lines lineas y el offset de fin.
    - offset valido: devuelve solo los bytes nuevos desde ese offset.
    - offset invalido o mayor al tamano actual (rotacion/truncado):
      reinicia desde cero devolviendo la cola. (nuevo_texto, offset_final)"""
    try:
        size = os.path.getsize(ENGINE_LOG)
    except (FileNotFoundError, OSError):
        return '', 0

    try:
        with open(ENGINE_LOG, 'r', encoding='utf-8', errors='ignore') as f:
            if offset is not None and offset <= size:
                f.seek(offset)
                chunk = f.read(size - offset)
                return chunk, size

            # Primera carga, o el archivo se recorto (rotacion): devolver cola
            f.seek(0)
            lines = f.readlines()
            tail = ''.join(lines[-tail_lines:])
            return tail, size
    except Exception:
        return '', size

# ============================================================================
# MANEJADOR HTTP - API REST
# ============================================================================
class BotHandler(http.server.BaseHTTPRequestHandler):
    """Manejador HTTP para API REST y servicio de archivos estaticos."""

    def select_db(self, name):
        """Cambia la DB activa y persiste la selección. True si exitoso."""
        global ACTIVE_DB
        safe = os.path.basename(str(name))
        if not safe.endswith(('.db', '.sqlite', '.sql')):
            return False
        if not os.path.exists(safe):
            return False
        ACTIVE_DB = safe
        init_db()
        write_saved_db(safe)
        print(f"[INFO] DB activa cambiada a: {ACTIVE_DB}")
        return True

    def engine_start(self):
        """Lanza engine.py como subprocess con la DB activa. (status, msg)
        Usa sys.executable: el mismo Python que corre este server (venv del usuario)."""
        global ENGINE_PROC
        if ENGINE_PROC and ENGINE_PROC.poll() is None:
            return "ok", "Engine ya esta corriendo"

        engine_script = os.path.join(BASE_DIR, "engine.py")
        if not os.path.exists(engine_script):
            return "FAIL", "No se encontro engine.py junto a server.py"

        try:
            err = open(os.path.join(BASE_DIR, ENGINE_ERR_LOG), 'ab')
            ENGINE_PROC = subprocess.Popen(
                [sys.executable, engine_script, ACTIVE_DB],
                stdout=err, stderr=err,
                cwd=BASE_DIR
            )
            # Detectar crash inmediato (imports, sintaxis) en vez de fallar en silencio
            time.sleep(0.5)
            if ENGINE_PROC.poll() is not None:
                return "FAIL", f"El engine murio al iniciar. Ver {ENGINE_ERR_LOG}"
            return "ok", f"Engine iniciado (DB: {ACTIVE_DB})"
        except Exception as e:
            return "FAIL", f"No se pudo iniciar: {e}"

    def engine_stop(self):
        """Detiene el engine con terminate (y kill si no responde). (status, msg)"""
        global ENGINE_PROC
        if ENGINE_PROC and ENGINE_PROC.poll() is None:
            ENGINE_PROC.terminate()
            try:
                ENGINE_PROC.wait(timeout=5)
            except Exception:
                ENGINE_PROC.kill()
            return "ok", "Engine detenido"
        return "ok", "Engine no estaba corriendo"

    def engine_running(self):
        return ENGINE_PROC is not None and ENGINE_PROC.poll() is None

    def delete_image(self, filename):
        """Elimina archivo físico y registro en DB."""
        conn = None
        try:
            conn = get_db()
            c = conn.cursor()

            filepath = os.path.join(UPLOAD_DIR, filename)
            if os.path.exists(filepath):
                os.remove(filepath)

            c.execute("DELETE FROM images WHERE filename=?", (filename,))
            conn.commit()
            return True
        except Exception as e:
            print(f"Error deleting image: {e}")
            return False
        finally:
            close_db(conn)

    def do_GET(self):
        """Maneja solicitudes GET para APIs y archivos."""
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if path == '/api/states':
            self.send_json(self.get_states())

        elif path.startswith('/api/actions/'):
            state_id = int(path.split('/')[-1])
            self.send_json(self.get_actions(state_id))

        elif path == '/api/images':
            self.send_json(self.get_images())

        elif path == '/api/dbs':
            self.send_json({"active": ACTIVE_DB, "dbs": list_dbs()})

        elif path == '/api/engine/status':
            self.send_json({"running": self.engine_running()})

        elif path == '/api/log':
            offset_raw = query.get('offset', [None])[0]
            offset = None
            if offset_raw is not None:
                try:
                    offset = int(offset_raw)
                except ValueError:
                    offset = None
            chunk, new_offset = get_log_incremental(offset)
            self.send_json({"log": chunk, "offset": new_offset})

        elif path.startswith('/uploads/'):
            filename = path.replace('/uploads/', '')
            filepath = os.path.join(UPLOAD_DIR, filename)
            if os.path.exists(filepath):
                self.serve_file_local(filepath)
            else:
                self.send_error(404, "Imagen no encontrada")

        elif path == '/api/config':
            self.send_json(self.get_config())

        elif path.startswith('/api/state/'):
            state_id = int(path.split('/')[-1])
            self.send_json(self.get_state_by_id(state_id))

        elif path == '/' or path == '/index.html':
            self.serve_file('index.html', 'text/html')

        elif path == '/flow_editor.html':
            self.serve_file('flow_editor.html', 'text/html')

        elif path == '/config.html':
            self.serve_file('config.html', 'text/html')

        elif path == '/style.css':
            self.serve_file('style.css', 'text/css')

        elif path == '/app.js':
            self.serve_file('app.js', 'application/javascript')

        else:
            self.send_error(404, "URI no encontrada")

    def do_POST(self):
        """Maneja solicitudes POST para operaciones de escritura."""

        try:
            length = int(self.headers.get('Content-Length', 0))
            raw_data = self.rfile.read(length)
            data_str = raw_data.decode('utf-8')

            print(f"[POST DEBUG] Ruta: {self.path}")
            print(f"[POST DEBUG] Longitud bytes: {length}")
            print(f"[POST DEBUG] Raw Data: {data_str[:200]}...")

            if not data_str or data_str.strip() == '':
                payload = {}
            else:
                try:
                    payload = json.loads(data_str)
                except json.JSONDecodeError as e:
                    print(f"[POST DEBUG] ERROR JSON: {e}")
                    self.send_error(400, f"JSON inválido: {e}")
                    return

        except Exception as e:
            print(f"[POST DEBUG] ERROR CRÍTICO al leer POST: {e}")
            self.send_error(500, "Error interno al leer datos")
            return

        parsed_path = urllib.parse.urlparse(self.path)
        clean_path = parsed_path.path
        print(f"[POST DEBUG] Ruta normalizada: {clean_path}")

        status = "FAIL"
        msg = "Endpoint no soportado"

        try:
            if clean_path == '/api/save_state':
                name = payload.get('name', '')
                desc = payload.get('desc', '')
                if self.save_state(name, desc):
                    status = "ok"
                    msg = "Estado guardado"
                else:
                    msg = "Error al guardar (posible duplicado)"

            elif clean_path == '/api/save_actions':
                state_id = payload.get('state_id', 0)
                actions = payload.get('actions', [])
                if self.save_actions(state_id, actions):
                    status = "ok"
                    msg = "Acciones guardadas"
                else:
                    msg = "Error al guardar acciones"

            elif clean_path == '/api/update_config':
                key = payload.get('key', '')
                value = payload.get('value', '')
                if self.update_config(key, value):
                    status = "ok"
                    msg = "Config actualizada"
                else:
                    msg = "Error al actualizar config"

            elif clean_path == '/api/register_image':
                filename = payload.get('filename', '')
                img_type = payload.get('type', '')
                if self.register_image(filename, img_type):
                    status = "ok"
                    msg = "Imagen registrada"
                else:
                    msg = "Error al registrar imagen"

            elif clean_path == '/api/select_db':
                db_name = payload.get('db', '')
                if self.select_db(db_name):
                    status = "ok"
                    msg = f"DB activa: {ACTIVE_DB}"
                else:
                    msg = "Archivo de DB no valido o no existe"

            elif clean_path == '/api/delete_state':
                state_id = payload.get('state_id', 0)
                self.delete_state(state_id)
                status = "ok"
                msg = "Estado eliminado"

            elif clean_path == '/api/engine/start':
                status, msg = self.engine_start()

            elif clean_path == '/api/engine/stop':
                status, msg = self.engine_stop()

            elif clean_path == '/api/duplicate_state':
                state_id = payload.get('state_id', 0)
                new_id, info = self.duplicate_state(state_id)
                if new_id:
                    status = "ok"
                    msg = f"Duplicado como: {info}"
                else:
                    msg = f"Error al duplicar: {info}"
            elif clean_path == '/api/rename_state':
                state_id = payload.get('state_id', 0)
                new_name = payload.get('name', '')
                ok, msg = self.rename_state(state_id, new_name)
                status = "ok" if ok else "FAIL"

            else:
                self.send_error(400, "Endpoint no soportado")
                return

            print(f"[POST DEBUG] -> RESPUESTA: {status} - {msg}")
            self.send_json({"status": status, "message": msg})

        except Exception as e:
            print(f"[POST DEBUG] EXCEPTION en procesamiento: {e}")
            import traceback
            traceback.print_exc()
            self.send_error(500, f"Error interno: {str(e)}")

    def do_PUT(self):
        """Maneja subida de archivos de imagen."""
        if not self.path.startswith('/api/upload/'):
            self.send_error(404, "Endpoint no soportado")
            return

        try:
            content_length = int(self.headers.get('Content-Length', 0))
            file_data = self.rfile.read(content_length)

            filename = urllib.parse.unquote(self.path.split('/')[-1])
            filepath = os.path.join(UPLOAD_DIR, os.path.basename(filename))

            with open(filepath, 'wb') as f:
                f.write(file_data)

            self.register_image(filename, 'custom')

            self.send_json({"status": "ok", "filename": filename})
        except Exception as e:
            self.send_error(500, f"Error al subir: {e}")

    def do_DELETE(self):
        """Maneja solicitudes DELETE para eliminacion de recursos."""
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path.startswith('/api/state/'):
            state_id = int(path.split('/')[-1])
            self.delete_state(state_id)
            self.send_json({"status": "ok"})

        elif path.startswith('/api/action/'):
            action_id = int(path.split('/')[-1])
            self.delete_action(action_id)
            self.send_json({"status": "ok"})

        elif path.startswith('/api/delete_image/'):
            filename = path.split('/')[-1]
            if self.delete_image(filename):
                self.send_json({"status": "ok"})
            else:
                self.send_error(404, "Imagen no encontrada")

        else:
            self.send_error(400, "Endpoint no soportado")

    # ========================================================================
    # METODOS DE SERVICIO DE ARCHIVOS
    # ========================================================================

    def serve_file_local(self, filepath):
        """Sirve archivo desde uploads/ con detección de tipo MIME."""
        try:
            with open(filepath, 'rb') as f:
                content = f.read()

            mime_type = 'image/png'
            if filepath.lower().endswith(('.jpg', '.jpeg')):
                mime_type = 'image/jpeg'
            elif filepath.lower().endswith('.gif'):
                mime_type = 'image/gif'
            elif filepath.lower().endswith('.bmp'):
                mime_type = 'image/bmp'
            elif filepath.lower().endswith('.webp'):
                mime_type = 'image/webp'

            self.send_response(200)
            self.send_header('Content-type', mime_type)
            self.end_headers()
            self.wfile.write(content)
        except FileNotFoundError:
            self.send_error(404, "Archivo no encontrado")
        except Exception as e:
            self.send_error(500, f"Error al leer archivo: {e}")

    def serve_file(self, filename, mime):
        """Sirve archivo estatico desde templates/."""
        filepath = os.path.join(TEMPLATES_DIR, filename)
        try:
            with open(filepath, 'rb') as f:
                content = f.read()
            self.send_response(200)
            self.send_header('Content-type', mime)
            self.end_headers()
            self.wfile.write(content)
        except FileNotFoundError:
            self.send_error(404, f"Archivo no encontrado: {filename}")

    def send_json(self, data):
        """Envia respuesta JSON."""
        self.send_response(200)
        self.send_header('Content-type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(data).encode('utf-8'))

    # ========================================================================
    # METODOS DE ACCESO A DATOS (CRUD)
    # ========================================================================
    def get_states(self):
        conn = None
        try:
            conn = get_db()
            c = conn.cursor()
            c.execute("SELECT id, name, description, created_at FROM states ORDER BY id DESC")
            return [{"id": r[0], "name": r[1], "desc": r[2], "created": r[3]} for r in c.fetchall()]
        finally:
            close_db(conn)

    def get_state_by_id(self, state_id):
        conn = None
        try:
            conn = get_db()
            c = conn.cursor()
            c.execute("SELECT id, name, description FROM states WHERE id=?", (state_id,))
            row = c.fetchone()
            if not row:
                return None
            actions = self.get_actions(state_id)
            return {"id": row[0], "name": row[1], "desc": row[2], "actions": actions}
        finally:
            close_db(conn)

    def get_actions(self, state_id):
        conn = None
        try:
            conn = get_db()
            c = conn.cursor()
            c.execute("""
                SELECT id, action_type, target_image_path, wait_time, next_state, alt_state, confidence, step_order, condition_flag, retry_count, text_value
                FROM actions WHERE state_id=? ORDER BY step_order
            """, (state_id,))
            return [{
                "id": r[0], "type": r[1], "target": r[2], "wait": r[3],
                "next": r[4], "alt": r[5], "conf": r[6], "order": r[7],
                "cond": r[8], "retry": r[9], "text": r[10]
            } for r in c.fetchall()]
        finally:
            close_db(conn)

    def save_actions(self, state_id, actions):
        conn = None
        try:
            conn = get_db()
            c = conn.cursor()
            c.execute("DELETE FROM actions WHERE state_id=?", (state_id,))
            for i, act in enumerate(actions):
                c.execute("""
                    INSERT INTO actions (state_id, step_order, action_type, target_image_path, wait_time, next_state, alt_state, confidence, condition_flag, retry_count, text_value)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (state_id, i, act.get('type', ''), act.get('target', ''),
                      float(act.get('wait', 0)), act.get('next', ''), act.get('alt', ''),
                      float(act.get('conf', 0.8)), int(act.get('cond', 0)), int(act.get('retry', 3)),
                      act.get('text', '')))
            conn.commit()
            return True
        finally:
            close_db(conn)

    def get_images(self):
        conn = None
        try:
            conn = get_db()
            c = conn.cursor()
            c.execute("SELECT id, filename, type, uploaded_at FROM images ORDER BY filename")
            return [{"id": r[0], "name": r[1], "type": r[2], "uploaded": r[3]} for r in c.fetchall()]
        finally:
            close_db(conn)

    def get_config(self):
        conn = None
        try:
            conn = get_db()
            c = conn.cursor()
            c.execute("SELECT key, value FROM config")
            return {r[0]: r[1] for r in c.fetchall()}
        finally:
            close_db(conn)

    def save_state(self, name, desc):
        conn = None
        try:
            if not name:
                return False
            conn = get_db()
            c = conn.cursor()
            c.execute("INSERT INTO states (name, description) VALUES (?, ?)", (name, desc))
            conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False
        finally:
            close_db(conn)

    def register_image(self, filename, type_):
        conn = None
        try:
            if not filename:
                return False
            conn = get_db()
            c = conn.cursor()
            c.execute("INSERT OR REPLACE INTO images (filename, type) VALUES (?, ?)", (filename, type_))
            conn.commit()
            return True
        finally:
            close_db(conn)

    def update_config(self, key, value):
        conn = None
        try:
            if not key:
                return False
            conn = get_db()
            c = conn.cursor()
            c.execute("UPDATE config SET value=? WHERE key=?", (value, key))
            conn.commit()
            return True
        finally:
            close_db(conn)

    def delete_state(self, state_id):
        conn = None
        try:
            conn = get_db()
            c = conn.cursor()
            c.execute("DELETE FROM actions WHERE state_id=?", (state_id,))
            c.execute("DELETE FROM states WHERE id=?", (state_id,))
            conn.commit()
        finally:
            close_db(conn)

    def delete_action(self, action_id):
        conn = None
        try:
            conn = get_db()
            c = conn.cursor()
            c.execute("DELETE FROM actions WHERE id=?", (action_id,))
            conn.commit()
        finally:
            close_db(conn)

    def duplicate_state(self, state_id):
        """Duplica estado y todas sus acciones como registros nuevos. (id, nombre) o (None, msg)"""
        conn = None
        try:
            conn = get_db()
            c = conn.cursor()
            c.execute("SELECT name, description FROM states WHERE id=?", (state_id,))
            row = c.fetchone()
            if not row:
                return None, "Estado no existe"
            base = row[0]
            new_name, n = base, 0
            while True:
                c.execute("SELECT id FROM states WHERE name=?", (new_name,))
                if not c.fetchone():
                    break
                n += 1
                new_name = f"{base}_copy{n}"
            c.execute("INSERT INTO states (name, description) VALUES (?, ?)", (new_name, row[1]))
            new_id = c.lastrowid
            c.execute("""
                INSERT INTO actions (state_id, step_order, action_type, target_image_path, wait_time, next_state, alt_state, confidence, condition_flag, retry_count, text_value)
                SELECT ?, step_order, action_type, target_image_path, wait_time, next_state, alt_state, confidence, condition_flag, retry_count, text_value
                FROM actions WHERE state_id=?
            """, (new_id, state_id))
            conn.commit()
            return new_id, new_name
        except Exception as e:
            return None, str(e)
        finally:
            close_db(conn)

    def rename_state(self, state_id, new_name):
        """Renombra un estado. No toca referencias cruzadas (next/alt). (True, msg) o (False, msg)"""
        conn = None
        try:
            if not str(new_name).strip():
                return False, "Nombre vacio"
            conn = get_db()
            c = conn.cursor()
            c.execute("UPDATE states SET name=? WHERE id=?", (str(new_name).strip(), state_id))
            conn.commit()
            return c.rowcount > 0, ("Estado renombrado" if c.rowcount else "Estado no encontrado")
        except sqlite3.IntegrityError:
            return False, "Ya existe un estado con ese nombre"
        finally:
            close_db(conn)

    def log_message(self, format, *args):
        print(f"[{datetime.now().strftime('%H:%M:%S')}] {args[0]}")

# ============================================================================
# INICIALIZACION
# ============================================================================
if __name__ == "__main__":
    # DB por argumento, o la guardada en active_db.txt, o default
    if len(sys.argv) > 1:
        if os.path.exists(sys.argv[1]):
            ACTIVE_DB = sys.argv[1]
            write_saved_db(ACTIVE_DB)
        else:
            print(f"[ERROR] No existe: {sys.argv[1]}")
            sys.exit(1)
    else:
        saved = read_saved_db()
        if saved:
            ACTIVE_DB = saved

    init_db()
    write_saved_db(ACTIVE_DB)
    print("=" * 60)
    print("BOT ARCHITECT - Servidor v2.5")
    print("=" * 60)
    print(f"URL: http://localhost:{PORT}")
    print(f"DB activa: {ACTIVE_DB} (persistida en {ACTIVE_DB_FILE})")
    print(f"Engine python: {sys.executable}")
    print(f"Uploads: {UPLOAD_DIR}/")
    print(f"Templates: {TEMPLATES_DIR}/")
    print("=" * 60)
    print("Presiona Ctrl+C para detener")
    print("=" * 60)

    # Servidor multihilo: la GUI no se serializa detras de lecturas de log
    class ReusableTCPServer(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    try:
        with ReusableTCPServer(("", PORT), BotHandler) as httpd:
            httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[INFO] Cierre graceful...")
    except OSError as e:
        if e.errno == 98:
            print(f"[ERROR] Puerto {PORT} ocupado. Ejecuta: fuser -k {PORT}/tcp")
        else:
            raise
