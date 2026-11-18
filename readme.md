## BOT ARCHITECT v2.5

Maquina de estados para automatizacion de escritorio: busqueda de imagenes, clicks, teclado y esperas con incertidumbre. Multiplataforma (Linux, Windows). Uso personal, local.


## INSTALACION

Requisitos: Python 3.8+ (descargar de python.org en Windows, marcar "Add to PATH").

```bash
python -m venv venv
venv/bin/pip install pyautogui opencv-python pillow python-dotenv        (Linux/macOS)
venv\Scripts\pip install pyautogui opencv-python pillow python-dotenv     (Windows)
```
Arranca siempre el server desde el venv; el engine hereda su interprete.


## USO

python server.py   ->   http://localhost:8000

Todo se gestiona desde la GUI: estados, flujos, imagenes, configuracion, DB, motor y log.


## ARCHIVOS

- server.py: API REST multihilo y control del engine.
- engine.py: Motor FSM (captura, localizacion, acciones).
- templates/: GUI (index.html, flow_editor.html, config.html, style.css).
- uploads/: Imagenes de referencia.
- *.db: Persistencia (multiples, seleccionables desde la GUI).
- active_db.txt: Puntero a la DB activa.
- bot_engine.log: Log del motor (auto-rotado a 1 MB).


## API (referencia rapida)

- GET: /api/states, /api/images, /api/config, /api/dbs, /api/engine/status, /api/log?offset=N, /api/actions/{id}
- POST: /api/save_state, /api/save_actions, /api/update_config, /api/select_db, /api/duplicate_state, /api/rename_state, /api/engine/start|stop
- PUT: /api/upload/{filename}
- DELETE: /api/state/{id}, /api/delete_image/{filename}

Log incremental por offset: el dashboard solo recibe los bytes nuevos en cada poll; costo constante en sesiones largas.

## RESTRICCIONES

Resolucion fija, juego maximizado o en posicion estable.
PNG para targets. Nombres de estado unicos y case-sensitive.
Uso local y personal.
