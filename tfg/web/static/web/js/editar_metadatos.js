// Oculta notificaciones automáticamente tras 10s
        (function () {
            const url = new URL(window.location.href);
            if (url.searchParams.has('ckan_status')) {
                url.searchParams.delete('ckan_status');
                window.history.replaceState({}, '', url);
            }

            const nots = document.querySelectorAll('.notificacion');
            if (!nots) return;
            setTimeout(() => nots.forEach(n => n.style.display = 'none'), 10000);
        })();

        // Genera y descarga el archivo Turtle con los metadatos actuales
        (function () {
            const form = document.querySelector('.formulario');
            const downloadBtn = document.getElementById('descargar-turtle');
            if (!form || !downloadBtn) return;

            downloadBtn.addEventListener('click', async function () {
                const formData = new FormData(form);
                const metadataField = document.getElementById('metadata-content-field');
                if (metadataField) {
                    formData.set('metadata_content', metadataField.value || '');
                }

                try {
                    const response = await fetch(downloadBtn.dataset.url, {
                        method: 'POST',
                        body: formData,
                    });

                    if (!response.ok) {
                        const errorText = await response.text();
                        throw new Error(errorText || 'Error al generar el archivo Turtle.');
                    }

                    const blob = await response.blob();
                    const url = window.URL.createObjectURL(blob);
                    const enlace = document.createElement('a');
                    const baseName = formData.get('identificador') || formData.get('name') || 'metadatos';
                    enlace.href = url;
                    enlace.download = `${baseName || 'metadatos'}.ttl`;
                    document.body.appendChild(enlace);
                    enlace.click();
                    enlace.remove();
                    window.URL.revokeObjectURL(url);
                } catch (err) {
                    alert('No se pudo generar el archivo Turtle: ' + err.message);
                }
            });
        })();
