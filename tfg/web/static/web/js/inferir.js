(function () {
    const state = {
        allProperties: [],
        groupedProperties: {
            text: [],
            numeric: [],
            date: [],
            coordinates: [],
            boolean: []
        },
        selectedProperties: {
            titulo: [],
            descripcion: [],
            tema: [],
            palabras_clave: [],
            extension_temporal: [],
            extension_espacial: []
        },
        customPrompts: {
            titulo: null,
            descripcion: null,
            tema: null,
            palabras_clave: null,
            extension_temporal: null,
            extension_espacial: null
        },
        datasetFiles: []
    };

    const alerta = document.getElementById('alerta');
    const propertiesContainer = document.getElementById('properties-container');
    const metadataAssignmentsContainer = document.getElementById('metadata-assignments');
    const inferirBtn = document.getElementById('inferir-btn');
    const resultadoPanel = document.getElementById('resultado-panel');
    const resultadoJson = document.getElementById('resultado-json');
    const fallbackOption = document.getElementById('fallback-option');
    const fallbackCheckbox = document.getElementById('infer-without-properties');

    function getCSRFToken() {
        const cookie = document.cookie.split('; ').find(row => row.startsWith('csrftoken='));
        return cookie ? cookie.split('=')[1] : '';
    }

    async function init() {
        const datasetRaw = sessionStorage.getItem('datasetFiles');
        const urlParams = new URLSearchParams(window.location.search);

        try {
            if (datasetRaw) {
                const datasetFiles = JSON.parse(datasetRaw);
                if (Array.isArray(datasetFiles) && datasetFiles.length > 0) {
                    await extractProperties(datasetFiles);
                    return;
                }
            }

            const dataUrl = urlParams.get('data_url');
            if (dataUrl) {
                await extractProperties([], {
                    data_url: dataUrl,
                    format: urlParams.get('formato') || ''
                });
                return;
            }

            showAlert('No encontramos ficheros ni una URL de datos para inferir. Vuelve a «Crear conjunto» y selecciona tus datos.');
            disableInterface();
        } catch (error) {
            console.error('Error parsing dataset files:', error);
            showAlert('Error al procesar los archivos cargados.');
            disableInterface();
        }
    }

    async function extractProperties(files, source = {}) {
        try {
            const response = await fetch('/api/extract-properties/', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': getCSRFToken()
                },
                body: JSON.stringify({ files, ...source })
            });

            if (!response.ok) {
                const errorData = await response.json();
                throw new Error(errorData.error || `Error HTTP ${response.status}`);
            }

            const data = await response.json();

            state.datasetFiles = data.source_file ? [data.source_file] : files;
            state.allProperties = data.properties;
            state.groupedProperties = data.grouped;

            if (data.auto_assignments) {
                state.selectedProperties = data.auto_assignments;
            }

            renderInterface();
        } catch (error) {
            console.error('Error extracting properties:', error);
            showAlert(`No pudimos cargar o analizar los datos: ${error.message}`);
            disableInterface();
        }
    }

    function renderInterface() {
        if (!state.allProperties.length) {
            showAlert('No se detectaron propiedades en los datos. Puedes pedir una inferencia general basada en el contenido recibido.');
            propertiesContainer.innerHTML = '<p class="placeholder">No se detectaron propiedades que puedan asignarse a los metadatos.</p>';
            document.getElementById('assignments-description').textContent =
                'No hay propiedades que asignar. Puedes editar el prompt de cualquiera de los seis metadatos antes de iniciar la inferencia general.';
            renderMetadataAssignments();
            if (fallbackOption && state.datasetFiles.length > 0) {
                fallbackOption.hidden = false;
                inferirBtn.disabled = true;
            } else {
                disableInterface();
            }
            return;
        }

        if (fallbackOption) fallbackOption.hidden = true;
        hideAlert();
        document.getElementById('assignments-description').textContent =
            'Hemos pre-asignado algunas propiedades automáticamente. Haz clic en las propiedades de arriba para añadir más, o usa el botón × para quitar las que no necesites.';
        renderGroupedProperties();
        renderMetadataAssignments();
        inferirBtn.disabled = false;
    }

    if (fallbackCheckbox) {
        fallbackCheckbox.addEventListener('change', () => {
            inferirBtn.disabled = !fallbackCheckbox.checked;
        });
    }

    function renderGroupedProperties() {
        const typeLabels = {
            text: { label: 'Texto', color: '#3b82f6' },
            numeric: { label: 'Numérico', color: '#6366f1' },
            date: { label: 'Fecha', color: '#10b981' },
            coordinates: { label: 'Coordenadas', color: '#f59e0b' },
            boolean: { label: 'Booleano', color: '#ec4899' }
        };

        propertiesContainer.innerHTML = '';

        Object.entries(state.groupedProperties).forEach(([type, properties]) => {
            if (properties.length === 0) return;

            const typeInfo = typeLabels[type];
            const section = document.createElement('div');
            section.className = 'property-type-section';
            section.innerHTML = `
                <div class="type-header" style="border-left-color: ${typeInfo.color}">
                    <h3>${typeInfo.label}</h3>
                    <span class="type-count">${properties.length}</span>
                </div>
                <div class="chips-container" data-type="${type}">
                    ${properties.map(prop => `
                        <div class="chip" data-property="${prop}" data-type="${type}">
                            <span class="chip-text">${prop}</span>
                            <span class="chip-add">+</span>
                        </div>
                    `).join('')}
                </div>
            `;

            propertiesContainer.appendChild(section);
        });

        document.querySelectorAll('.chip').forEach(chip => {
            chip.addEventListener('click', handleChipClick);
        });
    }

    function renderMetadataAssignments() {
        const campos = JSON.parse(document.getElementById('campos-data').textContent || '[]');

        metadataAssignmentsContainer.innerHTML = '';

        campos.forEach(campo => {
            const assigned = state.selectedProperties[campo.id] || [];
            const section = document.createElement('div');
            section.className = 'metadata-assignment';
            section.innerHTML = `
                <div class="assignment-header">
                    <h4>${campo.nombre}</h4>
                    <p>${campo.descripcion}</p>
                </div>
                <div class="assigned-chips" data-field="${campo.id}">
                    ${assigned.length === 0
                    ? '<span class="placeholder">Sin propiedades asignadas</span>'
                    : assigned.map(prop => `
                            <div class="assigned-chip" data-property="${prop}" data-field="${campo.id}">
                                <span>${prop}</span>
                                <button class="remove-btn" title="Quitar">×</button>
                            </div>
                        `).join('')
                }
                </div>
                <button class="edit-prompt-btn" type="button" data-field="${campo.id}">
                    Editar prompt
                </button>
            `;

            metadataAssignmentsContainer.appendChild(section);
        });

        document.querySelectorAll('.remove-btn').forEach(btn => {
            btn.addEventListener('click', handleRemoveProperty);
        });

        document.querySelectorAll('.edit-prompt-btn').forEach(btn => {
            btn.addEventListener('click', (e) => {
                const fieldId = e.target.dataset.field;
                showPromptEditorModal(fieldId);
            });
        });
    }

    function handleChipClick(e) {
        e.stopPropagation();
        const chip = e.currentTarget;
        const propertyName = chip.dataset.property;
        const propertyType = chip.dataset.type;

        showAssignmentModal(propertyName, propertyType);
    }

    function showAssignmentModal(propertyName, propertyType) {
        const campos = JSON.parse(document.getElementById('campos-data').textContent || '[]');

        const modal = document.createElement('div');
        modal.className = 'assignment-modal';
        modal.innerHTML = `
            <div class="modal-content">
                <h3>Añadir "${propertyName}" a:</h3>
                <div class="modal-fields">
                    ${campos.map(campo => `
                        <button class="modal-field-btn" data-field="${campo.id}">
                            ${campo.nombre}
                        </button>
                    `).join('')}
                </div>
                <button class="modal-cancel">Cancelar</button>
            </div>
        `;

        document.body.appendChild(modal);

        modal.querySelectorAll('.modal-field-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                const fieldId = btn.dataset.field;
                addPropertyToField(propertyName, fieldId);
                document.body.removeChild(modal);
            });
        });

        modal.querySelector('.modal-cancel').addEventListener('click', () => {
            document.body.removeChild(modal);
        });

        modal.addEventListener('click', (e) => {
            if (e.target === modal) {
                document.body.removeChild(modal);
            }
        });
    }

    function addPropertyToField(property, fieldId) {
        if (!state.selectedProperties[fieldId]) {
            state.selectedProperties[fieldId] = [];
        }

        if (!state.selectedProperties[fieldId].includes(property)) {
            state.selectedProperties[fieldId].push(property);
            renderMetadataAssignments();
        }
    }

    function handleRemoveProperty(e) {
        e.stopPropagation();
        const chip = e.target.closest('.assigned-chip');
        const property = chip.dataset.property;
        const fieldId = chip.dataset.field;

        state.selectedProperties[fieldId] = state.selectedProperties[fieldId].filter(p => p !== property);
        renderMetadataAssignments();
    }

    function getDefaultPromptForField(fieldId) {
        const prompts = {
            titulo: `Analiza el siguiente contenido de datos y genera un título descriptivo y conciso (máximo 20 palabras y 100 caracteres) que resuma de qué trata este conjunto de datos.

Responde SOLO con el título, sin explicaciones adicionales, sin comillas, sin puntos finales.

Contenido del archivo:
{file_content}`,

            descripcion: `Analiza el siguiente contenido de datos y genera una descripción detallada (2-3 oraciones) que explique de qué trata este conjunto de datos.

Responde SOLO con la descripción, sin comillas ni puntos finales.

Contenido del archivo:
{file_content}`,

            tema: `Analiza el siguiente contenido de datos y selecciona EXACTAMENTE UNO de estos temas que mejor lo describa:

1. Agricultura, pesca, silvicultura y alimentación
2. Economía y finanzas
3. Educación, cultura y deportes
4. Energía
5. Medio ambiente
6. Gobierno y sector público
7. Salud
8. Asuntos internacionales
9. Justicia, sistema judicial y seguridad pública
10. Regiones y ciudades
11. Población y sociedad
12. Ciencia y tecnología
13. Transportes

Responde SOLO con el número y nombre del tema seleccionado (ej: "5. Medio ambiente"), sin explicaciones adicionales.

Contenido del archivo:
{file_content}`,

            palabras_clave: `Analiza el siguiente contenido de datos y genera entre 5 y 10 palabras clave relevantes que describan el contenido.

Responde SOLO con las palabras clave separadas por comas, sin numeración ni explicaciones.

Contenido del archivo:
{file_content}`,

            extension_temporal: `Analiza el siguiente contenido de datos e identifica el período temporal cubierto por la información.

Formatos válidos: "2020-2025", "Enero 2023", "2022", "Siglo XXI", etc.

Responde SOLO con el período temporal, sin explicaciones adicionales.

Contenido del archivo:
{file_content}`,

            extension_espacial: `Analiza el siguiente contenido de datos e identifica la zona geográfica cubierta por la información.

Formatos válidos: "España", "Europa", "Madrid", "Global", "América Latina", etc.

Responde SOLO con la ubicación geográfica, sin explicaciones adicionales.

Contenido del archivo:
{file_content}`
        };

        return prompts[fieldId] || prompts.titulo;
    }

    function showPromptEditorModal(fieldId) {
        const campos = JSON.parse(document.getElementById('campos-data').textContent || '[]');
        const campo = campos.find(c => c.id === fieldId);
        const currentPrompt = state.customPrompts[fieldId] || getDefaultPromptForField(fieldId);

        const modal = document.createElement('div');
        modal.className = 'prompt-editor-modal';
        modal.innerHTML = `
            <div class="modal-content prompt-modal-content">
                <h3>Editar prompt de IA - ${campo ? campo.nombre : fieldId}</h3>
                <p class="prompt-description">Personaliza el prompt que se enviará a la IA para generar <strong>${campo ? campo.nombre.toLowerCase() : fieldId}</strong>. Usa <code>{file_content}</code> donde quieras que se inserte el contenido del archivo.</p>
                <textarea class="prompt-textarea" rows="12"></textarea>
                <div class="prompt-modal-actions">
                    <button class="btn secundario prompt-cancel">Cancelar</button>
                    <button class="btn primario prompt-save">Guardar prompt</button>
                </div>
            </div>
        `;

        document.body.appendChild(modal);

        const textarea = modal.querySelector('.prompt-textarea');
        textarea.value = currentPrompt;
        const saveBtn = modal.querySelector('.prompt-save');
        const cancelBtn = modal.querySelector('.prompt-cancel');

        saveBtn.addEventListener('click', () => {
            const newPrompt = textarea.value.trim();
            if (newPrompt) {
                state.customPrompts[fieldId] = newPrompt;
                console.log(`Prompt personalizado guardado para ${fieldId}:`, newPrompt);
            }
            document.body.removeChild(modal);
        });

        cancelBtn.addEventListener('click', () => {
            document.body.removeChild(modal);
        });

        modal.addEventListener('click', (e) => {
            if (e.target === modal) {
                document.body.removeChild(modal);
            }
        });

        // Focus en el textarea
        setTimeout(() => textarea.focus(), 100);
    }

    inferirBtn.addEventListener('click', async () => {
        // Deshabilitar botón inmediatamente
        inferirBtn.disabled = true;

        const result = {};
        Object.entries(state.selectedProperties).forEach(([field, properties]) => {
            if (properties.length > 0) {
                result[field] = properties;
            }
        });

        sessionStorage.setItem('metadataInferenceSelection', JSON.stringify(result));

        // Obtener parámetros de URL para redirigir correctamente
        const urlParams = new URLSearchParams(window.location.search);
        const returnParams = new URLSearchParams({
            name: urlParams.get('name') || '',
            data_url: urlParams.get('data_url') || '',
            formato: urlParams.get('formato') || '',
            metadata_url: urlParams.get('metadata_url') || '',
            metadata_source: urlParams.get('metadata_source') || ''
        });
        const metadatosUrl = `/metadatos/?${returnParams.toString()}`;
        const datasetFiles = state.datasetFiles;
        if (!datasetFiles || datasetFiles.length === 0) {
            inferirBtn.textContent = 'No se encontraron archivos';
            setTimeout(() => {
                inferirBtn.disabled = false;
                inferirBtn.textContent = 'Inferir metadatos';
            }, 3000);
            return;
        }

        const inferWithoutProperties = Boolean(
            state.allProperties.length === 0 && fallbackCheckbox && fallbackCheckbox.checked
        );
        const campos = JSON.parse(document.getElementById('campos-data').textContent || '[]');
        const fieldsToGenerate = inferWithoutProperties
            ? campos.map(campo => campo.id)
            : Object.keys(result);
        if (fieldsToGenerate.length === 0) {
            showAlert('Selecciona al menos una propiedad para inferir metadatos.');
            inferirBtn.disabled = false;
            return;
        }
        const generatedMetadata = {};
        const errors = [];

        // Obtener el modelo seleccionado
        const selectedModel = document.getElementById('ai-model-select')?.value || 'gemini-3.5-flash-lite';
        let activeModel = selectedModel;

        // Función para generar un metadato
        const generateMetadata = async (fieldId) => {
            try {
                const requestBody = {
                    files: datasetFiles,
                    selectedProperties: result,
                    field_id: fieldId,
                    ai_model: activeModel,
                    infer_without_properties: inferWithoutProperties
                };

                // Si hay un prompt personalizado para este campo, incluirlo
                if (state.customPrompts[fieldId]) {
                    requestBody.custom_prompt = state.customPrompts[fieldId];
                }

                const response = await fetch('/api/generate-metadata/', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-CSRFToken': getCSRFToken()
                    },
                    body: JSON.stringify(requestBody)
                });

                if (!response.ok) {
                    const errorText = await response.text();
                    throw new Error(`HTTP error! status: ${response.status}, message: ${errorText}`);
                }

                const data = await response.json();

                if (data.success && data.value) {
                    generatedMetadata[fieldId] = data.value;
                    return {
                        success: true,
                        fieldId,
                        value: data.value,
                        modelUsed: data.model_used
                    };
                } else {
                    throw new Error('No se pudo generar el metadato: respuesta inesperada de la IA');
                }
            } catch (error) {
                console.error(`Error generando ${fieldId}:`, error);
                errors.push({ fieldId, error: error.message });
                return { success: false, fieldId, error: error.message };
            }
        };

        const concurrencyLimit = 3;
        let completedFields = 0;
        for (let i = 0; i < fieldsToGenerate.length; i += concurrencyLimit) {
            const batch = fieldsToGenerate.slice(i, i + concurrencyLimit);
            inferirBtn.textContent =
                `Generando metadatos... (${completedFields}/${fieldsToGenerate.length})`;

            const results = await Promise.all(batch.map(generateMetadata));
            const fallbackResult = results.find(
                result => result.success && result.modelUsed && result.modelUsed !== activeModel
            );
            if (fallbackResult) {
                activeModel = fallbackResult.modelUsed;
            }
            completedFields += results.length;
            const failedFields = results.filter(result => !result.success).length;
            inferirBtn.textContent = failedFields
                ? `Lote completado con ${failedFields} error(es) (${completedFields}/${fieldsToGenerate.length})`
                : `Lote completado (${completedFields}/${fieldsToGenerate.length})`;
        }

        // Guardar todos los metadatos generados en sessionStorage
        Object.entries(generatedMetadata).forEach(([fieldId, value]) => {
            // Capitalize first letter for sessionStorage key
            const keyName = 'aiGenerated' + fieldId.charAt(0).toUpperCase() + fieldId.slice(1).replace(/_/g, '');
            sessionStorage.setItem(keyName, value);
        });

        // Mostrar resultado
        if (errors.length === 0) {
            resultadoJson.textContent = `Todos los metadatos se han generado correctamente:\n\n${JSON.stringify(generatedMetadata, null, 2)}`;
            resultadoPanel.hidden = false;
            inferirBtn.textContent = 'Completado. Volviendo a metadatos...';

            setTimeout(() => {
                window.location.href = metadatosUrl;
            }, 2000);
        } else if (Object.keys(generatedMetadata).length > 0) {
            resultadoJson.textContent = `Generación parcial:\n\nCorrectos:\n${JSON.stringify(generatedMetadata, null, 2)}\n\nErrores:\n${errors.map(e => `- ${e.fieldId}: ${e.error}`).join('\n')}`;
            resultadoPanel.hidden = false;
            inferirBtn.textContent = `${errors.length} error(es). Volviendo a metadatos...`;

            setTimeout(() => {
                window.location.href = metadatosUrl;
            }, 3000);
        } else {
            resultadoJson.textContent = `No se pudo generar ningún metadato:\n\n${errors.map(e => `- ${e.fieldId}: ${e.error}`).join('\n')}`;
            resultadoPanel.hidden = false;
            inferirBtn.disabled = false;
            inferirBtn.textContent = 'Reintentar generación';
        }
    });

    function showAlert(message) {
        alerta.textContent = message;
        alerta.hidden = false;
    }

    function hideAlert() {
        alerta.hidden = true;
    }

    function disableInterface() {
        inferirBtn.disabled = true;
        if (fallbackOption) fallbackOption.hidden = true;
        propertiesContainer.innerHTML = '<p class="placeholder">No hay propiedades disponibles</p>';
    }

    init();
})();
