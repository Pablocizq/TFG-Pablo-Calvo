(function(){
            const btn = document.getElementById('crear-metadatos');
            if(!btn) return;
            btn.addEventListener('click', function(e){
                e.preventDefault();
                const error = document.getElementById('form-error');
                const nameInput = document.getElementById('dataset_name');
                const name = nameInput ? nameInput.value.trim() : '';
                const dataUrlInput = document.getElementById('dataset_url');
                const dataUrl = dataUrlInput ? dataUrlInput.value.trim() : '';
                
                // Obtener el formato seleccionado
                const formatoRadio = document.querySelector('input[name="formato"]:checked');
                const formato = formatoRadio ? formatoRadio.value : '';
                
                // Obtener la URL de metadatos
                const metadataUrlInput = document.querySelector('input[name="metadata_url"]');
                const metadataUrl = metadataUrlInput ? metadataUrlInput.value.trim() : '';

                const fileInput = document.querySelector('input[name="metadata_file"]');
                const file = fileInput && fileInput.files ? fileInput.files[0] : null;
                const datasetFilesInput = document.querySelector('input[name="dataset_files"]');
                const datasetFiles = datasetFilesInput && datasetFilesInput.files ? Array.from(datasetFilesInput.files) : [];

                const showError = message => {
                    if (error) {
                        error.textContent = message;
                        error.hidden = false;
                    }
                };
                if (error) {
                    error.textContent = '';
                    error.hidden = true;
                }
                if (!name) {
                    showError('Introduce un nombre para el conjunto.');
                    nameInput && nameInput.focus();
                    return;
                }
                if (dataUrl && !dataUrlInput.checkValidity()) {
                    showError('Introduce una URL válida para los datos.');
                    dataUrlInput.focus();
                    return;
                }
                if (metadataUrl && !metadataUrlInput.checkValidity()) {
                    showError('Introduce una URL válida para los metadatos.');
                    metadataUrlInput.focus();
                    return;
                }
                if (dataUrl && datasetFiles.length) {
                    showError('Selecciona ficheros de datos o introduce una URL, pero no ambas opciones.');
                    return;
                }
                if (metadataUrl && file) {
                    showError('Selecciona un fichero de metadatos o introduce una URL, pero no ambas opciones.');
                    return;
                }

                const buildTargetUrl = () => {
                    const base = btn.dataset.url;
                    const params = new URLSearchParams();
                    if (name) params.append('name', name);
                    if (dataUrl) params.append('data_url', dataUrl);
                    if (formato) params.append('formato', formato);
                    if (metadataUrl) params.append('metadata_url', metadataUrl);
                    if (file) params.append('metadata_source', 'file');
                    else if (metadataUrl) params.append('metadata_source', 'url');
                    const qs = params.toString();
                    return base + (qs ? ('?' + qs) : '');
                };

                const redirect = () => {
                    window.location.href = buildTargetUrl();
                };

                // Función para guardar archivos en sessionStorage
                const saveFiles = async () => {
                    if (datasetFiles.length > 0) {
                        const filesData = [];
                        let filesProcessed = 0;
                        
                        for (let i = 0; i < datasetFiles.length; i++) {
                            const file = datasetFiles[i];
                            const reader = new FileReader();
                            
                            await new Promise((resolve, reject) => {
                                reader.onload = () => {
                                    filesData.push({
                                        name: file.name,
                                        content: reader.result,
                                        type: file.type,
                                        size: file.size
                                    });
                                    filesProcessed++;
                                    resolve();
                                };
                                reader.onerror = () => {
                                    filesProcessed++;
                                    resolve(); // Continuar aunque haya error
                                };
                                reader.readAsDataURL(file);
                            });
                        }
                        
                        if (filesData.length > 0) {
                            sessionStorage.setItem('datasetFiles', JSON.stringify(filesData));
                        } else {
                            sessionStorage.removeItem('datasetFiles');
                        }
                    } else {
                        sessionStorage.removeItem('datasetFiles');
                    }
                };

                // Guardar archivos de metadatos
                if (file) {
                    const reader = new FileReader();
                    reader.onload = async () => {
                        sessionStorage.setItem('metadataFileContent', reader.result || '');
                        await saveFiles();
                        redirect();
                    };
                    reader.onerror = async () => {
                        sessionStorage.removeItem('metadataFileContent');
                        await saveFiles();
                        redirect();
                    };
                    reader.readAsText(file);
                } else {
                    sessionStorage.removeItem('metadataFileContent');
                    saveFiles().then(redirect);
                }
            });
        })();
