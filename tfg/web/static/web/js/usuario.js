function confirmLogout() {
            document.getElementById('logoutModal').style.display = 'flex';
        }

        function closeLogoutModal() {
            document.getElementById('logoutModal').style.display = 'none';
        }

        function confirmDelete() {
            document.getElementById('deleteModal').style.display = 'flex';
        }

        document.querySelectorAll('[data-action]').forEach(function (button) {
            button.addEventListener('click', function () {
                switch (button.dataset.action) {
                    case 'confirm-logout':
                        confirmLogout();
                        break;
                    case 'confirm-delete':
                        confirmDelete();
                        break;
                    case 'close-delete-modal':
                        closeModal();
                        break;
                    case 'close-logout-modal':
                        closeLogoutModal();
                        break;
                }
            });
        });

        const apiKeyInput = document.getElementById('gemini_api_key');
        const apiKeyToggle = document.getElementById('gemini-api-key-toggle');
        const apiKeyStatus = document.getElementById('gemini-api-key-status');
        const removeApiKey = document.querySelector('[name="eliminar_clave_gemini"]');

        if (apiKeyToggle) {
            apiKeyToggle.addEventListener('click', async function () {
                if (apiKeyInput.type === 'text') {
                    apiKeyInput.type = 'password';
                    apiKeyToggle.textContent = 'Mostrar clave guardada';
                    apiKeyToggle.setAttribute('aria-pressed', 'false');
                    return;
                }

                if (!apiKeyInput.value) {
                    apiKeyToggle.disabled = true;
                    try {
                        const response = await fetch(apiKeyToggle.dataset.url, {
                            headers: { 'Accept': 'application/json' },
                            credentials: 'same-origin'
                        });
                        const result = await response.json();
                        if (!response.ok) {
                            throw new Error(result.error || 'No se pudo cargar la clave guardada.');
                        }
                        apiKeyInput.value = result.api_key;
                        apiKeyStatus.textContent = '';
                    } catch (error) {
                        apiKeyStatus.textContent = error.message;
                        return;
                    } finally {
                        apiKeyToggle.disabled = false;
                    }
                }

                apiKeyInput.type = 'text';
                apiKeyToggle.textContent = 'Ocultar clave';
                apiKeyToggle.setAttribute('aria-pressed', 'true');
            });
        }

        if (apiKeyInput && removeApiKey) {
            apiKeyInput.addEventListener('input', function () {
                if (apiKeyInput.value) {
                    removeApiKey.checked = false;
                }
            });
        }

        function closeModal() {
            document.getElementById('deleteModal').style.display = 'none';
        }

        // Cerrar modales al hacer clic fuera de él
        window.onclick = function (event) {
            var deleteModal = document.getElementById('deleteModal');
            var logoutModal = document.getElementById('logoutModal');

            if (event.target == deleteModal) {
                closeModal();
            }
            if (event.target == logoutModal) {
                closeLogoutModal();
            }
        }
