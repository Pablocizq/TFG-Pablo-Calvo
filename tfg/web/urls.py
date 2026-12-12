from django.urls import path
from . import views

urlpatterns = [
    path('login/', views.login_view, name='login'),
    path('register/', views.register_view, name='register'),
    path('logout/', views.logout_view, name='logout'),
    path('usuario/', views.perfil_usuario, name='perfil_usuario'),
    path('usuario/eliminar/', views.eliminar_cuenta, name='eliminar_cuenta'),
    path('inicio/', views.inicio, name='inicio'),
    path('dataset/<str:pk>/delete/', views.dataset_delete, name='dataset_delete'),
    path('dataset/<str:pk>/dcat.ttl/', views.descargar_dcat_ckan, name='descargar_dcat_ckan'),
    path('dataset/<str:pk>/', views.visualizar, name='visualizar'),
    path('dataset/<str:pk>/editar/', views.editar_metadatos, name='editar_metadatos'),
    path('crear-conjunto/', views.crear_conjunto, name='crear_conjunto'),
    path('metadatos/', views.metadatos, name='metadatos'),
    path('api/extract-metadata/', views.extract_metadata_api, name='extract_metadata_api'),
    path('metadatos/turtle/', views.generar_turtle, name='generar_turtle'),
    path('inferir/', views.inferir, name='inferir'),
    path('ckan/proxy/', views.ckan_proxies, name='ckan_proxies'),
    path('ckan/publish/', views.publish_to_ckan, name='publish_to_ckan'),
    path('api/extract-properties/', views.extract_properties_api, name='extract_properties_api'),
    path('api/generate-title/', views.generate_title_with_ai, name='generate_title_with_ai'),
    path('api/generate-metadata/', views.generate_metadata_with_ai, name='generate_metadata_with_ai'),
    path('api/profile/gemini-key/', views.reveal_gemini_api_key, name='reveal_gemini_api_key'),
]
