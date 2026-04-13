let configData = {};

// Cargar todos los datos al iniciar
async function loadAll() {
    const [statesRes, configRes, imagesRes] = await Promise.all([
        fetch('/api/states'),
        fetch('/api/config'),
        fetch('/api/images')
    ]);
    const states = await statesRes.json();
    configData = await configRes.json();
    const images = await imagesRes.json();

    renderConfig();
    renderStates(states);
    renderImages(images);
}

function renderImagePicker() {
    const container = document.getElementById('image-picker');
    const grouped = {};
    images.forEach(img => {
        if (!grouped[img.type]) grouped[img.type] = [];
        grouped[img.type].push(img.name);
    });

    let html = '<div class="image-grid">';
    Object.keys(grouped).forEach(type => {
        html += `<div class="image-group"><strong>${type.toUpperCase()}</strong><br>`;
        grouped[type].forEach(name => {
            // Vista previa con thumbnail
            html += `<div class="img-wrapper" onclick="insertImage('${name}')">
                        <img src="/uploads/${name}" style="width:50px;height:50px;object-fit:cover;border:1px solid #ccc;margin:2px;" onerror="this.style.display='none'">
                        <span class="img-tag">${name}</span>
                    </div>`;
        });
        html += '</div>';
    });
    html += '</div>';
    container.innerHTML = html;
}

// Renderizar configuracion
function renderConfig() {
    const tbody = document.getElementById('config-body');
    tbody.innerHTML = Object.keys(configData).map(key => `
        <tr>
            <td>${key}</td>
            <td><input type="text" id="cfg-${key}" value="${configData[key]}" style="width:100px;"></td>
            <td><small>Edite y guarde</small></td>
        </tr>
    `).join('');
}

// Renderizar estados
function renderStates(states) {
    const tbody = document.getElementById('states-body');
    tbody.innerHTML = states.map(s => `
        <tr>
            <td>${s.id}</td>
            <td><strong>${s.name}</strong></td>
            <td>${s.desc || '-'}</td>
            <td><a href="/flow_editor.html?id=${s.id}&name=${encodeURIComponent(s.name)}">Editar</a></td>
            <td><button onclick="deleteState(${s.id})" class="btn-delete">X</button></td>
        </tr>
    `).join('');
}

// Renderizar imagenes
function renderImages(images) {
    const tbody = document.getElementById('images-body');
    tbody.innerHTML = images.map(img => `
        <tr>
            <td>${img.id}</td>
            <td>${img.name}</td>
            <td>${img.type}</td>
            <td>${img.uploaded || '-'}</td>
        </tr>
    `).join('');
}

// Crear estado
async function createState() {
    const name = document.getElementById('new-state-name').value;
    const desc = document.getElementById('new-state-desc').value;
    if (!name) return alert('Nombre requerido');

    await fetch('/api/save_state', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, desc })
    });
    loadAll();
}

// Guardar configuracion
async function saveAllConfig() {
    const updates = [];
    Object.keys(configData).forEach(key => {
        const val = document.getElementById(`cfg-${key}`).value;
        if (val !== configData[key]) {
            updates.push(fetch('/api/update_config', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ key, value: val })
            }));
        }
    });
    await Promise.all(updates);
    alert('Configuracion guardada');
    loadAll();
}

// Registrar imagen
async function registerImage() {
    const filename = document.getElementById('img-filename').value;
    const type = document.getElementById('img-type').value;
    if (!filename) return alert('Nombre de archivo requerido');

    await fetch('/api/register_image', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ filename, type })
    });
    loadAll();
}

// Eliminar estado
async function deleteState(id) {
    if (!confirm('Eliminar estado y todas sus acciones?')) return;
    await fetch(`/api/state/${id}`, { method: 'DELETE' });
    loadAll();
}

// Iniciar
loadAll();
