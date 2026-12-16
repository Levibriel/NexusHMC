// app/static/js/horahora.js
let chartCaexVsTon = null;
let chartAsarcoTimeline = null;
let chartFleetHourlyKpi = null;
let materialChartInstance = null;
let horahoraRefreshTimer = null;
let headerListenersBound = false;
let horahoraActiveTab = 'monitoreo';
let kpiFlotasCache = null;
let kpiFlotasCacheKey = '';
let kpiSelectedFleet = 'CAEX';
let kpiSelectedEquip = 'ALL';

function obtenerFechaLocalYYYYMMDD() {
    const ahora = new Date();
    const yyyy = ahora.getFullYear();
    const mm = String(ahora.getMonth() + 1).padStart(2, '0');
    const dd = String(ahora.getDate()).padStart(2, '0');
    return `${yyyy}-${mm}-${dd}`;
}

function setCargando(estado) {
    const btnText = document.getElementById('btn-load-text');
    const btnIcon = document.getElementById('btn-load-icon');
    const btn = document.getElementById('btn-load-data');
    const bar = document.getElementById('top-progress-bar');
    const viewEl = document.getElementById('view-monitoreo');
    if (window.UIUtils && viewEl) {
        window.UIUtils.toggleSkeleton(viewEl, estado, 'horahora');
    }

    if (estado) {
        if (btn) btn.disabled = true;
        if (btnText) btnText.textContent = 'Cargando...';
        if (btnIcon) {
            btnIcon.setAttribute('data-lucide', 'loader-2');
            btnIcon.classList.add('animate-spin');
        }
        if (bar) {
            bar.classList.remove('opacity-0');
            bar.style.width = '70%';
        }
    } else {
        if (btn) btn.disabled = false;
        if (btnText) btnText.textContent = 'Cargar';
        if (btnIcon) {
            btnIcon.setAttribute('data-lucide', 'refresh-cw');
            btnIcon.classList.remove('animate-spin');
        }
        if (bar) {
            bar.style.width = '100%';
            setTimeout(() => {
                bar.classList.add('opacity-0');
                bar.style.width = '0%';
            }, 300);
        }
    }
    if (typeof lucide !== 'undefined') lucide.createIcons();
}

async function loadShiftData() {
    const dateInput = document.getElementById('query-date')?.value || obtenerFechaLocalYYYYMMDD();
    const shiftInput = document.getElementById('query-shift')?.value || 'A';
    setCargando(true);

    try {
        const data = await API.getBalance(dateInput, shiftInput);

        actualizarCabecera(dateInput, data.semana);
        refrescarModalFlotaActivo();
        const nuevaClaveKpi = `${dateInput}|${shiftInput}`;
        if (kpiFlotasCacheKey !== nuevaClaveKpi) {
            kpiFlotasCache = null;
            kpiFlotasCacheKey = '';
        }
        if (horahoraActiveTab === 'kpis') {
            cargarKpiFlotasHora(true);
        }

        const lastDbEl = document.getElementById('last-db-update');
        if (lastDbEl) lastDbEl.textContent = data.ultima_actualizacion;

        const k = data.kpis;
        const signoProy = k.desvio_proyeccion >= 0 ? '+' : '';

        // Tarjeta 1: Acumulado a la Hora, Minado, Remanejo y Metas
        const card1Title = document.getElementById('card-accumulated-title');
        const card1H3 = document.getElementById('card-accumulated-ton');
        const elPlanTurno = document.getElementById('card-plan-turno');
        const elPlanMensual = document.getElementById('card-plan-mensual');
        const labelPlanTurno = document.getElementById('card-label-plan-turno');
        const elMinado = document.getElementById('card-minado-ton');
        const elRemanejo = document.getElementById('card-remanejo-ton');

        if (elMinado) {
            elMinado.textContent = fmt(
                k.ton_real_minado !== undefined
                    ? k.ton_real_minado
                    : k.ton_real_acum - (k.ton_real_remanejo || 0)
            );
        }
        if (elRemanejo) {
            elRemanejo.textContent = fmt(k.ton_real_remanejo || 0);
        }
        if (labelPlanTurno) {
            labelPlanTurno.textContent =
                shiftInput === 'BOTH' || shiftInput === 'INTER'
                    ? 'Plan Movido Día: '
                    : 'Plan Movido Turno: ';
        }
        if (card1Title) {
            card1Title.textContent =
                data.estado_operacional === 'CERRADO'
                    ? `MOVIDO TOTAL REAL CIERRE (${k.total_horas}H CERRADAS)`
                    : `MOVIDO ACUMULADO HORA (H${k.horas_transcurridas} de ${k.total_horas}H)`;
        }
        if (card1H3) {
            card1H3.textContent = `${fmt(k.ton_real_acum)} / ${fmt(k.ton_plan_hora)} Ton`;
        }

        const elDiff = document.getElementById('card-accumulated-diff');
        if (elDiff) {
            const desvio = k.desvio_hora !== undefined ? k.desvio_hora : 0;
            const signo = desvio >= 0 ? '+' : '';
            elDiff.className =
                desvio >= 0
                    ? 'text-xs font-bold text-emerald-600 dark:text-emerald-400'
                    : 'text-xs font-bold text-rose-600 dark:text-rose-400';
            elDiff.textContent = `(${signo}${fmt(desvio)} Ton)`;
        }

        if (elPlanTurno) elPlanTurno.textContent = fmt(k.meta_total);
        if (elPlanMensual) {
            elPlanMensual.textContent = fmt(k.meta_plan_mensual || k.meta_total);
        }

        // Aviso no bloqueante cuando la fecha consultada no tiene plan cargado
        let bannerSinPlan = document.getElementById('horahora-sin-plan-banner');
        if (data.sin_plan) {
            if (!bannerSinPlan && card1Title) {
                const grid = card1Title.closest('.grid');
                if (grid && grid.parentNode) {
                    bannerSinPlan = document.createElement('div');
                    bannerSinPlan.id = 'horahora-sin-plan-banner';
                    bannerSinPlan.className = 'mb-3 rounded-xl border border-amber-200 bg-amber-50 dark:border-amber-800/60 dark:bg-amber-950/30 px-3.5 py-2 text-xs font-medium text-amber-800 dark:text-amber-200 flex items-center gap-2';
                    bannerSinPlan.textContent = 'No existe plan cargado para estas fechas. Mostrando solo datos reales con valores planificados en 0.';
                    grid.parentNode.insertBefore(bannerSinPlan, grid);
                }
            }
            if (bannerSinPlan) bannerSinPlan.classList.remove('hidden');
        } else if (bannerSinPlan) {
            bannerSinPlan.classList.add('hidden');
        }

        // Tarjeta 2: Proyectado Turno
        const tituloCard2 = document.getElementById('card-proj-title');
        const h3Proy = document.getElementById('card-proj-ton');
        const badgeProy = document.getElementById('card-proj-badge');

        if (tituloCard2 && h3Proy && badgeProy) {
            if (data.estado_operacional === 'CERRADO') {
                tituloCard2.textContent = 'RESULTADO FINAL TURNO (CERRADO)';
                h3Proy.textContent = `${fmt(k.proyeccion)} Ton`;
                badgeProy.textContent = `Final: ${fmt(k.cumpl_proyeccion)}% (${signoProy}${fmt(k.desvio_proyeccion)} Ton)`;
            } else if (data.estado_operacional === 'FUTURO') {
                tituloCard2.textContent = 'PROYECCIÓN TURNO (PENDIENTE)';
                h3Proy.textContent = '0 Ton';
                badgeProy.textContent = 'Sin Iniciar';
            } else {
                tituloCard2.textContent = 'PROYECTADO AL CIERRE (SIC)';
                h3Proy.textContent = `${fmt(k.proyeccion)} Ton`;
                const d = k.proyeccion_detalle;
                if (d && d.cuello_botella) {
                    h3Proy.title = `Limitado por ${d.cuello_botella} | Ritmo proy: ${fmt(d.ritmo_proyectado_hr)} t/h | Carguío: ${fmt(d.cap_carguio_hr)} t/h | Transp.: ${fmt(d.cap_transporte_hr)} t/h | Rest: ${d.horas_restantes} h`;
                } else {
                    h3Proy.title = '';
                }
                badgeProy.textContent = `${signoProy}${fmt(k.desvio_proyeccion)} Ton (${fmt(k.cumpl_proyeccion)}%)`;
            }
            badgeProy.className = `text-[10px] font-bold px-1.5 py-0.5 rounded ${
                k.cumpl_proyeccion >= 100
                    ? 'text-emerald-700 bg-emerald-100 dark:text-emerald-400 dark:bg-emerald-950/40'
                    : 'text-rose-700 bg-rose-100 dark:text-rose-400 dark:bg-rose-950/40'
            }`;
        }

        // Tarjeta 4: Movimiento Acumulado (Semana y Mes)
        const card4Title = document.getElementById('card4-title');
        const card4Semanal = document.getElementById('card4-semanal-val');
        const card4Mensual = document.getElementById('card4-mensual-val');
        const card4Badge = document.getElementById('card4-cumplimiento-badge');

        if (card4Semanal && card4Mensual && k) {
            if (card4Title && k.semana_tag) {
                card4Title.textContent = `MOVIMIENTO ACUMULADO F15B (${k.semana_tag})`;
            }
            card4Semanal.textContent = `${fmt(k.ton_real_semana || 0)} / ${fmt(k.ton_plan_semana || 0)} Ton`;
            card4Mensual.textContent = `${fmt(k.ton_real_mes || 0)} / ${fmt(k.ton_plan_mes || 0)} Ton`;

            if (card4Badge) {
                const cumpl = k.cumpl_mes || 0;
                card4Badge.textContent = `${fmt(cumpl)}%`;
                card4Badge.className = `font-bold text-[11px] px-1.5 py-0.5 rounded ${
                    cumpl >= 100
                        ? 'text-emerald-700 bg-emerald-100 dark:text-emerald-400 dark:bg-emerald-950/40'
                        : 'text-rose-700 bg-rose-100 dark:text-rose-400 dark:bg-rose-950/40'
                }`;
            }
        }

        renderSeagullChart(data.horas_labels, data.plan_series, data.real_series);
        renderMaterialHourlyChart(data.horas_labels, data.material_series);

        // Carga en paralelo de tablas y estado de flota
        await Promise.all([
            cargarTablaCarguioSIC(dateInput, shiftInput),
            cargarTablaTransporteSIC(dateInput, shiftInput),
            cargarEstadoFlotaTarjeta3(dateInput, shiftInput),
        ]);
    } catch (err) {
        console.error('Error al cargar datos del turno:', err);
    } finally {
        setCargando(false);
    }
}

async function cargarEstadoFlotaTarjeta3(dateInput, shiftInput) {
    try {
        const resFlota = await API.getFleetStatus(dateInput, shiftInput);
        if (resFlota.status === 'ok' && resFlota.data) {
            const f = resFlota.data;
            const elCaex = document.getElementById('card3-caex-status');
            const elCarg = document.getElementById('card3-loading-status');
            const elMant = document.getElementById('card3-mantencion-count');
            if (elCaex) elCaex.textContent = `${f.caex_disponibles} / ${f.caex_total}`;
            if (elCarg) elCarg.textContent = `${f.cargadores_disponibles} / ${f.cargadores_total}`;
            if (elMant) elMant.textContent = `${f.fuera_servicio} Equipos`;
        }
    } catch (err) {
        console.error('Error al obtener flota FMS:', err);
    }
}

function actualizarCabecera(fechaStr, semanaTag) {
    const meses = [
        'Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio',
        'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre',
    ];
    const dias = [
        'Domingo', 'Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado',
    ];
    const [anio, mes, dia] = fechaStr.split('-').map(Number);
    const nombreMes = meses[mes - 1] || '';
    const fechaObj = new Date(anio, mes - 1, dia);
    const nombreDia = dias[fechaObj.getDay()] || '';

    const tituloFechaEl = document.getElementById('horahora-titulo-fecha');
    if (tituloFechaEl && nombreDia && nombreMes) {
        tituloFechaEl.textContent = ` \u2014 ${nombreDia} ${String(dia).padStart(2, '0')} de ${nombreMes} de ${anio}`;
    }

    const badgePeriodo = document.getElementById('header-periodo-badge');
    if (badgePeriodo) {
        badgePeriodo.textContent = `Fase 15 B • ${nombreMes} ${anio} (${semanaTag})`;
    }
}

function renderSeagullChart(labels, planData, realData) {
    const canvas = document.getElementById('seagullChart');
    if (!canvas) return;

    if (seagullChartInstance) {
        seagullChartInstance.destroy();
        seagullChartInstance = null;
    }

    const ctx = canvas.getContext('2d');
    const isDark = document.documentElement.classList.contains('dark');

    const responsiveDataLabelsPlugin = {
        id: 'responsiveDataLabelsPlugin',
        afterDatasetsDraw(chart) {
            const { ctx: chartCtx } = chart;
            const isMobile = window.innerWidth < 768;
            const es24h = (chart.data.labels?.length || 0) > 12;

            chart.data.datasets.forEach((dataset, datasetIndex) => {
                const meta = chart.getDatasetMeta(datasetIndex);
                if (meta.hidden) return;

                meta.data.forEach((element, index) => {
                    if (es24h && index % 2 !== 0) return;
                    const val = dataset.data[index];
                    if (val === null || val === undefined) return;

                    const pos = element.tooltipPosition();
                    const texto = es24h ? fmt(val) : `${fmt(val)} Ton`;

                    chartCtx.save();
                    chartCtx.font = `bold ${isMobile || es24h ? '9px' : '10px'} Inter, sans-serif`;
                    const textWidth = chartCtx.measureText(texto).width;
                    const boxWidth = textWidth + 10;
                    const boxHeight = 16;
                    const posX = pos.x;
                    const posY = datasetIndex === 0 ? pos.y - 15 : pos.y + 15;

                    chartCtx.beginPath();
                    chartCtx.roundRect(posX - boxWidth / 2, posY - boxHeight / 2, boxWidth, boxHeight, 4);
                    chartCtx.fillStyle =
                        datasetIndex === 0 ? 'rgba(255, 200, 0, 0.95)' : 'rgba(11, 37, 69, 0.95)';
                    chartCtx.fill();
                    chartCtx.lineWidth = 1;
                    chartCtx.strokeStyle = datasetIndex === 0 ? '#d9a800' : '#07182E';
                    chartCtx.stroke();

                    chartCtx.fillStyle = datasetIndex === 0 ? '#07182E' : '#FFFFFF';
                    chartCtx.textAlign = 'center';
                    chartCtx.textBaseline = 'middle';
                    chartCtx.fillText(texto, posX, posY);
                    chartCtx.restore();
                });
            });
        },
    };

    seagullChartInstance = new Chart(ctx, {
        type: 'bar',
        data: {
            labels,
            datasets: [
                {
                    type: 'line',
                    label: 'Plan',
                    data: planData,
                    borderColor: '#FFC800',
                    backgroundColor: '#FFC800',
                    borderWidth: 2.5,
                    pointRadius: 4,
                    pointBackgroundColor: '#0B2545',
                    pointBorderColor: '#FFC800',
                    pointBorderWidth: 2,
                    tension: 0.2,
                    order: 1,
                },
                {
                    type: 'bar',
                    label: 'Real',
                    data: realData,
                    backgroundColor: '#0B2545',
                    borderRadius: 4,
                    order: 2,
                },
            ],
        },
        plugins: [responsiveDataLabelsPlugin],
        options: {
            responsive: true,
            maintainAspectRatio: false,
            layout: {
                padding: { top: 26, bottom: 12, left: 8, right: 8 },
            },
            plugins: {
                datalabels: { display: false },
                legend: { display: false },
                tooltip: {
                    callbacks: {
                        label: (c) =>
                            `${c.dataset.label}: ${c.raw !== null ? fmt(c.raw) + ' Ton' : 'Sin datos'}`,
                    },
                },
            },
            scales: {
                x: {
                    grid: { display: false },
                    ticks: {
                        font: {
                            family: 'Inter',
                            size: labels.length > 12 ? 9 : 10,
                            weight: '700',
                        },
                        color: (context) => {
                            const r = realData[context.index];
                            const p = planData[context.index];
                            if (r === null || r === undefined) {
                                return isDark ? '#94a3b8' : '#64748b';
                            }
                            return r >= p ? '#10b981' : '#ef4444';
                        },
                    },
                },
                y: {
                    beginAtZero: true,
                    grid: { color: isDark ? '#1e293b' : '#f1f5f9' },
                    ticks: {
                        font: { family: 'Inter', size: 10 },
                        color: '#94a3b8',
                        callback: (v) => fmt(v),
                    },
                },
            },
        },
    });
}

function renderMaterialHourlyChart(labels, matSeries) {
    const canvas = document.getElementById('materialHourlyChart');
    if (!canvas) return;

    if (materialChartInstance) {
        materialChartInstance.destroy();
        materialChartInstance = null;
    }

    const isDark = document.documentElement.classList.contains('dark');
    const ms = matSeries || {};
    const mineral = ms.mineral || [];
    const marginal = ms.marginal || [];
    const lastre = ms.lastre || [];
    const remanejo = ms.remanejo || [];
    const otros = ms.otros || [];
    const tieneOtros = otros.some((v) => v !== null && v !== undefined && Number(v) > 0);

    const legendOtros = document.getElementById('legend-material-otros');
    if (legendOtros) legendOtros.classList.toggle('hidden', !tieneOtros);

    const datasets = [
        {
            label: 'Mineral',
            data: mineral,
            backgroundColor: '#10b981',
            borderRadius: 2,
            stack: 'material',
            txtColor: '#FFFFFF',
        },
        {
            label: 'Marginal',
            data: marginal,
            backgroundColor: '#FFC800',
            borderRadius: 2,
            stack: 'material',
            txtColor: '#07182E',
        },
        {
            label: 'Lastre',
            data: lastre,
            backgroundColor: isDark ? '#1d4ed8' : '#0B2545',
            borderRadius: 2,
            stack: 'material',
            txtColor: '#FFFFFF',
        },
        {
            label: 'Remanejo',
            data: remanejo,
            backgroundColor: '#f97316',
            borderRadius: 2,
            stack: 'material',
            txtColor: '#FFFFFF',
        },
    ];

    if (tieneOtros) {
        datasets.push({
            label: 'Otros',
            data: otros,
            backgroundColor: '#8b5cf6',
            borderRadius: 2,
            stack: 'material',
            txtColor: '#FFFFFF',
        });
    }

    const materialDataLabelsPlugin = {
        id: 'materialDataLabelsPlugin',
        afterDatasetsDraw(chart) {
            const { ctx: chartCtx } = chart;
            const isMobile = window.innerWidth < 768;
            const es24h = (chart.data.labels?.length || 0) > 12;
            const totalPuntos = chart.data.labels?.length || 0;

            chartCtx.save();

            // 1. Valor dentro de cada segmento cuando quepa
            chart.data.datasets.forEach((dataset, dsIdx) => {
                const meta = chart.getDatasetMeta(dsIdx);
                if (meta.hidden) return;

                meta.data.forEach((bar, index) => {
                    if (es24h && index % 2 !== 0) return;
                    const val = dataset.data[index];
                    if (val === null || val === undefined || Number(val) <= 0) return;

                    const props = bar.getProps(['x', 'y', 'base', 'width'], true);
                    const segHeight = Math.abs(props.base - props.y);
                    const segWidth = props.width || 0;
                    const texto = fmt(val);

                    chartCtx.font = `bold ${isMobile || es24h ? '8px' : '9px'} Inter, sans-serif`;
                    const textW = chartCtx.measureText(texto).width;

                    if (segHeight >= 16 && segWidth >= textW + 4) {
                        chartCtx.fillStyle = dataset.txtColor || '#FFFFFF';
                        chartCtx.textAlign = 'center';
                        chartCtx.textBaseline = 'middle';
                        chartCtx.fillText(texto, props.x, (props.y + props.base) / 2);
                    }
                });
            });

            // 2. Píldora del total movido arriba de cada barra apilada
            for (let index = 0; index < totalPuntos; index++) {
                if (es24h && index % 2 !== 0) continue;

                let totalHora = 0;
                let tieneDato = false;
                let topY = Infinity;
                let centerX = null;

                chart.data.datasets.forEach((dataset, dsIdx) => {
                    const meta = chart.getDatasetMeta(dsIdx);
                    if (meta.hidden) return;
                    const val = dataset.data[index];
                    if (val !== null && val !== undefined) {
                        tieneDato = true;
                        totalHora += Number(val);
                    }
                    const bar = meta.data[index];
                    if (bar && val !== null && val !== undefined && Number(val) > 0) {
                        const props = bar.getProps(['x', 'y'], true);
                        if (props.y < topY) {
                            topY = props.y;
                            centerX = props.x;
                        }
                    }
                });

                if (!tieneDato || centerX === null || !Number.isFinite(topY) || totalHora <= 0) continue;

                const textoTotal = es24h ? fmt(totalHora) : `${fmt(totalHora)} Ton`;
                chartCtx.font = `bold ${isMobile || es24h ? '9px' : '10px'} Inter, sans-serif`;
                const textWidth = chartCtx.measureText(textoTotal).width;
                const boxWidth = textWidth + 10;
                const boxHeight = 16;
                const posY = topY - 13;

                chartCtx.beginPath();
                chartCtx.roundRect(centerX - boxWidth / 2, posY - boxHeight / 2, boxWidth, boxHeight, 4);
                chartCtx.fillStyle = 'rgba(11, 37, 69, 0.95)';
                chartCtx.fill();
                chartCtx.lineWidth = 1;
                chartCtx.strokeStyle = '#07182E';
                chartCtx.stroke();

                chartCtx.fillStyle = '#FFFFFF';
                chartCtx.textAlign = 'center';
                chartCtx.textBaseline = 'middle';
                chartCtx.fillText(textoTotal, centerX, posY);
            }

            chartCtx.restore();
        },
    };

    materialChartInstance = new Chart(canvas.getContext('2d'), {
        type: 'bar',
        data: { labels, datasets },
        plugins: [materialDataLabelsPlugin],
        options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: { mode: 'index', intersect: false },
            layout: {
                padding: { top: 28, bottom: 12, left: 8, right: 8 },
            },
            plugins: {
                datalabels: { display: false },
                legend: { display: false },
                tooltip: {
                    callbacks: {
                        label: (c) =>
                            `${c.dataset.label}: ${c.raw !== null ? fmt(c.raw) + ' Ton' : 'Sin datos'}`,
                        footer: (items) => {
                            const sum = items.reduce((acc, it) => acc + (Number(it.raw) || 0), 0);
                            return `Total Hora: ${fmt(sum)} Ton`;
                        },
                    },
                },
            },
            scales: {
                x: {
                    stacked: true,
                    grid: { display: false },
                    ticks: {
                        font: {
                            family: 'Inter',
                            size: labels.length > 12 ? 9 : 10,
                            weight: '700',
                        },
                        color: isDark ? '#94a3b8' : '#64748b',
                    },
                },
                y: {
                    stacked: true,
                    beginAtZero: true,
                    grace: '14%',
                    grid: { color: isDark ? '#1e293b' : '#f1f5f9' },
                    ticks: {
                        font: { family: 'Inter', size: 10 },
                        color: '#94a3b8',
                        callback: (v) => fmt(v),
                    },
                },
            },
        },
    });
}

// =========================================================================
// MODAL FLOTA Y ASARCO
// =========================================================================
window.cerrarModalFlota = function () {
    const modal = document.getElementById('modal-flota');
    const content = document.getElementById('modal-flota-content');
    if (modal && content) {
        modal.classList.remove('opacity-100');
        modal.classList.add('opacity-0', 'pointer-events-none');
        content.classList.remove('scale-100');
        content.classList.add('scale-95');
    }
};

window.abrirModalFlota = function () {
    const modal = document.getElementById('modal-flota');
    const content = document.getElementById('modal-flota-content');

    if (modal && content) {
        modal.classList.remove('pointer-events-none', 'opacity-0');
        modal.classList.add('opacity-100');
        content.classList.remove('scale-95');
        content.classList.add('scale-100');

        if (window.lucide) window.lucide.createIcons();

        setTimeout(() => {
            cargarDetalleFallasFlota();
            cargarGraficoCaexVsTon();
            cargarGraficoTimelineASARCO();
        }, 150);
    }
};

function refrescarModalFlotaActivo() {
    const modal = document.getElementById('modal-flota');
    if (!modal) return;
    const estaVisible =
        !modal.classList.contains('pointer-events-none') &&
        !modal.classList.contains('hidden');

    if (estaVisible) {
        cargarDetalleFallasFlota();
        cargarGraficoCaexVsTon();
        cargarGraficoTimelineASARCO();
    }
}

async function cargarDetalleFallasFlota() {
    const dateInput = document.getElementById('query-date')?.value || obtenerFechaLocalYYYYMMDD();
    const shiftInput = document.getElementById('query-shift')?.value || 'A';
    const contFallas = document.getElementById('modal-equipos-falla');

    try {
        const json = await API.getFleetStatus(dateInput, shiftInput);
        if (json.status === 'ok' && contFallas) {
            const fallas = json.data.equipos_detenidos || [];
            if (fallas.length === 0) {
                contFallas.textContent =
                    'Sin equipos en mantención en este momento. Flota 100% nominal operativa.';
            } else {
                contFallas.innerHTML = fallas
                    .map(
                        (f) => `
                        <span class="px-2 py-0.5 rounded bg-rose-100 dark:bg-rose-900/40 text-rose-800 dark:text-rose-300 font-bold border border-rose-200 dark:border-rose-800">
                            ${escapeHtml(f.equipo)} - ${escapeHtml(f.razon)}
                        </span>`
                    )
                    .join('');
            }
        }
    } catch (err) {
        console.error('Error al cargar detalle de fallas:', err);
    }
}

async function cargarGraficoCaexVsTon() {
    const spinner = document.getElementById('spinner-caex');
    if (spinner) spinner.classList.remove('hidden');

    const dateInput = document.getElementById('query-date')?.value || obtenerFechaLocalYYYYMMDD();
    const shiftInput = document.getElementById('query-shift')?.value || 'A';
    const canvas = document.getElementById('caexVsTonChart');

    if (!canvas) {
        if (spinner) spinner.classList.add('hidden');
        return;
    }

    try {
        const resJson = await API.getCaexVsTon(dateInput, shiftInput);
        if (resJson.status !== 'ok') return;

        const items = resJson.data;
        const labels = items.map((d) => `H${d.hora}`);
        const dataCaexDisp = items.map((d) => d.caex_activos);
        const dataCaexOper = items.map((d) => d.caex_operativos);
        const dataTon = items.map((d) => d.tonelaje);

        if (chartCaexVsTon) {
            chartCaexVsTon.destroy();
            chartCaexVsTon = null;
        }

        const isDark = document.documentElement.classList.contains('dark');
        const textColor = isDark ? '#94a3b8' : '#475569';
        const gridColor = isDark ? 'rgba(255, 255, 255, 0.05)' : 'rgba(0, 0, 0, 0.06)';
        const ctx = canvas.getContext('2d');

        chartCaexVsTon = new Chart(ctx, {
            data: {
                labels,
                datasets: [
                    {
                        type: 'bar',
                        label: 'Tonelaje Movido (Ton)',
                        data: dataTon,
                        backgroundColor: isDark ? 'rgba(37, 99, 235, 0.45)' : 'rgba(37, 99, 235, 0.65)',
                        borderColor: '#2563eb',
                        borderWidth: 1.5,
                        borderRadius: 6,
                        yAxisID: 'yTon',
                        order: 3,
                        datalabels: {
                            display: (context) => {
                                const val = context.dataset.data[context.dataIndex];
                                return val !== null && val > 0;
                            },
                            anchor: 'center',
                            align: 'center',
                            color: '#ffffff',
                            font: { size: 9, weight: 'bold' },
                            formatter: (val) => (val > 0 ? Math.round(val).toLocaleString('es-CL') : ''),
                        },
                    },
                    {
                        type: 'line',
                        label: 'CAEX Disponibles',
                        data: dataCaexDisp,
                        borderColor: '#d97706',
                        backgroundColor: '#d97706',
                        pointBackgroundColor: '#d97706',
                        pointBorderColor: '#ffffff',
                        pointBorderWidth: 2,
                        pointRadius: 4,
                        borderWidth: 2.5,
                        tension: 0.2,
                        yAxisID: 'yCaex',
                        order: 1,
                        spanGaps: false,
                        datalabels: {
                            display: (context) => context.dataset.data[context.dataIndex] !== null,
                            anchor: 'end',
                            align: 'top',
                            offset: 4,
                            color: '#ffffff',
                            backgroundColor: '#b45309',
                            borderColor: '#d97706',
                            borderWidth: 1,
                            borderRadius: 4,
                            padding: { top: 2, bottom: 2, left: 4, right: 4 },
                            font: { size: 10, weight: 'bold' },
                            formatter: (val) => (val !== null ? `${val}` : ''),
                        },
                    },
                    {
                        type: 'line',
                        label: 'CAEX Operativos',
                        data: dataCaexOper,
                        borderColor: '#10b981',
                        backgroundColor: '#10b981',
                        pointBackgroundColor: '#10b981',
                        pointBorderColor: '#ffffff',
                        pointBorderWidth: 2,
                        pointRadius: 4,
                        borderWidth: 2.5,
                        tension: 0.2,
                        yAxisID: 'yCaex',
                        order: 2,
                        spanGaps: false,
                        datalabels: {
                            display: (context) => context.dataset.data[context.dataIndex] !== null,
                            anchor: 'start',
                            align: 'bottom',
                            offset: 4,
                            color: '#ffffff',
                            backgroundColor: '#047857',
                            borderColor: '#10b981',
                            borderWidth: 1,
                            borderRadius: 4,
                            padding: { top: 2, bottom: 2, left: 4, right: 4 },
                            font: { size: 10, weight: 'bold' },
                            formatter: (val) => (val !== null ? `${val}` : ''),
                        },
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                layout: { padding: { top: 24, bottom: 12 } },
                interaction: { mode: 'index', intersect: false },
                plugins: {
                    legend: {
                        position: 'top',
                        labels: { color: textColor, font: { size: 11, weight: '600' }, boxWidth: 12 },
                    },
                },
                scales: {
                    x: {
                        grid: { color: gridColor },
                        ticks: { color: textColor, font: { size: 10 } },
                    },
                    yTon: {
                        type: 'linear',
                        position: 'left',
                        beginAtZero: true,
                        title: { display: true, text: 'Tonelaje (Ton)', color: textColor, font: { size: 10 } },
                        grid: { color: gridColor },
                        ticks: { color: textColor, font: { size: 10 } },
                    },
                    yCaex: {
                        type: 'linear',
                        position: 'right',
                        beginAtZero: true,
                        max: 15,
                        title: { display: true, text: 'Flota CAEX (Unidades)', color: '#d97706', font: { size: 10 } },
                        grid: { drawOnChartArea: false },
                        ticks: { color: '#d97706', stepSize: 3, font: { size: 10 } },
                    },
                },
            },
        });
        chartCaexVsTon.resize();
    } catch (e) {
        console.error('Error al renderizar gráfico CAEX vs Ton:', e);
    } finally {
        if (spinner) spinner.classList.add('hidden');
    }
}

async function cargarGraficoTimelineASARCO() {
    const spinner = document.getElementById('spinner-timeline');
    if (spinner) spinner.classList.remove('hidden');

    const fecha = document.getElementById('query-date')?.value || obtenerFechaLocalYYYYMMDD();
    const turno = document.getElementById('query-shift')?.value || 'A';
    const canvas = document.getElementById('asarcoTimelineChart');

    if (!canvas) {
        if (spinner) spinner.classList.add('hidden');
        return;
    }

    const maxHoras = turno === 'BOTH' || turno === 'INTER' ? 24 : 12;

    try {
        const resJson = await API.getFleetTimeline(fecha, turno);
        if (resJson.status !== 'ok' || !resJson.data) return;

        const timelineData = resJson.data;
        const ordenEquipos = [
            'L02', 'L03', 'L04', 'L05', 'L06',
            'T11', 'T12', 'T13', 'T15', 'T16', 'T17', 'T18', 'T19', 'T20', 'T21', 'T22', 'T23', 'T24',
            'T83', 'T86',
        ];

        const dataOper = [];
        const dataDemora = [];
        const dataMant = [];
        const dataReserva = [];

        ordenEquipos.forEach((eq) => {
            const eventos = timelineData[eq] || [];
            eventos.forEach((ev) => {
                const punto = {
                    x: [ev.start_h, ev.end_h],
                    y: eq,
                    motivo: ev.motivo,
                    hora_inicio: ev.hora_inicio,
                    duracion: ev.duracion,
                };
                if (ev.categoria === 'OPERACIONAL') dataOper.push(punto);
                else if (ev.categoria === 'DEMORA') dataDemora.push(punto);
                else if (ev.categoria === 'MANTENCION') dataMant.push(punto);
                else if (ev.categoria === 'RESERVA') dataReserva.push(punto);
            });
        });

        if (chartAsarcoTimeline) {
            chartAsarcoTimeline.destroy();
            chartAsarcoTimeline = null;
        }
        if (chartFleetHourlyKpi) {
            chartFleetHourlyKpi.destroy();
            chartFleetHourlyKpi = null;
        }
        kpiFlotasCache = null;
        kpiFlotasCacheKey = '';

        const isDark = document.documentElement.classList.contains('dark');
        const textColor = isDark ? '#cbd5e1' : '#334155';
        const gridColor = isDark ? 'rgba(255, 255, 255, 0.05)' : 'rgba(0, 0, 0, 0.06)';
        const ctx = canvas.getContext('2d');

        chartAsarcoTimeline = new Chart(ctx, {
            type: 'bar',
            data: {
                labels: ordenEquipos,
                datasets: [
                    { label: 'Operativo', data: dataOper, backgroundColor: '#198754', grouped: false, barPercentage: 0.85, categoryPercentage: 0.9 },
                    { label: 'Demora', data: dataDemora, backgroundColor: '#0d6efd', grouped: false, barPercentage: 0.85, categoryPercentage: 0.9 },
                    { label: 'Mantenimiento', data: dataMant, backgroundColor: '#dc3545', grouped: false, barPercentage: 0.85, categoryPercentage: 0.9 },
                    { label: 'Reserva', data: dataReserva, backgroundColor: '#ffc107', grouped: false, barPercentage: 0.85, categoryPercentage: 0.9 },
                ],
            },
            options: {
                indexAxis: 'y',
                responsive: true,
                maintainAspectRatio: false,
                scales: {
                    x: {
                        stacked: false,
                        min: 0,
                        max: maxHoras,
                        title: {
                            display: true,
                            text: `Línea de Tiempo del Turno (Horas 0 a ${maxHoras})`,
                            color: textColor,
                            font: { size: 10, weight: 'bold' },
                        },
                        grid: { color: gridColor },
                        ticks: { color: textColor, font: { size: 10 }, stepSize: maxHoras === 24 ? 2 : 1 },
                    },
                    y: {
                        stacked: false,
                        grid: { color: gridColor },
                        ticks: { color: textColor, font: { size: 10, weight: 'bold' } },
                    },
                },
                plugins: {
                    legend: {
                        position: 'top',
                        labels: { color: textColor, font: { size: 11, weight: '600' }, boxWidth: 12 },
                    },
                    datalabels: {
                        display: (context) => {
                            const raw = context.dataset.data[context.dataIndex];
                            if (!raw || !raw.x) return false;
                            return raw.x[1] - raw.x[0] >= 0.8;
                        },
                        color: '#ffffff',
                        font: { size: 9, weight: 'bold' },
                        formatter: (val, context) => {
                            const raw = context.dataset.data[context.dataIndex];
                            return `${(raw.x[1] - raw.x[0]).toFixed(1)}h`;
                        },
                    },
                    tooltip: {
                        backgroundColor: '#07182E',
                        titleColor: '#ffffff',
                        bodyColor: '#e2e8f0',
                        borderColor: '#334155',
                        borderWidth: 1,
                        padding: 10,
                        callbacks: {
                            label: (context) => {
                                const raw = context.raw;
                                if (!raw) return '';
                                const dur = (raw.x[1] - raw.x[0]).toFixed(1);
                                return ` ${context.dataset.label}: ${dur} hrs`;
                            },
                            afterLabel: (context) => {
                                const raw = context.raw;
                                if (!raw) return null;
                                return [
                                    ` Motivo: ${raw.motivo}`,
                                    ` Inicio: ${raw.hora_inicio} hrs (${raw.x[0].toFixed(1)}h del turno)`,
                                ];
                            },
                        },
                    },
                },
            },
        });
        chartAsarcoTimeline.resize();
    } catch (e) {
        console.error('Error al renderizar Timeline ASARCO:', e);
    } finally {
        if (spinner) spinner.classList.add('hidden');
    }
}

// =========================================================================
// TABLAS SIC (CARGUÍO Y TRANSPORTE) - RENDERIZADO UNIFICADO
// =========================================================================
function fijarAnchosTabla(elementInTable) {
    if (!elementInTable) return;
    const table = elementInTable.closest('table');
    if (!table) return;
    table.style.tableLayout = 'fixed';
    table.style.width = '100%';
    table.classList.add('table-fixed', 'w-full');
    const widthPercentages = ['12%', '14%', '18%', '18%', '18%', '20%'];
    table.querySelectorAll('thead th').forEach((th, i) => {
        if (widthPercentages[i]) th.style.width = widthPercentages[i];
    });
}

function _setBadgeError(badgeSummary, mensaje) {
    if (!badgeSummary) return;
    badgeSummary.className =
        'text-[10px] text-rose-600 font-bold bg-rose-50 dark:bg-rose-950 px-2 py-0.5 rounded flex items-center space-x-1';
    badgeSummary.innerHTML = `<span class="w-2 h-2 rounded-full bg-rose-500"></span><span>${escapeHtml(mensaje)}</span>`;
}

async function _renderizarTablaSIC({
    fetcher,
    tbodyId,
    tfootId,
    badgeId,
    keyField,
    totalKey,
    nombreMap,
    fallbackPrefix,
}) {
    const tbody = document.getElementById(tbodyId);
    const tfoot = document.getElementById(tfootId);
    const badgeSummary = document.getElementById(badgeId);
    if (!tbody || !tfoot) return;

    try {
        const resJson = await fetcher();
        const isOk = resJson.status === 'success' || resJson.status === 'ok';
        if (!isOk || !resJson.data) {
            _setBadgeError(badgeSummary, 'Sin Respuesta API');
            return;
        }

        const data = resJson.data;
        if (!Array.isArray(data) || data.length === 0) {
            tbody.innerHTML =
                '<tr><td colspan="6" class="py-4 text-center text-slate-400">Sin registros para el turno seleccionado</td></tr>';
            _setBadgeError(badgeSummary, 'Sin Datos');
            return;
        }

        const filasIndiv = data.filter((item) => item[keyField] !== totalKey);
        const filaTotal = data.find((item) => item[keyField] === totalKey);

        tbody.innerHTML = filasIndiv
            .map((row) => {
                const clave = row[keyField];
                const nombreMostrar = nombreMap[clave] || `${fallbackPrefix}${clave}`;
                let statusBadge = 'Desviado';
                if (row.cumpl_pct >= 100 || row.ton_plan === 0) statusBadge = 'Óptimo';
                else if (row.cumpl_pct >= 90) statusBadge = 'En Meta';

                const colorTon =
                    row.cumpl_pct >= 100 || row.ton_plan === 0
                        ? 'text-emerald-600 dark:text-emerald-400'
                        : 'text-rose-600 dark:text-rose-400';

                const badgeClass =
                    row.cumpl_pct >= 90 || row.ton_plan === 0
                        ? 'bg-emerald-50 dark:bg-emerald-950 text-emerald-600 dark:text-emerald-400'
                        : 'bg-rose-50 dark:bg-rose-950 text-rose-600 dark:text-rose-400';

                return `
                    <tr class="hover:bg-slate-50/50 dark:hover:bg-slate-800/40 transition">
                        <td class="py-2.5 px-2 font-bold text-slate-900 dark:text-white">${escapeHtml(nombreMostrar)}</td>
                        <td class="py-2 px-2 text-center">
                            <span class="${badgeClass} px-2 py-0.5 rounded font-bold text-[10px]">${statusBadge}</span>
                        </td>
                        <td class="py-2 px-2 text-center font-bold">
                            ${row.df_real_pct}% <span class="text-[10px] text-slate-400">/${row.df_plan_pct}%</span>
                        </td>
                        <td class="py-2 px-2 text-center font-bold">
                            ${row.utbd_real_pct}% <span class="text-[10px] text-slate-400">/${row.utbd_plan_pct}%</span>
                        </td>
                        <td class="py-2 px-2 text-center font-bold">
                            ${fmt(row.rend_real)} <span class="text-[10px] text-slate-400 font-normal">/${fmt(row.rend_plan)}</span>
                        </td>
                        <td class="py-2.5 px-2 text-right font-black ${colorTon}">
                            ${fmt(row.ton_real)} Ton <span class="text-[10px] text-slate-400 font-medium">/ ${fmt(row.ton_plan)} Ton</span>
                        </td>
                    </tr>`;
            })
            .join('');

        if (filaTotal) {
            const cumplTotal = filaTotal.cumpl_pct;
            const okTotal = cumplTotal >= 100 || filaTotal.ton_plan === 0;

            if (badgeSummary) {
                badgeSummary.innerHTML = `
                    <span class="w-2 h-2 rounded-full ${okTotal ? 'bg-emerald-500' : 'bg-rose-500'}"></span>
                    <span>${okTotal ? 'Cumpliendo' : 'Desviado'} (${cumplTotal}%)</span>`;
                badgeSummary.className = `text-[10px] font-bold px-2 py-0.5 rounded flex items-center space-x-1 ${
                    okTotal
                        ? 'text-emerald-600 bg-emerald-50 dark:bg-emerald-950 dark:text-emerald-400'
                        : 'text-rose-600 bg-rose-50 dark:bg-rose-950 dark:text-rose-400'
                }`;
            }

            tfoot.innerHTML = `
                <tr>
                    <td class="py-2.5 px-2 text-hmcBlue dark:text-amber-400">TOTAL</td>
                    <td class="py-2 px-2 text-center text-slate-400 text-[10px] font-semibold">${cumplTotal}%</td>
                    <td class="py-2 px-2 text-center text-slate-800 dark:text-white">${filaTotal.df_real_pct}% <span class="text-[10px] text-slate-400">/${filaTotal.df_plan_pct}%</span></td>
                    <td class="py-2 px-2 text-center text-slate-800 dark:text-white">${filaTotal.utbd_real_pct}% <span class="text-[10px] text-slate-400">/${filaTotal.utbd_plan_pct}%</span></td>
                    <td class="py-2 px-2 text-center text-slate-800 dark:text-white">${fmt(filaTotal.rend_real)} <span class="text-[10px] text-slate-400 font-normal">/${fmt(filaTotal.rend_plan)} Ton/h</span></td>
                    <td class="py-2.5 px-2 text-right text-hmcBlue dark:text-amber-400">${fmt(filaTotal.ton_real)} Ton <span class="text-[10px] text-slate-400 font-medium">/ ${fmt(filaTotal.ton_plan)} Ton</span></td>
                </tr>`;
            fijarAnchosTabla(tbody);
        }
    } catch (err) {
        console.error(`Error en tabla ${tbodyId}:`, err);
        _setBadgeError(badgeSummary, 'Error de Ejecución');
    }
}

function cargarTablaCarguioSIC(dateInput, shiftInput) {
    return _renderizarTablaSIC({
        fetcher: () => API.getCarguio(dateInput, shiftInput),
        tbodyId: 'carguio-tbody',
        tfootId: 'carguio-tfoot',
        badgeId: 'carguio-badge-summary',
        keyField: 'equipo',
        totalKey: 'TOTAL CARGUIO',
        nombreMap: { L02: 'L02', L03: 'L03', L04: 'L04', L05: 'L05', L06: 'L06' },
        fallbackPrefix: 'Cargador ',
    });
}

function cargarTablaTransporteSIC(dateInput, shiftInput) {
    return _renderizarTablaSIC({
        fetcher: () => API.getTransporte(dateInput, shiftInput),
        tbodyId: 'transporte-tbody',
        tfootId: 'transporte-tfoot',
        badgeId: 'transporte-badge-summary',
        keyField: 'flota',
        totalKey: 'TOTAL TRANSPORTE',
        nombreMap: { 'FLOTA CAT 775': '775 (13x)', 'FLOTA CAT 777': '777 (2x)' },
        fallbackPrefix: '',
    });
}

// =========================================================================
// SUB-PESTAÑA KPIS POR FLOTA (DF, UEBD Y RENDIMIENTO HORA A HORA)
// =========================================================================
function _actualizarEstilosTabsHoraHora() {
    const activeCls = 'px-3 py-1 rounded-lg text-xs font-bold whitespace-nowrap flex items-center gap-1.5 transition-colors bg-[#0B2545] text-white dark:bg-[#FFC800] dark:text-[#07182E] cursor-pointer';
    const inactiveCls = 'px-3 py-1 rounded-lg text-xs font-bold whitespace-nowrap flex items-center gap-1.5 transition-colors bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700 cursor-pointer';

    const btnMon = document.getElementById('horahora-tab-btn-monitoreo');
    const btnKpi = document.getElementById('horahora-tab-btn-kpis');
    const panelMon = document.getElementById('horahora-panel-monitoreo');
    const panelKpi = document.getElementById('horahora-panel-kpis');

    if (btnMon) btnMon.className = horahoraActiveTab === 'monitoreo' ? activeCls : inactiveCls;
    if (btnKpi) btnKpi.className = horahoraActiveTab === 'kpis' ? activeCls : inactiveCls;
    if (panelMon) panelMon.classList.toggle('hidden', horahoraActiveTab !== 'monitoreo');
    if (panelKpi) panelKpi.classList.toggle('hidden', horahoraActiveTab !== 'kpis');
}

function _actualizarBotonesFlotaKpi() {
    const activeCls = 'kpi-fleet-btn px-2.5 py-1.5 rounded-lg text-xs font-bold flex items-center gap-1.5 whitespace-nowrap bg-[#0B2545] text-white dark:bg-[#FFC800] dark:text-[#07182E] transition cursor-pointer';
    const inactiveCls = 'kpi-fleet-btn px-2.5 py-1.5 rounded-lg text-xs font-bold flex items-center gap-1.5 whitespace-nowrap bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700 transition cursor-pointer';

    document.querySelectorAll('#kpi-flota-pills .kpi-fleet-btn').forEach((btn) => {
        btn.className = btn.dataset.fleet === kpiSelectedFleet ? activeCls : inactiveCls;
    });
}

function _poblarSelectEquiposKpi() {
    const select = document.getElementById('kpi-flota-equipo-select');
    if (!select || !kpiFlotasCache) return;

    const flotaObj = kpiFlotasCache.flotas?.[kpiSelectedFleet];
    const equipos = flotaObj?.equipos || [];
    const opciones = [`<option value="ALL">Toda la flota ${kpiSelectedFleet}</option>`];
    equipos.forEach((eq) => {
        opciones.push(`<option value="${eq}">${eq}</option>`);
    });
    select.innerHTML = opciones.join('');
    if (!equipos.includes(kpiSelectedEquip)) {
        kpiSelectedEquip = 'ALL';
    }
    select.value = kpiSelectedEquip;
}

function _renderizarGraficoKpiFlota() {
    if (!kpiFlotasCache) return;
    const canvas = document.getElementById('fleetHourlyKpiChart');
    if (!canvas) return;

    const esEquipo = kpiSelectedEquip !== 'ALL' && kpiFlotasCache.equipos?.[kpiSelectedEquip];
    const origen = esEquipo
        ? kpiFlotasCache.equipos[kpiSelectedEquip]
        : kpiFlotasCache.flotas?.[kpiSelectedFleet];
    if (!origen) return;

    const titleEl = document.getElementById('kpi-flota-chart-title');
    if (titleEl) {
        const sufijo = esEquipo ? `Equipo ${kpiSelectedEquip} (${kpiSelectedFleet})` : `Flota ${kpiSelectedFleet}`;
        const span = titleEl.querySelector('span');
        if (span) span.textContent = `Evolución Hora a Hora — ${sufijo}`;
    }

    const res = origen.resumen || {};
    const plan = origen.plan || {};

    const _pintarMetricaResumen = (valId, planId, diffId, realVal, planVal, sufijo, esEntero = false) => {
        const elVal = document.getElementById(valId);
        const elPlan = document.getElementById(planId);
        const elDiff = document.getElementById(diffId);
        const r = Number(realVal ?? 0);
        const p = Number(planVal ?? 0);

        if (elVal) {
            elVal.textContent = esEntero ? `${fmt(r)}${sufijo}` : `${r.toFixed(1)}${sufijo}`;
        }
        if (elPlan) {
            elPlan.textContent = p > 0
                ? `Plan: ${esEntero ? fmt(p) : p.toFixed(1)}${sufijo}`
                : 'Sin plan';
        }
        if (elDiff) {
            if (p > 0) {
                const delta = r - p;
                const signo = delta >= 0 ? '+' : '';
                elDiff.className = `text-[10px] font-bold ${delta >= 0 ? 'text-emerald-600 dark:text-emerald-400' : 'text-rose-600 dark:text-rose-400'}`;
                elDiff.textContent = `(${signo}${esEntero ? fmt(Math.round(delta)) : delta.toFixed(1)}${sufijo})`;
            } else {
                elDiff.textContent = '';
            }
        }
    };

    _pintarMetricaResumen('kpi-resumen-df', 'kpi-resumen-df-plan', 'kpi-resumen-df-diff', res.df_pct, plan.df_pct, '%');
    _pintarMetricaResumen('kpi-resumen-uebd', 'kpi-resumen-uebd-plan', 'kpi-resumen-uebd-diff', res.uebd_pct, plan.uebd_pct, '%');
    _pintarMetricaResumen('kpi-resumen-rend', 'kpi-resumen-rend-plan', 'kpi-resumen-rend-diff', res.rendimiento, plan.rendimiento, ' t/h', true);

    const isDark = document.documentElement.classList.contains('dark');
    const labels = kpiFlotasCache.labels || [];

    if (chartFleetHourlyKpi) {
        chartFleetHourlyKpi.destroy();
        chartFleetHourlyKpi = null;
    }

    const fleetKpiDataLabelsPlugin = {
        id: 'fleetKpiDataLabelsPlugin',
        afterDatasetsDraw(chart) {
            const { ctx: chartCtx, chartArea } = chart;
            if (!chartArea) return;

            const isMobile = window.innerWidth < 768;
            const es24h = (chart.data.labels?.length || 0) > 12;
            const fontSpec = `bold ${isMobile || es24h ? '9px' : '10px'} Inter, sans-serif`;
            const boxHeight = 16;
            const minY = chartArea.top + boxHeight / 2 + 2;
            const maxY = chartArea.bottom - boxHeight / 2 - 2;
            const clampY = (y) => Math.max(minY, Math.min(maxY, y));

            const dibujarPildora = (x, y, texto, fillBg, strokeCol, txtCol) => {
                const textWidth = chartCtx.measureText(texto).width;
                const boxWidth = textWidth + 10;
                chartCtx.beginPath();
                chartCtx.roundRect(x - boxWidth / 2, y - boxHeight / 2, boxWidth, boxHeight, 4);
                chartCtx.fillStyle = fillBg;
                chartCtx.fill();
                chartCtx.lineWidth = 1;
                chartCtx.strokeStyle = strokeCol;
                chartCtx.stroke();
                chartCtx.fillStyle = txtCol;
                chartCtx.textAlign = 'center';
                chartCtx.textBaseline = 'middle';
                chartCtx.fillText(texto, x, y);
                return { x, y, w: boxWidth, h: boxHeight };
            };

            chartCtx.save();
            chartCtx.font = fontSpec;

            const totalPuntos = chart.data.labels?.length || 0;
            const metaBar = chart.getDatasetMeta(0);
            const metaDf = chart.getDatasetMeta(1);
            const metaUebd = chart.getDatasetMeta(2);

            for (let index = 0; index < totalPuntos; index++) {
                if (es24h && index % 2 !== 0) continue;

                const colocadas = [];

                // 1. Rendimiento (barra): siempre alineado en la base de la barra (o arriba si es muy baja)
                if (metaBar && !metaBar.hidden) {
                    const valBar = chart.data.datasets[0].data[index];
                    const elBar = metaBar.data[index];
                    if (elBar && valBar !== null && valBar !== undefined) {
                        const props = elBar.getProps(['x', 'y', 'base'], true);
                        const barH = Math.abs(props.base - props.y);
                        const posY = barH >= 28 ? clampY(props.base - 13) : clampY(props.y - 13);
                        colocadas.push(
                            dibujarPildora(
                                props.x,
                                posY,
                                fmt(valBar),
                                'rgba(11, 37, 69, 0.95)',
                                '#07182E',
                                '#FFFFFF'
                            )
                        );
                    }
                }

                // 2. DF (%) y UEBD (%): la mayor arriba de su punto (-14px), la menor abajo (+14px)
                const puntosLinea = [];
                if (metaDf && !metaDf.hidden) {
                    const val = chart.data.datasets[1].data[index];
                    const el = metaDf.data[index];
                    if (el && val !== null && val !== undefined) {
                        const pos = el.tooltipPosition();
                        puntosLinea.push({
                            key: 'df',
                            x: pos.x,
                            y: pos.y,
                            val: Number(val),
                            texto: `${Number(val).toFixed(0)}%`,
                            fillBg: 'rgba(255, 200, 0, 0.95)',
                            strokeCol: '#d9a800',
                            txtCol: '#07182E',
                        });
                    }
                }
                if (metaUebd && !metaUebd.hidden) {
                    const val = chart.data.datasets[2].data[index];
                    const el = metaUebd.data[index];
                    if (el && val !== null && val !== undefined) {
                        const pos = el.tooltipPosition();
                        puntosLinea.push({
                            key: 'uebd',
                            x: pos.x,
                            y: pos.y,
                            val: Number(val),
                            texto: `${Number(val).toFixed(0)}%`,
                            fillBg: 'rgba(16, 185, 129, 0.95)',
                            strokeCol: '#059669',
                            txtCol: '#FFFFFF',
                        });
                    }
                }

                // Ordenar de arriba hacia abajo (menor Y en pantalla primero)
                puntosLinea.sort((a, b) => a.y - b.y);
                puntosLinea.forEach((p, idx) => {
                    const dir = puntosLinea.length === 1 ? -1 : (idx === 0 ? -1 : 1);
                    let targetY = clampY(p.y + dir * 15);
                    // Evitar colisión si una etiqueta cae encima de otra ya colocada en la columna
                    for (let step = 0; step < 5; step++) {
                        const choca = colocadas.some(
                            (c) => Math.abs(c.x - p.x) < 36 && Math.abs(c.y - targetY) < boxHeight + 3
                        );
                        if (!choca) break;
                        targetY = clampY(targetY + dir * 14);
                    }
                    colocadas.push(
                        dibujarPildora(p.x, targetY, p.texto, p.fillBg, p.strokeCol, p.txtCol)
                    );
                });
            }

            chartCtx.restore();
        },
    };

    chartFleetHourlyKpi = new Chart(canvas.getContext('2d'), {
        type: 'bar',
        data: {
            labels,
            datasets: [
                {
                    type: 'bar',
                    label: 'Rendimiento (t/h)',
                    data: origen.series?.rendimiento || [],
                    yAxisID: 'y1',
                    backgroundColor: isDark ? '#1d4ed8' : '#0B2545',
                    borderRadius: 4,
                    order: 3,
                },
                {
                    type: 'line',
                    label: 'DF (%)',
                    data: origen.series?.df || [],
                    yAxisID: 'y',
                    borderColor: '#FFC800',
                    backgroundColor: '#FFC800',
                    borderWidth: 2.5,
                    pointRadius: 4,
                    pointBackgroundColor: '#0B2545',
                    pointBorderColor: '#FFC800',
                    pointBorderWidth: 2,
                    pointHoverRadius: 6,
                    tension: 0.2,
                    spanGaps: false,
                    order: 1,
                },
                {
                    type: 'line',
                    label: 'UEBD (%)',
                    data: origen.series?.uebd || [],
                    yAxisID: 'y',
                    borderColor: '#10b981',
                    backgroundColor: '#10b981',
                    borderWidth: 2.5,
                    pointRadius: 4,
                    pointBackgroundColor: '#064e3b',
                    pointBorderColor: '#10b981',
                    pointBorderWidth: 2,
                    pointHoverRadius: 6,
                    tension: 0.2,
                    spanGaps: false,
                    order: 2,
                },
            ],
        },
        plugins: [fleetKpiDataLabelsPlugin],
        options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: { mode: 'index', intersect: false },
            layout: {
                padding: { top: 28, bottom: 12, left: 8, right: 8 },
            },
            plugins: {
                datalabels: { display: false },
                legend: { display: false },
                tooltip: {
                    callbacks: {
                        label(ctx) {
                            const val = ctx.parsed.y;
                            if (val === null || val === undefined) return `${ctx.dataset.label}: Sin datos`;
                            return ctx.dataset.yAxisID === 'y1'
                                ? `${ctx.dataset.label}: ${fmt(val)} t/h`
                                : `${ctx.dataset.label}: ${Number(val).toFixed(1)}%`;
                        },
                    },
                },
            },
            scales: {
                x: {
                    grid: { display: false },
                    ticks: {
                        font: {
                            family: 'Inter',
                            size: labels.length > 12 ? 9 : 10,
                            weight: '700',
                        },
                        color: isDark ? '#94a3b8' : '#64748b',
                    },
                },
                y: {
                    type: 'linear',
                    position: 'left',
                    min: 0,
                    max: 118,
                    grid: { color: isDark ? '#1e293b' : '#f1f5f9' },
                    title: {
                        display: true,
                        text: 'DF / UEBD (%)',
                        color: '#94a3b8',
                        font: { family: 'Inter', size: 10, weight: '700' },
                    },
                    ticks: {
                        stepSize: 20,
                        font: { family: 'Inter', size: 10 },
                        color: '#94a3b8',
                        callback: (v) => (v <= 100 ? `${v}%` : ''),
                    },
                },
                y1: {
                    type: 'linear',
                    position: 'right',
                    beginAtZero: true,
                    grace: '15%',
                    grid: { drawOnChartArea: false },
                    title: {
                        display: true,
                        text: 'Rendimiento (t/h)',
                        color: '#94a3b8',
                        font: { family: 'Inter', size: 10, weight: '700' },
                    },
                    ticks: {
                        font: { family: 'Inter', size: 10 },
                        color: '#94a3b8',
                        callback: (v) => fmt(v),
                    },
                },
            },
        },
    });
}

async function cargarKpiFlotasHora(forceRefresh = false) {
    const dateInput = document.getElementById('query-date')?.value || obtenerFechaLocalYYYYMMDD();
    const shiftInput = document.getElementById('query-shift')?.value || 'A';
    const key = `${dateInput}|${shiftInput}`;

    if (!forceRefresh && kpiFlotasCache && kpiFlotasCacheKey === key) {
        _actualizarBotonesFlotaKpi();
        _poblarSelectEquiposKpi();
        _renderizarGraficoKpiFlota();
        return;
    }

    const spinner = document.getElementById('spinner-kpi-flotas');
    if (spinner) spinner.classList.remove('hidden');

    try {
        const resp = await API.getKpiFlotasHora(dateInput, shiftInput);
        kpiFlotasCache = resp?.data || null;
        kpiFlotasCacheKey = key;
        _actualizarBotonesFlotaKpi();
        _poblarSelectEquiposKpi();
        _renderizarGraficoKpiFlota();
    } catch (err) {
        console.error('Error cargando KPIs por flota hora a hora:', err);
    } finally {
        if (spinner) spinner.classList.add('hidden');
    }
}

// =========================================================================
// CICLO DE VIDA DEL MÓDULO (MOUNT / UNMOUNT)
// =========================================================================
const HoraHoraModule = {
    cambiarTab(tab) {
        horahoraActiveTab = tab === 'kpis' ? 'kpis' : 'monitoreo';
        _actualizarEstilosTabsHoraHora();
        if (horahoraActiveTab === 'kpis') {
            cargarKpiFlotasHora(false);
        }
    },

    cambiarTablaKpi(tipo) {
        const esCarguio = tipo === 'carguio';
        const btnTransp = document.getElementById('kpi-tabla-btn-transporte');
        const btnCarg = document.getElementById('kpi-tabla-btn-carguio');
        const wrapTransp = document.getElementById('kpi-tabla-wrap-transporte');
        const wrapCarg = document.getElementById('kpi-tabla-wrap-carguio');
        const badgeTransp = document.getElementById('transporte-badge-summary');
        const badgeCarg = document.getElementById('carguio-badge-summary');

        const activeCls = 'px-3 py-1 rounded-md text-xs font-bold flex items-center gap-1.5 transition bg-[#0B2545] text-white dark:bg-[#FFC800] dark:text-[#07182E] cursor-pointer';
        const inactiveCls = 'px-3 py-1 rounded-md text-xs font-bold flex items-center gap-1.5 transition text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white cursor-pointer';

        if (btnTransp) btnTransp.className = !esCarguio ? activeCls : inactiveCls;
        if (btnCarg) btnCarg.className = esCarguio ? activeCls : inactiveCls;
        if (wrapTransp) wrapTransp.classList.toggle('hidden', esCarguio);
        if (wrapCarg) wrapCarg.classList.toggle('hidden', !esCarguio);
        if (badgeTransp) badgeTransp.classList.toggle('hidden', esCarguio);
        if (badgeCarg) badgeCarg.classList.toggle('hidden', !esCarguio);
    },

    seleccionarFlota(flota) {
        kpiSelectedFleet = flota;
        kpiSelectedEquip = 'ALL';
        _actualizarBotonesFlotaKpi();
        _poblarSelectEquiposKpi();
        _renderizarGraficoKpiFlota();
        const esCarguio = flota === 'WA600' || flota === 'CAT 992';
        this.cambiarTablaKpi(esCarguio ? 'carguio' : 'transporte');
    },

    seleccionarEquipo(equipo) {
        kpiSelectedEquip = equipo || 'ALL';
        _renderizarGraficoKpiFlota();
    },

    mount() {
        horahoraActiveTab = 'monitoreo';
        _actualizarEstilosTabsHoraHora();
        if (!headerListenersBound) {
            document.getElementById('query-shift')?.addEventListener('change', refrescarModalFlotaActivo);
            document.getElementById('query-date')?.addEventListener('change', refrescarModalFlotaActivo);
            headerListenersBound = true;
        }

        const modal = document.getElementById('modal-flota');
        if (modal && !modal.dataset.boundClick) {
            modal.addEventListener('click', (e) => {
                if (e.target === modal) window.cerrarModalFlota();
            });
            modal.dataset.boundClick = '1';
        }

        loadShiftData();

        if (!horahoraRefreshTimer) {
            horahoraRefreshTimer = setInterval(() => {
                if (typeof currentView === 'undefined' || currentView === 'monitoreo') {
                    loadShiftData();
                }
            }, 300000);
        }
    },

    unmount() {
        if (horahoraRefreshTimer) {
            clearInterval(horahoraRefreshTimer);
            horahoraRefreshTimer = null;
        }
        if (seagullChartInstance) {
            seagullChartInstance.destroy();
            seagullChartInstance = null;
        }
        if (materialChartInstance) {
            materialChartInstance.destroy();
            materialChartInstance = null;
        }
        if (chartCaexVsTon) {
            chartCaexVsTon.destroy();
            chartCaexVsTon = null;
        }
        if (chartAsarcoTimeline) {
            chartAsarcoTimeline.destroy();
            chartAsarcoTimeline = null;
        }
        if (chartFleetHourlyKpi) {
            chartFleetHourlyKpi.destroy();
            chartFleetHourlyKpi = null;
        }
        kpiFlotasCache = null;
        kpiFlotasCacheKey = '';
    },
};

window.HoraHoraModule = HoraHoraModule;
window.loadShiftData = loadShiftData;
