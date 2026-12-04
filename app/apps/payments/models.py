from django.db import models

from apps.clientes.models import Cliente


class MedioPago(models.Model):
    """
    Representa un medio de pago registrado por un cliente.

    Almacena datos identificativos como el tipo, la marca,
    los últimos cuatro dígitos y el vencimiento. No almacena
    el número completo de la tarjeta ni el código CVV.
    """
    TIPO_CHOICES = [
        ("TARJETA", "Tarjeta"),
        ("CREDITO", "Tarjeta de crédito"),
        ("DEBITO", "Tarjeta de débito"),
        ("BILLETERA", "Billetera electrónica"),
        ("BANCO", "Cuenta bancaria"),
        ("LINK", "Stripe Link"),
    ]

    MARCA_CHOICES = [
        ("VISA", "Visa"),
        ("MASTERCARD", "Mastercard"),
        ("AMEX", "American Express"),
        ("OTRA", "Otra"),
    ]

    cliente = models.ForeignKey(
        Cliente,
        on_delete=models.PROTECT,
        related_name="medios_pago",
        verbose_name="Cliente",
    )

    stripe_payment_method_id = models.CharField(
        max_length=255,
        unique=True,
        null=True,
        blank=True,
        verbose_name="Identificador del método en Stripe",
    )

    tipo = models.CharField(
        max_length=20,
        choices=TIPO_CHOICES,
        verbose_name="Tipo de medio de pago",
    )

    alias = models.CharField(
        max_length=100,
        verbose_name="Alias",
        help_text="Ejemplo: Tarjeta personal",
    )

    titular = models.CharField(
        max_length=150,
        verbose_name="Nombre del titular",
    )

    marca = models.CharField(
        max_length=20,
        choices=MARCA_CHOICES,
        verbose_name="Marca",
    )

    ultimos_cuatro = models.CharField(
        max_length=4,
        verbose_name="Últimos cuatro dígitos",
    )

    mes_vencimiento = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        verbose_name="Mes de vencimiento",
    )

    anio_vencimiento = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        verbose_name="Año de vencimiento",
    )

    predeterminado = models.BooleanField(
        default=False,
        verbose_name="Medio predeterminado",
    )

    activo = models.BooleanField(
        default=True,
        verbose_name="Activo",
    )

    fecha_creacion = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Fecha de creación",
    )

    fecha_modificacion = models.DateTimeField(
        auto_now=True,
        verbose_name="Fecha de modificación",
    )

    def __str__(self):
        if self.tipo == "LINK":
            return self.alias or "Stripe Link"
        return (
            f"{self.get_marca_display()} "
            f"terminada en {self.ultimos_cuatro}"
        )

    class Meta:
        ordering = ["-predeterminado", "-fecha_creacion"]
        verbose_name = "Medio de pago"
        verbose_name_plural = "Medios de pago"


class ClienteStripeCustomer(models.Model):
    cliente = models.OneToOneField(
        Cliente,
        on_delete=models.CASCADE,
        related_name="stripe_customer_link",
    )
    stripe_customer_id = models.CharField(max_length=255, unique=True)