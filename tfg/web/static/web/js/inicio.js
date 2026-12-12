// Redirigir al pulsar el botón +
        document.addEventListener('DOMContentLoaded', function () {
            var btn = document.querySelector('.boton-flotante');
            if (btn) {
                btn.addEventListener('click', function () {
                    window.location.href = btn.dataset.url;
                });
            }
        });

        // Manejo del modal de eliminación
        document.addEventListener('DOMContentLoaded', function () {
            // Interceptar envío de formularios de eliminación
            document.querySelectorAll('.delete-form').forEach(function (form) {
                form.addEventListener('submit', function (e) {
                    e.preventDefault();

                    var tarjeta = form.closest('.tarjeta');
                    var nombre = tarjeta.querySelector('h2').textContent;
                    var actionUrl = form.getAttribute('action');

                    // Verificar si tiene CKAN ID (usando un atributo data que añadiremos al botón o form)
                    // Como no podemos modificar fácilmente el loop sin ver todo el archivo, 
                    // asumiremos que pasamos el dato en el botón submit
                    var btnEliminar = form.querySelector('.eliminar');
                    var hasCkan = btnEliminar.getAttribute('data-has-ckan') === 'true';

                    openDeleteModal(nombre, actionUrl, hasCkan);
                });
            });
        });

        function openDeleteModal(name, actionUrl, hasCkan) {
            document.getElementById('deleteDatasetName').textContent = name;
            document.getElementById('deleteDatasetForm').action = actionUrl;

            var ckanOption = document.getElementById('ckanOption');
            ckanOption.style.display = hasCkan ? 'block' : 'none';
            // Reset checkbox
            if (ckanOption.querySelector('input')) {
                ckanOption.querySelector('input').checked = false;
            }

            document.getElementById('deleteDatasetModal').style.display = 'flex';
        }

        function closeDeleteModal() {
            document.getElementById('deleteDatasetModal').style.display = 'none';
        }

        const closeDeleteButton = document.querySelector('[data-action="close-delete-modal"]');
        if (closeDeleteButton) {
            closeDeleteButton.addEventListener('click', closeDeleteModal);
        }

        // Cerrar modal al hacer clic fuera
        window.onclick = function (event) {
            var modal = document.getElementById('deleteDatasetModal');
            if (event.target == modal) {
                closeDeleteModal();
            }
        }

        // Redirección para botones "Visualizar"
        document.querySelectorAll('button.visualizar').forEach(function (btn) {
            btn.addEventListener('click', function () {
                var url = btn.getAttribute('data-url');
                if (url) window.location.href = url;
            });
        });

        // Redirección para botones "Editar"
        document.querySelectorAll('button.editar').forEach(function (btn) {
            btn.addEventListener('click', function () {
                var url = btn.getAttribute('data-url');
                if (url) window.location.href = url;
            });
        });

