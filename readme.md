## BOT ARCHITECT v2.5

Maquina de estados para automatizacion de escritorio: busqueda de imagenes, clicks, teclado y esperas con incertidumbre. Multiplataforma (Linux, Windows). Uso personal, local.


## 1. INSTALACION

Requisitos: Python 3.8+ (descargar de python.org en Windows, marcar "Add to PATH").

```bash
python -m venv venv
venv/bin/pip install pyautogui opencv-python pillow python-dotenv        (Linux/macOS)
venv\Scripts\pip install pyautogui opencv-python pillow python-dotenv     (Windows)
```
Arranca siempre el server desde el venv; el engine hereda su interprete.


## 2. USO

python server.py   ->   http://localhost:8000

Todo se gestiona desde la GUI: estados, flujos, imagenes, configuracion, DB, motor y log.


## 3. ARCHIVOS

- server.py: API REST multihilo y control del engine.
- engine.py: Motor FSM (captura, localizacion, acciones).
- templates/: GUI (index.html, flow_editor.html, config.html, style.css).
- uploads/: Imagenes de referencia.
- *.db: Persistencia (multiples, seleccionables desde la GUI).
- active_db.txt: Puntero a la DB activa.
- bot_engine.log: Log del motor (auto-rotado a 1 MB).


## 4. SEMANTICA DE EJECUCION

Por paso:
- Exito + Next State -> transicion.
- Exito sin Next State -> siguiente paso.
- Fallo tras reintentos + Alt State -> estado de CONTROL (reconciliacion).
- Fallo sin Alt State -> el flujo reinicia desde el paso 1.

Tipos de accion:
- LOOKUP / CLICK / DBLCLICK / TRIPLECLICK: localizan la imagen; los tres ultimos hacen 1/2/3 clics en su centro.
- WAIT: espera con delta humanizado.
- JUMP_STATE: salta al estado indicado.
- TYPE_TEXT: escribe el texto sobre el foco actual (click previo requerido).
- BACKSPACE: borra N caracteres.

Patron tipico para llenar un campo: TRIPLECLICK (selecciona todo) + TYPE_TEXT (reemplaza).


## 5. CONFIGURACION (GUI, hot-reload)

- global_confidence: umbral de coincidencia (util: 0.75-0.90).
- start_state: estado inicial (case-sensitive).
- start_delay: segundos antes de arrancar.
- idle_timeout: maximo inactivo antes de detenerse.
- delta_percent: variacion +/- % de cada espera (3-10 humaniza).
- on_fail: stop = detener tras 3 fallos; retry = continuar (farmeo largo).


## 6. API (referencia rapida)

- GET: /api/states, /api/images, /api/config, /api/dbs, /api/engine/status, /api/log?offset=N, /api/actions/{id}
- POST: /api/save_state, /api/save_actions, /api/update_config, /api/select_db, /api/duplicate_state, /api/rename_state, /api/engine/start|stop
- PUT: /api/upload/{filename}
- DELETE: /api/state/{id}, /api/delete_image/{filename}

Log incremental por offset: el dashboard solo recibe los bytes nuevos en cada poll; costo constante en sesiones largas.


## 7. DEPURACION

Log del motor: bot_engine.log. Errores de arranque: engine_stderr.log.
Ver flujos: sqlite3 mi_db.db "SELECT * FROM actions;"
Reset DB: detener motor, borrar el .db, recargar.
Engine huerfano (server reiniciado con motor activo):
  Linux:   pkill -f engine.py
  Windows: taskkill /F /IM python.exe   (cierra todo Python; detener el motor antes desde la GUI)


## 8. RESTRICCIONES

Resolucion fija, juego maximizado o en posicion estable.
PNG para targets. Nombres de estado unicos y case-sensitive.
Uso local y personal.
