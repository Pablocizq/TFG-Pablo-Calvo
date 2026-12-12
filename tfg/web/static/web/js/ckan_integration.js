document.addEventListener('DOMContentLoaded', () => {
    const ckanBtn = document.querySelector('.btn.crear');
    if (!ckanBtn) return;

    const modalHtml = `
    <div id="ckan-modal" class="ckan-modal-overlay" aria-hidden="true">
        <section class="ckan-modal" role="dialog" aria-modal="true" aria-labelledby="ckan-modal-title">
            <h2 id="ckan-modal-title">Publicar en CKAN</h2>
            <div id="ckan-step-1">
                <div class="ckan-field">
                    <label for="ckan-org-select">Organización:</label>
                    <select id="ckan-org-select" class="ckan-input">
                    <option value="">Cargando...</option>
                    </select>
                </div>
                <div class="ckan-org-action">
                    <button type="button" id="btn-show-create-org" class="ckan-link-btn">Nueva organización</button>
                </div>
            </div>
            
            <div id="ckan-step-create-org" class="ckan-org-form">
                <h3>Nueva Organización</h3>
                <div class="ckan-field">
                    <label for="new-org-name">Nombre:</label>
                    <input type="text" id="new-org-name" class="ckan-input" placeholder="Ej. Mi organización">
                </div>
                <div class="ckan-field">
                    <label for="new-org-desc">Descripción:</label>
                    <textarea id="new-org-desc" class="ckan-input" rows="2"></textarea>
                </div>
                <div class="ckan-org-form-actions">
                    <button type="button" id="btn-cancel-org" class="ckan-button ckan-button--secondary">Cancelar</button>
                    <button type="button" id="btn-create-org" class="ckan-button ckan-button--primary">Crear</button>
                </div>
            </div>

            <div class="ckan-modal-actions">
                <button type="button" id="btn-close-modal" class="ckan-button ckan-button--secondary">Cancelar</button>
                <button type="button" id="btn-confirm-ckan" class="ckan-button ckan-button--primary">Confirmar y publicar</button>
            </div>
            <div id="ckan-status" class="ckan-status" role="status" aria-live="polite"></div>
        </section>
    </div>
    `;

    document.body.insertAdjacentHTML('beforeend', modalHtml);

    const modal = document.getElementById('ckan-modal');
    const orgSelect = document.getElementById('ckan-org-select');
    const stepCreateOrg = document.getElementById('ckan-step-create-org');
    const organizationCacheDuration = 60 * 1000;
    let cachedOrganizations = null;
    let organizationsCachedAt = 0;
    let organizationsRequest = null;

    document.getElementById('btn-close-modal').addEventListener('click', () => {
        modal.style.display = 'none';
        modal.setAttribute('aria-hidden', 'true');
        document.getElementById('ckan-status').textContent = '';
    });

    document.getElementById('btn-show-create-org').addEventListener('click', () => {
        stepCreateOrg.style.display = 'block';
    });

    document.getElementById('btn-cancel-org').addEventListener('click', () => {
        stepCreateOrg.style.display = 'none';
        document.getElementById('new-org-name').value = '';
        document.getElementById('new-org-desc').value = '';
    });

    function renderOrganizations(organizations) {
        orgSelect.innerHTML = '<option value="">Selecciona una organización...</option>';
        organizations.forEach(org => {
            const option = document.createElement('option');
            option.value = org.id;
            option.textContent = org.title || org.name;
            orgSelect.appendChild(option);
        });
    }

    async function loadOrganizations(forceRefresh = false) {
        const cacheIsValid = cachedOrganizations
            && Date.now() - organizationsCachedAt < organizationCacheDuration;
        if (!forceRefresh && cacheIsValid) {
            renderOrganizations(cachedOrganizations);
            return;
        }
        if (organizationsRequest) {
            return organizationsRequest;
        }

        orgSelect.innerHTML = '<option>Cargando...</option>';
        organizationsRequest = (async () => {
            try {
                const res = await fetch('/ckan/proxy/', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCookie('csrftoken') },
                    body: JSON.stringify({ action: 'get_organizations' })
                });
                const data = await res.json();
                if (data.success && Array.isArray(data.result)) {
                    cachedOrganizations = data.result;
                    organizationsCachedAt = Date.now();
                    renderOrganizations(cachedOrganizations);
                } else {
                    orgSelect.innerHTML = '<option value="">Error al cargar</option>';
                }
            } catch (e) {
                console.error(e);
                orgSelect.innerHTML = '<option value="">Error de conexión</option>';
            } finally {
                organizationsRequest = null;
            }
        })();
        return organizationsRequest;
    }

    document.getElementById('btn-create-org').addEventListener('click', async () => {
        const name = document.getElementById('new-org-name').value;
        const description = document.getElementById('new-org-desc').value;
        if (!name) return alert('Nombre requerido');

        try {
            const res = await fetch('/ckan/proxy/', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCookie('csrftoken') },
                body: JSON.stringify({ action: 'create_organization', name, description })
            });
            const data = await res.json();
            if (data.success && data.result) {
                stepCreateOrg.style.display = 'none';
                await loadOrganizations(true);
                orgSelect.value = data.result.id;
            } else {
                alert('Error al crear organización: ' + (data.error || JSON.stringify(data)));
            }
        } catch (e) {
            alert('Error de conexión');
        }
    });

    async function publishToCkan(formData) {
        const statusDiv = document.getElementById('ckan-status');
        statusDiv.textContent = 'Publicando en CKAN...';
        statusDiv.className = 'ckan-status ckan-status--loading';

        try {
            const res = await fetch('/ckan/publish/', {
                method: 'POST',
                body: formData
            });
            const result = await res.json();

            if (result.success) {
                const isEditing = Boolean(formData.get('id_dataset'));
                const isCkanUpdate = isEditing
                    && Boolean((formData.get('identificador') || '').trim());
                const successMessage = isCkanUpdate
                    ? 'Metadatos actualizados correctamente en CKAN.'
                    : 'Conjunto publicado correctamente en CKAN.';
                statusDiv.textContent = successMessage;
                statusDiv.className = 'ckan-status ckan-status--success';
                setTimeout(() => {
                    if (isEditing) {
                        const url = new URL(window.location.href);
                        url.searchParams.set('ckan_status', isCkanUpdate ? 'updated' : 'published');
                        window.location.assign(url);
                    } else {
                        window.location.href = `/inicio/`;
                    }
                }, 1500);
            } else {
                statusDiv.textContent = 'Error: ' + (result.error || 'Desconocido');
                statusDiv.className = 'ckan-status ckan-status--error';
            }
        } catch (e) {
            statusDiv.textContent = 'Error de red: ' + e.message;
            statusDiv.className = 'ckan-status ckan-status--error';
        }
    }

    document.getElementById('btn-confirm-ckan').addEventListener('click', async () => {
        const orgId = orgSelect.value;
        const form = document.querySelector('.formulario');

        if (!orgId) {
            return alert('Debes seleccionar una organización.');
        }

        const formData = new FormData(form);
        formData.set('organization_id', orgId);

        const storedFiles = sessionStorage.getItem('datasetFiles');
        if (storedFiles) {
            formData.set('dataset_files_data', storedFiles);
        }

        const metaField = document.getElementById('metadata-content-field');
        if (metaField && metaField.value) {
            formData.set('metadata_content', metaField.value);
        }

        modal.style.display = 'none';
        modal.setAttribute('aria-hidden', 'true');
        await publishToCkan(formData);
    });

    if (ckanBtn) {
        ckanBtn.addEventListener('click', async () => {
            const form = document.querySelector('.formulario');
            const identificadorInput = form.querySelector('input[name="identificador"]');
            const hasLocalDataset = Boolean(form.querySelector('input[name="id_dataset"]')?.value);
            const hasCkanId = hasLocalDataset
                && identificadorInput
                && identificadorInput.value.trim() !== '';

            if (hasCkanId) {
                if (!confirm('¿Seguro que quieres actualizar el dataset en CKAN con los nuevos metadatos?')) {
                    return;
                }
                const formData = new FormData(form);

                const metaField = document.getElementById('metadata-content-field');
                if (metaField && metaField.value) {
                    formData.set('metadata_content', metaField.value);
                }

                await publishToCkan(formData);
            } else {
                modal.style.display = 'flex';
                modal.setAttribute('aria-hidden', 'false');
                await loadOrganizations();
            }
        });
    }

    function getCookie(name) {
        let cookieValue = null;
        if (document.cookie && document.cookie !== '') {
            const cookies = document.cookie.split(';');
            for (let i = 0; i < cookies.length; i++) {
                const cookie = cookies[i].trim();
                if (cookie.substring(0, name.length + 1) === (name + '=')) {
                    cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
                    break;
                }
            }
        }
        return cookieValue;
    }
});
