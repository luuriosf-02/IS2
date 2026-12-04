const graficoGanancias = document.querySelector('[data-ganancias-linea]');
const areaGanancias = document.querySelector('[data-ganancias-area]');
const datosGanancias = JSON.parse(document.getElementById('ganancias-serie-diaria').textContent);
const puntosGanancias = datosGanancias.map(({ dia, total }) => ({
    instante: Date.parse(dia),
    total: total === null ? null : Number(total),
}));

const contextoGanancias = graficoGanancias.getContext('2d');
if (contextoGanancias) {
    const estilo = getComputedStyle(graficoGanancias);
    const colorLinea = estilo.getPropertyValue('--color-primary-700').trim();
    const colorTexto = estilo.getPropertyValue('--color-neutral-700').trim();
    const colorCuadricula = estilo.getPropertyValue('--color-neutral-200').trim();
    const fechaCorta = new Intl.DateTimeFormat('es-PY', { day: '2-digit', month: '2-digit', timeZone: 'UTC' });
    const montoCorto = new Intl.NumberFormat('es-PY', { notation: 'compact', maximumFractionDigits: 1 });
    const minimo = puntosGanancias.reduce((valor, punto) => Math.min(valor, punto.total ?? 0), 0);
    const maximo = puntosGanancias.reduce((valor, punto) => Math.max(valor, punto.total ?? 0), 0);
    const primero = puntosGanancias[0].instante;
    const ultimo = puntosGanancias[puntosGanancias.length - 1].instante;

    function dibujarGanancias() {
        const ancho = areaGanancias.clientWidth;
        const alto = areaGanancias.clientHeight;
        if (!ancho || !alto) return;

        const escala = Math.min(window.devicePixelRatio || 1, 2, 4096 / ancho, 4096 / alto);
        const pixelesAncho = Math.max(1, Math.round(ancho * escala));
        const pixelesAlto = Math.max(1, Math.round(alto * escala));
        graficoGanancias.width = pixelesAncho;
        graficoGanancias.height = pixelesAlto;
        const ctx = contextoGanancias;
        ctx.setTransform(pixelesAncho / ancho, 0, 0, pixelesAlto / alto, 0, 0);
        ctx.font = '12px system-ui, sans-serif';

        const niveles = [...new Set([minimo, 0, maximo])];
        const izquierda = Math.max(...niveles.map(valor => ctx.measureText(montoCorto.format(valor)).width)) + 14;
        const derecha = Math.max(izquierda, ancho - 18);
        const arriba = 16;
        const abajo = alto - 28;
        const x = instante => primero === ultimo
            ? (izquierda + derecha) / 2
            : izquierda + ((instante - primero) / (ultimo - primero)) * (derecha - izquierda);
        const y = valor => abajo - ((valor - minimo) / (maximo - minimo || 1)) * (abajo - arriba);

        ctx.textBaseline = 'middle';
        ctx.textAlign = 'right';
        ctx.fillStyle = colorTexto;
        ctx.strokeStyle = colorCuadricula;
        for (const nivel of niveles) {
            const altura = y(nivel);
            ctx.beginPath();
            ctx.moveTo(izquierda, altura);
            ctx.lineTo(derecha, altura);
            ctx.stroke();
            ctx.fillText(montoCorto.format(nivel), izquierda - 8, altura);
        }

        ctx.textAlign = primero === ultimo ? 'center' : 'left';
        ctx.fillText(fechaCorta.format(primero), x(primero), abajo + 17);
        if (primero !== ultimo) {
            ctx.textAlign = 'right';
            ctx.fillText(fechaCorta.format(ultimo), x(ultimo), abajo + 17);
        }

        ctx.strokeStyle = colorLinea;
        ctx.lineWidth = 2;
        ctx.beginPath();
        let continuarLinea = false;
        for (const punto of puntosGanancias) {
            if (punto.total === null) {
                continuarLinea = false;
                continue;
            }
            const posicion = x(punto.instante);
            if (continuarLinea) ctx.lineTo(posicion, y(punto.total));
            else ctx.moveTo(posicion, y(punto.total));
            continuarLinea = true;
        }
        ctx.stroke();

        ctx.textAlign = 'center';
        for (const punto of puntosGanancias) {
            const posicion = x(punto.instante);
            if (punto.total === null) {
                ctx.fillStyle = colorTexto;
                ctx.fillText('×', posicion, y(0) - 7);
                continue;
            }
            ctx.fillStyle = colorLinea;
            ctx.beginPath();
            ctx.arc(posicion, y(punto.total), 2.5, 0, Math.PI * 2);
            ctx.fill();
        }
    }

    areaGanancias.hidden = false;
    dibujarGanancias();
    new ResizeObserver(dibujarGanancias).observe(areaGanancias);
}
