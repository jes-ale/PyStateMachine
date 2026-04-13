#!/usr/bin/env python3

import http.server
import socketserver
import sqlite3
import json
import os
import urllib.parse
from datetime import datetime

# ============================================================================
# CONFIGURACION
# ============================================================================
PORT = 8000
DB_NAME = "bot_architect.db"
UPLOAD_DIR = "uploads"
TEMPLATES_DIR = "templates"

os.makedirs(UPLOAD_DIR, exist_ok=True)
# Verificar permisos de la carpeta uploads
if not os.access(UPLOAD_DIR, os.R_OK | os.W_OK):
    print(f"[ERROR] Sin permisos de lectura/escritura en {UPLOAD_DIR}")
    print(f"[ERROR] Ejecuta: chmod 755 {UPLOAD_DIR}")
    sys.exit(1)

print(f"[INFO] Permisos verificados en {UPLOAD_DIR}")

# ============================================================================
# BASE DE DATOS - GESTIÓN DE CONEXIONES SEGURA
# ============================================================================
def init_db():
    """Inicializa la base de datos con tablas y valores por defecto."""
    conn = sqlite3.connect(DB_NAME, timeout=30.0)
    c = conn.cursor()
    
    # TABLA: states
    c.execute('''CREATE TABLE IF NOT EXISTS states (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE NOT NULL,
        description TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')

    # TABLA: actions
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

    # TABLA: images
    c.execute('''CREATE TABLE IF NOT EXISTS images (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        filename TEXT UNIQUE NOT NULL,
        type TEXT,
        uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')

    # TABLA: config
    c.execute('''CREATE TABLE IF NOT EXISTS config (
        key TEXT PRIMARY KEY,
        value TEXT
    )''')
    
    # Valores por defecto
    defaults = [
        ('global_confidence', '0.85'),
        ('idle_timeout', '120'),
        ('start_delay', '5')
    ]
    c.executemany("INSERT OR IGNORE INTO config (key, value) VALUES (?, ?)", defaults)

    conn.commit()
    conn.close()

def get_db():
    """Retorna conexión con timeout de lock de 30 segundos."""
    conn = sqlite3.connect(DB_NAME, timeout=30.0)
    return conn

def close_db(conn):
    """Cierra conexión de forma segura."""
    if conn:
        try:
            conn.close()
        except:
            pass

# ============================================================================
# MANEJADOR HTTP - API REST
# ============================================================================
class BotHandler(http.server.BaseHTTPRequestHandler):
    """Manejador HTTP para API REST y servicio de archivos estaticos."""

    def delete_image(self, filename):
        """Elimina archivo físico y registro en DB."""
        try:
            conn = get_db()
            c = conn.cursor()
            
            # Borrar archivo físico
            filepath = os.path.join(UPLOAD_DIR, filename)
            if os.path.exists(filepath):
                os.remove(filepath)
            
            # Borrar registro DB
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
        
        # API: Estados
        if path == '/api/states':
            self.send_json(self.get_states())
        
        # API: Acciones de un estado
        elif path.startswith('/api/actions/'):
            state_id = int(path.split('/')[-1])
            self.send_json(self.get_actions(state_id))
        
        # API: Imagenes
        elif path == '/api/images':
            self.send_json(self.get_images())
        
        # Archivos: Imagenes subidas
        elif path.startswith('/uploads/'):
            filename = path.replace('/uploads/', '')
            filepath = os.path.join(UPLOAD_DIR, filename)
            if os.path.exists(filepath):
                self.serve_file_local(filepath)
            else:
                self.send_error(404, "Imagen no encontrada")
        
        # API: Configuracion
        elif path == '/api/config':
            self.send_json(self.get_config())
        
        # API: Estado individual (por ID)
        elif path.startswith('/api/state/'):
            state_id = int(path.split('/')[-1])
            self.send_json(self.get_state_by_id(state_id))
        
        # Archivos: Index
        elif path == '/' or path == '/index.html':
            self.serve_file('index.html', 'text/html')
        
        # Archivos: Flow Editor
        elif path == '/flow_editor.html':
            self.serve_file('flow_editor.html', 'text/html')
        
        # Archivos: CSS
        elif path == '/style.css':
            self.serve_file('style.css', 'text/css')
        
        # Archivos: JS
        elif path == '/app.js':
            self.serve_file('app.js', 'application/javascript')
        
        # 404
        else:
            self.send_error(404, "URI no encontrada")

    def do_POST(self):
        """Maneja solicitudes POST para operaciones de escritura con logging detallado."""
        
        # 1. Leer cabeceras y cuerpo
        try:
            length = int(self.headers.get('Content-Length', 0))
            raw_data = self.rfile.read(length)
            data_str = raw_data.decode('utf-8')
            
            # LOG: Detalles de entrada
            print(f"[POST DEBUG] Ruta: {self.path}")
            print(f"[POST DEBUG] Longitud bytes: {length}")
            print(f"[POST DEBUG] Raw Data: {data_str[:200]}...")
            
            # 2. Parsear JSON
            if not data_str or data_str.strip() == '':
                payload = {}
                print("[POST DEBUG] Payload vacío detectado.")
            else:
                try:
                    payload = json.loads(data_str)
                    print(f"[POST DEBUG] JSON Parseado OK: {payload}")
                except json.JSONDecodeError as e:
                    print(f"[POST DEBUG] ERROR JSON: {e}")
                    self.send_error(400, f"JSON inválido: {e}")
                    return

        except Exception as e:
            print(f"[POST DEBUG] ERROR CRÍTICO al leer POST: {e}")
            self.send_error(500, "Error interno al leer datos")
            return

        # 3. Normalizar ruta
        parsed_path = urllib.parse.urlparse(self.path)
        clean_path = parsed_path.path
        print(f"[POST DEBUG] Ruta normalizada: {clean_path}")

        # 4. Enrutamiento y Ejecución
        status = "FAIL"
        msg = "Endpoint no soportado"

        try:
            # API: Guardar estado
            if clean_path == '/api/save_state':
                name = payload.get('name', '')
                desc = payload.get('desc', '')
                print(f"[POST DEBUG] -> SAVE_STATE: name='{name}', desc='{desc}'")
                if self.save_state(name, desc):
                    status = "ok"
                    msg = "Estado guardado"
                else:
                    msg = "Error al guardar (posible duplicado)"

            # API: Guardar acciones
            elif clean_path == '/api/save_actions':
                state_id = payload.get('state_id', 0)
                actions = payload.get('actions', [])
                print(f"[POST DEBUG] -> SAVE_ACTIONS: state_id={state_id}, count={len(actions)}")
                if self.save_actions(state_id, actions):
                    status = "ok"
                    msg = "Acciones guardadas"
                else:
                    msg = "Error al guardar acciones"

            # API: Actualizar config
            elif clean_path == '/api/update_config':
                key = payload.get('key', '')
                value = payload.get('value', '')
                print(f"[POST DEBUG] -> UPDATE_CONFIG: key='{key}', value='{value}'")
                if self.update_config(key, value):
                    status = "ok"
                    msg = "Config actualizada"
                else:
                    msg = "Error al actualizar config"

            # API: Registrar imagen
            elif clean_path == '/api/register_image':
                filename = payload.get('filename', '')
                img_type = payload.get('type', '')
                print(f"[POST DEBUG] -> REGISTER_IMAGE: filename='{filename}', type='{img_type}'")
                if self.register_image(filename, img_type):
                    status = "ok"
                    msg = "Imagen registrada"
                else:
                    msg = "Error al registrar imagen"

            # API: Eliminar estado
            elif clean_path == '/api/delete_state':
                state_id = payload.get('state_id', 0)
                print(f"[POST DEBUG] -> DELETE_STATE: state_id={state_id}")
                self.delete_state(state_id)
                status = "ok"
                msg = "Estado eliminado"

            else:
                print(f"[POST DEBUG] -> 400: Ruta no encontrada '{clean_path}'")
                self.send_error(400, "Endpoint no soportado")
                return

            # 5. Enviar Respuesta Exitosa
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
            
            # Extraer nombre de archivo de la ruta
            filename = self.path.split('/')[-1]
            filepath = os.path.join(UPLOAD_DIR, filename)
            
            # Guardar archivo
            with open(filepath, 'wb') as f:
                f.write(file_data)
            
            # Registrar en DB
            self.register_image(filename, 'custom')
            
            self.send_json({"status": "ok", "filename": filename})
        except Exception as e:
            self.send_error(500, f"Error al subir: {e}")

    def do_DELETE(self):
        """Maneja solicitudes DELETE para eliminacion de recursos."""
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        
        # Eliminar estado
        if path.startswith('/api/state/'):
            state_id = int(path.split('/')[-1])
            self.delete_state(state_id)
            self.send_json({"status": "ok"})
        
        # Eliminar accion
        elif path.startswith('/api/action/'):
            action_id = int(path.split('/')[-1])
            self.delete_action(action_id)
            self.send_json({"status": "ok"})

        # NUEVO: Eliminar imagen del pool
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
            
            # Detectar tipo MIME básico
            mime_type = 'image/png'
            if filepath.lower().endswith('.jpg') or filepath.lower().endswith('.jpeg'):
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
    # METODOS DE ACCESO A DATOS (CRUD) - CON GESTIÓN DE CONEXIONES
    # ========================================================================
    def get_states(self):
        """Obtiene todos los estados registrados."""
        conn = None
        try:
            conn = get_db()
            c = conn.cursor()
            c.execute("SELECT id, name, description, created_at FROM states ORDER BY id DESC")
            return [{"id": r[0], "name": r[1], "desc": r[2], "created": r[3]} for r in c.fetchall()]
        finally:
            close_db(conn)

    def get_state_by_id(self, state_id):
        """Obtiene un estado por ID con sus acciones."""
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
        """Obtiene todas las acciones de un estado ordenadas por step_order."""
        conn = None
        try:
            conn = get_db()
            c = conn.cursor()
            c.execute("""
                SELECT id, action_type, target_image_path, wait_time, next_state, alt_state, confidence, step_order, condition_flag, retry_count
                FROM actions WHERE state_id=? ORDER BY step_order
            """, (state_id,))
            return [{
                "id": r[0], "type": r[1], "target": r[2], "wait": r[3],
                "next": r[4], "alt": r[5], "conf": r[6], "order": r[7], 
                "cond": r[8], "retry": r[9]
            } for r in c.fetchall()]
        finally:
            close_db(conn) 

    def get_images(self):
        """Obtiene catálogo de imágenes registradas."""
        conn = None
        try:
            conn = get_db()
            c = conn.cursor()
            c.execute("SELECT id, filename, type, uploaded_at FROM images ORDER BY filename")
            return [{"id": r[0], "name": r[1], "type": r[2], "uploaded": r[3]} for r in c.fetchall()]
        finally:
            close_db(conn)

    def get_config(self):
        """Obtiene configuración global."""
        conn = None
        try:
            conn = get_db()
            c = conn.cursor()
            c.execute("SELECT key, value FROM config")
            return {r[0]: r[1] for r in c.fetchall()}
        finally:
            close_db(conn)

    def save_state(self, name, desc):
        """Crea o actualiza un estado."""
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

    def save_actions(self, state_id, actions):
        """Guarda todas las acciones de un estado (reemplaza existentes)."""
        conn = None
        try:
            conn = get_db()
            c = conn.cursor()
            c.execute("DELETE FROM actions WHERE state_id=?", (state_id,))
            for i, act in enumerate(actions):
                c.execute("""
                    INSERT INTO actions (state_id, step_order, action_type, target_image_path, wait_time, next_state, alt_state, confidence, condition_flag, retry_count)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (state_id, i, act.get('type', ''), act.get('target', ''),
                      float(act.get('wait', 0)), act.get('next', ''), act.get('alt', ''),
                      float(act.get('conf', 0.8)), int(act.get('cond', 0)), int(act.get('retry', 3))))
            conn.commit()
            return True
        finally:
            close_db(conn)
    
    def register_image(self, filename, type_):
        """Registra una imagen en el catálogo."""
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
        """Actualiza parámetro de configuración."""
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
        """Elimina un estado y sus acciones asociadas."""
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
        """Elimina una acción individual."""
        conn = None
        try:
            conn = get_db()
            c = conn.cursor()
            c.execute("DELETE FROM actions WHERE id=?", (action_id,))
            conn.commit()
        finally:
            close_db(conn)

    def log_message(self, format, *args):
        """Log de solicitudes HTTP."""
        print(f"[{datetime.now().strftime('%H:%M:%S')}] {args[0]}")

# ============================================================================
# INICIALIZACION
# ============================================================================
if __name__ == "__main__":
    init_db()
    print("=" * 60)
    print("BOT ARCHITECT - Servidor v2.0")
    print("=" * 60)
    print(f"URL: http://localhost:{PORT}")
    print(f"DB: {DB_NAME}")
    print(f"Uploads: {UPLOAD_DIR}/")
    print(f"Templates: {TEMPLATES_DIR}/")
    print("=" * 60)
    print("Presiona Ctrl+C para detener")
    print("=" * 60)
    
    class ReusableTCPServer(socketserver.TCPServer):
        allow_reuse_address = True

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
