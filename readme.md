## 1. INSTALACION
Requisitos: Python 3.8+, librerias pyautogui, pillow.
Comandos:
MENU_PRINCIPAL
pip install pyautogui pillow
python main_server.py
python bot_engine.py


## 2. ARQUITECTURA

main_server.py: API REST, gestion DB, subida imagenes.
bot_engine.py: Motor FSM, ejecucion logica, captura pantalla.
bot_architect.db: Persistencia SQLite (states, actions, config).
uploads/: Directorio raiz para imagenes .png.
templates/: Interfaz web (index.html, flow_editor.html).

## 3. ESTRUCTURA DE DATOS
Tabla: states

id (INTEGER PK)
name (TEXT UNIQUE): Identificador unico del estado.
description (TEXT)

Tabla: actions

id (INTEGER PK)
state_id (INTEGER FK)
step_order (INTEGER): Secuencia de ejecucion.
action_type (TEXT): Tipo de accion.
target_image_path (TEXT): Nombre archivo en uploads/.
wait_time (REAL): Pausa post-accion (segundos).
next_state (TEXT): Nombre estado destino (solo JUMP_STATE).
confidence (REAL): Umbral coincidencia (0.0-1.0).

Tabla: config

key (TEXT PK)
value (TEXT)

## 4. TIPOS DE ACCION

LOOKUP: Buscar imagen. Parametros: target, confidence.
CLICK: Buscar y hacer clic. Parametros: target, wait_time, confidence.
WAIT: Pausa temporal. Parametros: wait_time.
JUMP_STATE: Transicion de estado. Parametros: next_state.

## 5. CONFIGURACION GLOBAL (DB: config)

global_confidence: 0.85 (Default). Rango recomendado: 0.75-0.90.
idle_timeout: 120 (Segundos maximos sin actividad).
start_delay: 5 (Segundos espera inicial).

## 6. CONVENCION DE ARCHIVOS
Directorio: uploads/

c/*.png: Combate.
m/*.png: Menus.
i/*.png: Identificadores.
mi/*.png: Misiones.
Nota: El motor busca recursivamente en subcarpetas si el path incluye prefijos (ej: c/hab1.png).

## 7. ENDPOINTS API
GET  /api/states          -> Listar estados.
POST /api/save_state      -> Crear estado (body: {name, desc}).
GET  /api/actions/{id}    -> Listar acciones de estado.
POST /api/save_actions    -> Guardar acciones (body: {state_id, actions[]}).
GET  /api/config          -> Leer config global.
POST /api/update_config   -> Actualizar config (body: {key, value}).
GET  /api/images          -> Listar imagenes registradas.

## 8. FLUJO DE EJECUCION

Carga config y estados desde DB.
Espera start_delay.
Inicia en estado 'MENU_PRINCIPAL' (o definido).
Ejecuta acciones secuencialmente segun step_order.
Si action_type == JUMP_STATE, transiciona a next_state.
Si accion falla (timeout), reintentar estado actual.
Verifica idle_timeout en cada iteracion.

## 9. EJEMPLO SQL (Estado Combate)
INSERT INTO states (name, description) VALUES ('COMBATE_001', 'Combate basico');
INSERT INTO actions (state_id, step_order, action_type, target_image_path, wait_time, confidence) VALUES
(1, 0, 'LOOKUP', 'c/standby.png', 0.5, 0.85),
(1, 1, 'CLICK', 'c/hab1.png', 1.0, 0.85),
(1, 2, 'WAIT', '', 2.5, 0.85),
(1, 3, 'LOOKUP', 'i/mision_completa.png', 0.0, 0.85),
(1, 4, 'JUMP_STATE', 'MENU_PRINCIPAL', 0.0, 0.85);

## 10. OPERACION Y DEPURACION

Iniciar servidor: python main_server.py
Iniciar bot: python bot_engine.py
Detener: Ctrl+C
Reset DB: rm bot_architect.db && python main_server.py
Consultar DB: sqlite3 bot_architect.db "SELECT * FROM states;"
Logs: Salida stdout en tiempo real. Formato: [ESTADO] -> [BUSQUEDA] -> [ACCION].

## 11. PARAMETROS CRITICOS

confidence: <0.70 (falso positivo), >0.95 (falso negativo). Ajustar segun variacion de pantalla.
wait_time: Debe cubrir latencia de renderizado del juego.
idle_timeout: Ajustar segun duracion maxima de mision.

## 12. RESTRICCIONES

Resolucion de pantalla fija obligatoria.
Ventana del juego maximizada o en posicion fija.
Formato de imagen: PNG.
Nombres de estado: Case-sensitive, unicos.
