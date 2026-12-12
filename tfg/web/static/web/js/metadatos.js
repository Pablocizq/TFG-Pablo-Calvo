(function () {
    const notifications = document.querySelectorAll('.notificacion');
    setTimeout(() => notifications.forEach(notification => {
        notification.style.display = 'none';
    }), 10000);

    const form = document.querySelector('.formulario');
    if (!form) return;

    const metadataField = document.getElementById('metadata-content-field');
    const remoteContent = document.getElementById('remote-metadata-content')?.value || '';
    const metadataUrl = form.querySelector('[name="url_metadatos"]')?.value || '';
    const metadataSource = form.querySelector('[name="metadata_source"]')?.value || '';
    const stored = remoteContent || (
        metadataUrl && metadataSource !== 'file'
            ? null
            : sessionStorage.getItem('metadataFileContent')
    );

    if (metadataField && stored !== null) {
        metadataField.value = stored;
    }
    if (remoteContent) {
        sessionStorage.setItem('metadataFileContent', remoteContent);
    }

    const aiMetadata = {
        titulo: sessionStorage.getItem('aiGeneratedTitulo'),
        descripcion: sessionStorage.getItem('aiGeneratedDescripcion'),
        tema: sessionStorage.getItem('aiGeneratedTema'),
        palabras_clave: sessionStorage.getItem('aiGeneratedPalabrasclave'),
        extension_temporal: sessionStorage.getItem('aiGeneratedExtensiontemporal'),
        extension_espacial: sessionStorage.getItem('aiGeneratedExtensionespacial')
    };

    Object.entries(aiMetadata).forEach(([fieldName, value]) => {
        if (!value) return;
        const input = form.querySelector(`[name="${fieldName}"]`);
        if (input && !input.value.trim()) {
            input.value = value;
            input.style.background = '#e0f2fe';
            setTimeout(() => input.style.background = '', 2000);
        }
        const storageKey = 'aiGenerated'
            + fieldName.charAt(0).toUpperCase()
            + fieldName.slice(1).replace(/_/g, '');
        sessionStorage.removeItem(storageKey);
    });

    const warning = document.getElementById('metadata-parse-warning');

    function showWarning(message) {
        if (!warning) return;
        warning.textContent = message;
        warning.hidden = false;
    }

    function setValueIfEmpty(name, value) {
        if (value === undefined || value === null) return;
        const input = form.querySelector(`[name="${name}"]`);
        const normalized = String(value).trim();
        if (!input || !normalized || input.value.trim()) return;
        input.value = normalized;
    }

    async function prefillFromMetadata() {
        if (!stored) return;

        try {
            const response = await fetch(form.dataset.metadataExtractUrl, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': form.querySelector('[name="csrfmiddlewaretoken"]')?.value || ''
                },
                body: JSON.stringify({ content: stored })
            });
            const result = await response.json();
            if (!response.ok) {
                throw new Error(result.error || 'No se pudieron interpretar los metadatos.');
            }

            const fields = result.fields || {};
            if (Object.keys(fields).length === 0) {
                showWarning('No se reconocieron campos de metadatos compatibles en el archivo.');
                return;
            }
            Object.entries(fields).forEach(([name, value]) => setValueIfEmpty(name, value));
        } catch (error) {
            showWarning(`No se pudieron interpretar los metadatos: ${error.message}`);
        }
    }

    let metadataParsing = Boolean(stored);
    let submissionPending = false;
    const metadataParsePromise = prefillFromMetadata().finally(() => {
        metadataParsing = false;
    });

    form.addEventListener('submit', async event => {
        if (metadataParsing) {
            event.preventDefault();
            if (submissionPending) return;
            submissionPending = true;
            await metadataParsePromise;
            submissionPending = false;
            form.requestSubmit();
            return;
        }

        const storedFiles = sessionStorage.getItem('datasetFiles');
        if (storedFiles) {
            let filesInput = form.querySelector('input[name="dataset_files_data"]');
            if (!filesInput) {
                filesInput = document.createElement('input');
                filesInput.type = 'hidden';
                filesInput.name = 'dataset_files_data';
                form.appendChild(filesInput);
            }
            filesInput.value = storedFiles;
        }
        sessionStorage.removeItem('metadataFileContent');
        sessionStorage.removeItem('datasetFiles');
    });

    const downloadButton = document.getElementById('descargar-turtle');
    if (!downloadButton) return;

    downloadButton.addEventListener('click', async () => {
        const formData = new FormData(form);
        if (metadataField) {
            formData.set('metadata_content', metadataField.value || '');
        }

        try {
            const response = await fetch(downloadButton.dataset.url, {
                method: 'POST',
                body: formData
            });
            if (!response.ok) {
                const errorText = await response.text();
                throw new Error(errorText || 'Error al generar el archivo Turtle.');
            }

            const blob = await response.blob();
            const url = window.URL.createObjectURL(blob);
            const link = document.createElement('a');
            const baseName = formData.get('identificador') || formData.get('name') || 'metadatos';
            link.href = url;
            link.download = `${baseName || 'metadatos'}.ttl`;
            document.body.appendChild(link);
            link.click();
            link.remove();
            window.URL.revokeObjectURL(url);
        } catch (error) {
            alert('No se pudo generar el archivo Turtle: ' + error.message);
        }
    });
})();
