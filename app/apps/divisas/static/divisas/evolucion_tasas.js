(() => {
    const area = document.querySelector('[data-evolucion-area]');
    const lienzo = area.querySelector('canvas');
    const ctx = lienzo.getContext('2d');
    if (!ctx) return;

    const controles = document.querySelector('[data-evolucion-controles]');
    const mostrarBase = controles.querySelector('[data-tasas-base]');
    const leyendaBase = controles.querySelector('[data-leyenda-base]');
    const datos = JSON.parse(document.getElementById('evolucion-tasas-datos').textContent);
    const fecha = new Intl.DateTimeFormat('es-PY', {day: '2-digit', month: '2-digit', timeZone: datos.zona});
    const importe = new Intl.NumberFormat('es-PY', {maximumFractionDigits: 4});
    const inicio = Date.parse(datos.inicio);
    const fin = Date.parse(datos.fin);
    const puntos = datos.puntos.map(punto => ({...punto, instante: Date.parse(punto.fecha)}));
    const series = [
        {campo: 'compra', color: '#6d28d9'},
        {campo: 'venta', color: '#08786d'},
        {campo: 'baseCompra', color: '#6d28d9', esBase: true},
        {campo: 'baseVenta', color: '#08786d', esBase: true},
    ];

    function dibujar() {
        const ancho = area.clientWidth;
        const alto = area.clientHeight;
        if (!ancho || !alto) return;
        const escala = Math.min(window.devicePixelRatio || 1, 2, 4096 / ancho, 4096 / alto);
        lienzo.width = Math.max(1, Math.round(ancho * escala));
        lienzo.height = Math.max(1, Math.round(alto * escala));
        ctx.setTransform(lienzo.width / ancho, 0, 0, lienzo.height / alto, 0, 0);
        ctx.font = '12px system-ui, sans-serif';

        const visibles = series.filter(serie => !serie.esBase || mostrarBase.checked);
        let minimo = Infinity;
        let maximo = -Infinity;
        for (const punto of puntos) {
            for (const {campo} of visibles) {
                if (punto[campo] === null) continue;
                const tasa = Number(punto[campo]);
                minimo = Math.min(minimo, tasa);
                maximo = Math.max(maximo, tasa);
            }
        }
        const margen = (maximo - minimo || Math.abs(maximo) || 1) * 0.1;
        const arriba = 16;
        const abajo = alto - 30;
        const niveles = [...new Set([minimo, (minimo + maximo) / 2, maximo])];
        const izquierda = Math.max(...niveles.map(valor => ctx.measureText(importe.format(valor)).width)) + 14;
        const derecha = Math.max(izquierda, ancho - 16);
        const x = instante => izquierda + ((instante - inicio) / (fin - inicio)) * (derecha - izquierda);
        const y = tasa => abajo - ((tasa - minimo + margen) / (maximo - minimo + 2 * margen)) * (abajo - arriba);

        ctx.textBaseline = 'middle';
        ctx.textAlign = 'right';
        ctx.fillStyle = '#334155';
        ctx.strokeStyle = '#e2e8f0';
        for (const nivel of niveles) {
            const altura = y(nivel);
            ctx.beginPath();
            ctx.moveTo(izquierda, altura);
            ctx.lineTo(derecha, altura);
            ctx.stroke();
            ctx.fillText(importe.format(nivel), izquierda - 8, altura);
        }
        const fechaInicial = fecha.format(inicio);
        const fechaFinal = fecha.format(fin);
        ctx.textAlign = 'left';
        ctx.fillText(fechaInicial, izquierda, abajo + 17);
        if (fechaInicial !== fechaFinal) {
            ctx.textAlign = 'right';
            ctx.fillText(fechaFinal, derecha, abajo + 17);
        }

        for (const {campo, color, esBase} of visibles) {
            ctx.strokeStyle = color;
            ctx.lineWidth = esBase ? 1.5 : 2.5;
            ctx.setLineDash(esBase ? [5, 4] : []);
            ctx.beginPath();
            let anterior = null;
            for (const punto of puntos) {
                const posicion = x(punto.instante);
                if (anterior !== null) ctx.lineTo(posicion, y(anterior));
                if (punto[campo] !== null) {
                    const altura = y(Number(punto[campo]));
                    if (anterior === null) ctx.moveTo(posicion, altura);
                    else ctx.lineTo(posicion, altura);
                }
                anterior = punto[campo];
            }
            ctx.stroke();
        }
    }

    mostrarBase.addEventListener('change', () => {
        leyendaBase.hidden = !mostrarBase.checked;
        dibujar();
    });
    controles.hidden = false;
    area.hidden = false;
    dibujar();
    new ResizeObserver(dibujar).observe(area);
})();
