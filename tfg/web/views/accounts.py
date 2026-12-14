from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_GET, require_POST
from django.db import DatabaseError
from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.contrib.auth.hashers import make_password, check_password
from cryptography.fernet import Fernet, InvalidToken
from ..models import Dataset, Fichero, Usuario
import base64
import hashlib

class GeminiApiKeyDecryptionError(Exception):
    """Error al descifrar la clave Gemini guardada para un usuario."""


def _gemini_fernet():
    key_material = hashlib.sha256(
        f'{settings.SECRET_KEY}:gemini-api-key-v1'.encode('utf-8')
    ).digest()
    return Fernet(base64.urlsafe_b64encode(key_material))


def _encrypt_gemini_api_key(api_key):
    return _gemini_fernet().encrypt(api_key.encode('utf-8')).decode('ascii')


def _decrypt_gemini_api_key(encrypted_api_key):
    try:
        return _gemini_fernet().decrypt(encrypted_api_key.encode('ascii')).decode('utf-8')
    except InvalidToken as exc:
        raise GeminiApiKeyDecryptionError from exc


def _get_gemini_api_key(user_id):
    try:
        usuario = Usuario.objects.get(id_usuario=user_id)
    except Usuario.DoesNotExist:
        return None

    if not usuario.gemini_api_key:
        return None

    return _decrypt_gemini_api_key(usuario.gemini_api_key)


@require_GET
def reveal_gemini_api_key(request):
    user_id = request.session.get('user_id')
    if not user_id:
        return JsonResponse({'error': 'Inicia sesión para ver tu clave de Gemini.'}, status=401)

    try:
        api_key = _get_gemini_api_key(user_id)
    except GeminiApiKeyDecryptionError:
        return JsonResponse({
            'error': 'No se pudo descifrar tu clave de Gemini. Sustitúyela desde el perfil.'
        }, status=500)

    if not api_key:
        return JsonResponse({'error': 'No hay una clave de Gemini guardada.'}, status=404)

    response = JsonResponse({'api_key': api_key})
    response['Cache-Control'] = 'private, no-store'
    return response


def login_view(request):
    """Vista de login que valida correo y contraseña."""
    if request.method == 'POST':
        correo = request.POST.get('correo', '').strip()
        contrasena = request.POST.get('contrasena', '').strip()
        
        if not correo or not contrasena:
            return render(request, 'login.html', {
                'error': 'Por favor completa todos los campos.'
            })
        
        try:
            # Buscar usuario por correo
            usuario = Usuario.objects.filter(correo=correo).first()
            
            if usuario and check_password(contrasena, usuario.contrasena):
                # Login exitoso: guardar user_id en sesión
                request.session['user_id'] = usuario.id_usuario
                request.session['user_name'] = usuario.nombre
                return redirect('inicio')
            else:
                return render(request, 'login.html', {
                    'error': 'Correo o contraseña incorrectos.'
                })
        except Exception as e:
            return render(request, 'login.html', {
                'error': f'Error al iniciar sesión: {str(e)}'
            })
    
    # GET request
    return render(request, 'login.html')


def register_view(request):
    """Vista de registro que crea un nuevo usuario."""
    if request.method == 'POST':
        nombre = request.POST.get('nombre', '').strip()
        correo = request.POST.get('correo', '').strip()
        contrasena = request.POST.get('contrasena', '').strip()
        confirmar_contrasena = request.POST.get('confirmar_contrasena', '').strip()
        token_ckan = request.POST.get('token_ckan', '').strip() or None  # None si está vacío
        
        # Validaciones
        if not nombre or not correo or not contrasena or not confirmar_contrasena:
            return render(request, 'register.html', {
                'error': 'Por favor completa todos los campos.',
                'nombre': nombre,
                'correo': correo,
                'token_ckan': token_ckan
            })
        
        if contrasena != confirmar_contrasena:
            return render(request, 'register.html', {
                'error': 'Las contraseñas no coinciden.',
                'nombre': nombre,
                'correo': correo,
                'token_ckan': token_ckan
            })
        
        # Verificar si el correo ya existe
        if Usuario.objects.filter(correo=correo).exists():
            return render(request, 'register.html', {
                'error': 'Este correo ya está registrado.',
                'nombre': nombre,
                'token_ckan': token_ckan
            })
        
        try:
            # Crear usuario con contraseña hasheada
            usuario = Usuario.objects.create(
                nombre=nombre,
                correo=correo,
                contrasena=make_password(contrasena),
                token_ckan=token_ckan,
            )
            user_id = usuario.id_usuario
            
            if user_id:
                # Iniciar sesión automáticamente
                request.session['user_id'] = user_id
                request.session['user_name'] = nombre
                return redirect('inicio')
            else:
                return render(request, 'register.html', {
                    'error': 'Error al crear el usuario.',
                    'nombre': nombre,
                    'correo': correo
                })
        except DatabaseError as e:
            return render(request, 'register.html', {
                'error': f'Error en la base de datos: {str(e)}',
                'nombre': nombre,
                'correo': correo
            })
    
    # GET request
    return render(request, 'register.html')


def logout_view(request):
    """Vista de logout que limpia la sesión."""
    request.session.flush()
    return redirect('login')


def perfil_usuario(request):
    """Vista de perfil de usuario para ver y editar información."""
    # Verificar autenticación
    user_id = request.session.get('user_id')
    if not user_id:
        return redirect('login')
    
    # Obtener datos del usuario
    try:
        usuario = Usuario.objects.get(id_usuario=user_id)
    except Usuario.DoesNotExist:
        request.session.flush()
        return redirect('login')

    gemini_api_key_configured = bool(usuario.gemini_api_key)
    gemini_api_key_value = ''
    gemini_api_key_error = None
    if gemini_api_key_configured:
        try:
            gemini_api_key_value = _decrypt_gemini_api_key(usuario.gemini_api_key)
        except GeminiApiKeyDecryptionError:
            gemini_api_key_error = (
                'No se pudo descifrar tu clave de Gemini. Sustitúyela desde el perfil.'
            )
    
    if request.method == 'POST':
        nombre = request.POST.get('nombre', '').strip()
        token_ckan = request.POST.get('token_ckan', '').strip() or None
        gemini_api_key = request.POST.get('gemini_api_key', '').strip()
        if gemini_api_key:
            gemini_api_key_value = gemini_api_key
        eliminar_clave_gemini = request.POST.get('eliminar_clave_gemini') == 'on'
        contrasena_actual = request.POST.get('contrasena_actual', '').strip()
        nueva_contrasena = request.POST.get('nueva_contrasena', '').strip()
        confirmar_nueva_contrasena = request.POST.get('confirmar_nueva_contrasena', '').strip()
        
        if eliminar_clave_gemini:
            clave_gemini_guardada = None
        elif gemini_api_key:
            clave_gemini_guardada = _encrypt_gemini_api_key(gemini_api_key)
        else:
            clave_gemini_guardada = usuario.gemini_api_key

        # Validar nombre
        if not nombre:
            return render(request, 'usuario.html', {
                'usuario': usuario,
                'gemini_api_key_configured': gemini_api_key_configured,
                'gemini_api_key': gemini_api_key_value,
                'error': 'El nombre no puede estar vacío.'
            })
        
        # Si se intenta cambiar contraseña
        cambiar_contrasena = nueva_contrasena or confirmar_nueva_contrasena
        
        if cambiar_contrasena:
            # Validar que se proporcionó la contraseña actual
            if not contrasena_actual:
                return render(request, 'usuario.html', {
                    'usuario': usuario,
                    'gemini_api_key_configured': gemini_api_key_configured,
                    'gemini_api_key': gemini_api_key_value,
                    'error': 'Debes introducir tu contraseña actual para cambiarla.'
                })
            
            # Verificar contraseña actual
            if not check_password(contrasena_actual, usuario.contrasena):
                return render(request, 'usuario.html', {
                    'usuario': usuario,
                    'gemini_api_key_configured': gemini_api_key_configured,
                    'gemini_api_key': gemini_api_key_value,
                    'error': 'La contraseña actual es incorrecta.'
                })
            
            # Verificar que las nuevas contraseñas coincidan
            if nueva_contrasena != confirmar_nueva_contrasena:
                return render(request, 'usuario.html', {
                    'usuario': usuario,
                    'gemini_api_key_configured': gemini_api_key_configured,
                    'gemini_api_key': gemini_api_key_value,
                    'error': 'Las nuevas contraseñas no coinciden.'
                })
            
        try:
            usuario.nombre = nombre
            usuario.token_ckan = token_ckan
            usuario.gemini_api_key = clave_gemini_guardada
            update_fields = ['nombre', 'token_ckan', 'gemini_api_key']
            if cambiar_contrasena:
                usuario.contrasena = make_password(nueva_contrasena)
                update_fields.append('contrasena')
            usuario.save(update_fields=update_fields)
        except DatabaseError as e:
            return render(request, 'usuario.html', {
                'usuario': usuario,
                'gemini_api_key_configured': gemini_api_key_configured,
                'gemini_api_key': gemini_api_key_value,
                'error': f'Error al actualizar: {str(e)}'
            })
        
        # Actualizar sesión si cambió el nombre
        request.session['user_name'] = nombre
        
        # Redirigir a inicio con mensaje de éxito
        return redirect('inicio')
    
    # GET request
    return render(request, 'usuario.html', {
        'usuario': usuario,
        'gemini_api_key_configured': gemini_api_key_configured,
        'gemini_api_key': gemini_api_key_value,
        'error': gemini_api_key_error,
    })


@require_POST
def eliminar_cuenta(request):
    """Vista para eliminar cuenta de usuario y todos sus datos."""
    # Verificar autenticación
    user_id = request.session.get('user_id')
    if not user_id:
        return redirect('login')
    
    # Obtener contraseña de confirmación
    contrasena_confirmacion = request.POST.get('contrasena_confirmacion', '').strip()
    
    if not contrasena_confirmacion:
        # Volver a perfil con error
        try:
            usuario = Usuario.objects.get(id_usuario=user_id)
            return render(request, 'usuario.html', {
                'usuario': usuario,
                'error': 'Debes introducir tu contraseña para eliminar la cuenta.'
            })
        except Usuario.DoesNotExist:
            return redirect('login')
    
    # Verificar contraseña
    try:
        usuario = Usuario.objects.get(id_usuario=user_id)
        if not check_password(contrasena_confirmacion, usuario.contrasena):
            return render(request, 'usuario.html', {
                'usuario': usuario,
                'error': 'Contraseña incorrecta. No se puede eliminar la cuenta.'
            })
    except Usuario.DoesNotExist:
        return redirect('login')
    
    # Eliminar usuario y todos sus datos
    try:
        Usuario.objects.filter(id_usuario=user_id).delete()
    except DatabaseError as e:
        # En caso de error, volver con mensaje
        return render(request, 'usuario.html', {
            'usuario': usuario,
            'error': f'Error al eliminar la cuenta: {str(e)}'
        })
    
    # Limpiar sesión y redirigir a login
    request.session.flush()
    return redirect('login')
