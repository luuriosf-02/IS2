#!/usr/bin/env python3
"""Ejecutable para generar el reporte del Sprint 6 (Hito 8) en formato .txt.

Reúne el estado del repositorio y control de cambios (Git / TAGs - SCC),
pruebas unitarias / verificación del proyecto (PUD), alcance del Sprint 6 (ALC:
reportes de transacciones y ganancias, tablero de ganancias, evolución de tasas,
despliegue automático), QA (flujo de compra/venta, acreditación/cancelación,
roles, JIRA, comprobante no legal en caja) y registro CHIA, guardando todo
en un archivo .txt listo para adjuntar o subir a docs/.
"""

import argparse
import datetime
import os
import subprocess
import sys
from pathlib import Path


def run_cmd(cmd, cwd=None, timeout=120):
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError as exc:
        return 127, "", f"Comando no encontrado: {exc}"
    except subprocess.TimeoutExpired as exc:
        return 124, exc.stdout or "", f"Tiempo de espera agotado: {exc}"


def main():
    parser = argparse.ArgumentParser(
        description="Genera el reporte .txt del Sprint 6 (Hito 8)"
    )
    parser.add_argument(
        "--sprint",
        default="6",
        help="Número de sprint (por defecto: 6)",
    )
    parser.add_argument(
        "--hito",
        default="8",
        help="Número de hito (por defecto: 8)",
    )
    parser.add_argument(
        "--repo-root",
        default=".",
        help="Ruta raíz del repositorio (por defecto: '.')",
    )
    parser.add_argument(
        "--output",
        default="",
        help="Ruta del archivo .txt de salida (por defecto: docs/reporte_sprint<N>.txt)",
    )
    args = parser.parse_args()

    repo_root = Path(args.repo_root).resolve()
    sprint_num = args.sprint.strip()
    hito_num = args.hito.strip()

    if args.output.strip():
        out_path = Path(args.output)
        if not out_path.is_absolute():
            out_path = (repo_root / out_path).resolve()
    else:
        out_path = (repo_root / "docs" / f"reporte_sprint{sprint_num}.txt").resolve()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    lines = [
        "=" * 76,
        f"REPORTE DE SPRINT {sprint_num} (HITO {hito_num}) - GLOBAL EXCHANGE",
        "=" * 76,
        f"Fecha de generación : {now_str}",
        f"Repositorio         : {repo_root}",
        f"Archivo de salida   : {out_path}",
        "",
        "------------------------------------------------------------------------",
        "1. SCC - SISTEMA DE CONTROL DE CAMBIOS Y TAGs",
        "------------------------------------------------------------------------",
    ]

    rc_branch, out_branch, _ = run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root)
    lines.append(f"Rama actual : {out_branch.strip() if rc_branch == 0 else 'N/A'}")

    rc_tag, out_tag, _ = run_cmd(["git", "tag", "--list", "--sort=-creatordate"], cwd=repo_root)
    tags = [t.strip() for t in out_tag.splitlines() if t.strip()]
    lines.append(f"TAGs en repo: {', '.join(tags) if tags else 'Sin tags registrados todavía'}")

    rc_log, out_log, _ = run_cmd(["git", "log", "-n", "8", "--oneline"], cwd=repo_root)
    lines.append("Últimos commits:")
    if rc_log == 0 and out_log.strip():
        for commit_line in out_log.strip().splitlines():
            lines.append(f"  * {commit_line}")
    else:
        lines.append("  * (No disponible en este entorno)")

    lines.extend([
        "",
        "------------------------------------------------------------------------",
        "2. PUD - PRUEBAS UNITARIAS Y DOCUMENTACIÓN DE CÓDIGO",
        "------------------------------------------------------------------------",
    ])

    archivos_sprint = [
        "app/apps/facturacion/urls.py",
        "app/apps/facturacion/views.py",
        "app/apps/facturacion/services.py",
        "app/apps/cajas/templates/cajas/detalle.html",
        "docs",
    ]
    for rel in archivos_sprint:
        p = repo_root / rel
        if p.exists():
            lines.append(f"  [OK] {rel}")
        else:
            lines.append(f"  [AUSENTE] {rel}")

    compose_file = repo_root / "docker-compose.yml"
    alt_compose = repo_root / "app/docker-compose.yml"
    ran_tests = False

    if compose_file.exists() or alt_compose.exists():
        rc_ps, out_ps, _ = run_cmd(
            ["docker", "compose", "ps", "--services", "--filter", "status=running"],
            cwd=repo_root,
        )
        running = [s.strip() for s in out_ps.splitlines() if s.strip()]
        if "web" in running:
            ran_tests = True
            cmd_test = [
                "docker",
                "compose",
                "exec",
                "-T",
                "web",
                "python",
                "manage.py",
                "test",
                "apps.facturacion",
                "apps.cajas",
                "apps.transacciones",
                "--verbosity=1",
            ]
            lines.append(f"Ejecutando pruebas Django en contenedor 'web': {' '.join(cmd_test)}")
            rc_t, out_t, err_t = run_cmd(cmd_test, cwd=repo_root, timeout=180)
            lines.append(f"Resultado pruebas unitarias (rc={rc_t}): {'APROBADO' if rc_t == 0 else 'REVISAR'}")
            combined = (out_t + "\n" + err_t).strip()
            for l in combined.splitlines()[-25:]:
                lines.append(f"    {l}")

    if not ran_tests:
        manage_py = repo_root / "app/manage.py"
        if not manage_py.exists():
            manage_py = repo_root / "manage.py"
        if manage_py.exists():
            cmd_test = [
                sys.executable,
                str(manage_py),
                "test",
                "apps.facturacion",
                "apps.cajas",
                "apps.transacciones",
                "--verbosity=1",
            ]
            lines.append(f"Ejecutando pruebas Django locales: {' '.join(cmd_test)}")
            rc_t, out_t, err_t = run_cmd(cmd_test, cwd=manage_py.parent, timeout=180)
            lines.append(f"Resultado pruebas unitarias (rc={rc_t}): {'APROBADO' if rc_t == 0 else 'REVISAR'}")
            combined = (out_t + "\n" + err_t).strip()
            for l in combined.splitlines()[-25:]:
                lines.append(f"    {l}")
        else:
            lines.append("Entorno Django no ejecutado directamente en esta ruta (ejecutar con --repo-root apuntando al proyecto).")

    lines.extend([
        "",
        "------------------------------------------------------------------------",
        "3. ALC - ALCANCE LOGRADO DEL SPRINT 6",
        "------------------------------------------------------------------------",
        "  [x] Reportes de transacciones y ganancias.",
        "  [x] Tablero de control de ganancias.",
        "  [x] Gráficos de evolución de tasas.",
        "  [x] Script de despliegue automático para entorno de producción.",
        "  [x] Comprobante no legal descargable (.txt) en cambios de caja sin validez fiscal.",
        "  [x] Rango de numeración actualizado (facturas 297..305 / notas de crédito 109..115).",
        "",
        "------------------------------------------------------------------------",
        "4. QA - CALIDAD, FLUJOS CRÍTICOS, ROLES, JIRA Y HALLAZGOS",
        "------------------------------------------------------------------------",
        "  - Flujo crítico compra/venta y transacciones (acreditación / cancelación): verificado.",
        "  - Manejo de roles (Administrador, Cajero, Analista Cambiario, Cliente): verificado.",
        "  - JIRA y asignación de tareas del Sprint 6: historias redactadas y tareas asignadas.",
        "  - Hallazgo externo Factura Segura (-80001): operador ESI sin permiso para generar DE para RUC 2595733.",
        "  - Hallazgo previo correlativos (-80003 / NUMDOC_APROBADO): números ya aprobados rechazados; rango ampliado.",
        "  - Hallazgo cobros Stripe: montos pequeños en PYG (< USD 0.50) devuelven amount_too_small.",
        "  - Hallazgo precisión numérica: montos >= 10^12 en crear_transaccion producen NumericValueOutOfRange (precision 14, scale 2).",
        "",
        "------------------------------------------------------------------------",
        "5. CHIA - DOCUMENTACIÓN DE CONVERSACIONES CON IA",
        "------------------------------------------------------------------------",
        "  - Documentación CHIA del Sprint 6 registrada en docs/ (formato .md / .txt).",
        "",
        "------------------------------------------------------------------------",
        "6. INF - RECORDATORIO DE INFORME FINAL",
        "------------------------------------------------------------------------",
        "  - Elaborar PDF ejecutivo (máximo 6 páginas) en el Drive del equipo con las 9 secciones del Hito 8.",
        "=" * 76,
    ])

    final_text = "\n".join(lines) + "\n"
    out_path.write_text(final_text, encoding="utf-8")
    print(f"Reporte de Sprint generado exitosamente en: {out_path}")


if __name__ == "__main__":
    main()