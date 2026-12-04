from django.urls import path

from . import views
from .reportes import reporte_transacciones


app_name = "transacciones"

urlpatterns = [
    path("reportes/", reporte_transacciones, name="reporte"),
    path("reportes/ganancias/", reporte_transacciones, {"ganancias": True}, name="ganancias"),
    path("historial/", views.historial_transacciones, name="historial"),
    path("crear/", views.crear_transaccion, name="crear"),
]
