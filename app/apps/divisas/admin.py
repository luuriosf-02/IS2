from django.contrib import admin
from .models import Moneda, TasaCambio, Notificacion
from .services import guardar_version

@admin.register(Moneda)
class MonedaAdmin(admin.ModelAdmin):
    list_display = ('codigo', 'nombre', 'simbolo', 'activa', 'fecha_creacion')
    list_filter = ('activa',)
    search_fields = ('codigo', 'nombre')

@admin.register(TasaCambio)
class TasaCambioAdmin(admin.ModelAdmin):
    list_display = ('moneda', 'tasa_compra', 'tasa_venta', 'fecha_actualizacion', 'usuario_modificador')
    list_filter = ('moneda', 'fecha_actualizacion')
    search_fields = ('moneda__codigo', 'moneda__nombre')
    readonly_fields = ('usuario_modificador',)

    def get_readonly_fields(self, request, obj=None):
        return (*self.readonly_fields, 'moneda') if obj else self.readonly_fields

    def save_model(self, request, obj, form, change):
        if not change or form.has_changed():
            guardar_version(obj, request.user)

@admin.register(Notificacion)
class NotificacionAdmin(admin.ModelAdmin):
    list_display = ('usuario', 'titulo', 'leida', 'fecha_creacion')
    list_filter = ('leida', 'fecha_creacion')
    search_fields = ('usuario__username', 'titulo', 'mensaje')
