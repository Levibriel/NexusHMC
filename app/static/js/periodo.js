// app/static/js/periodo.js
const PeriodoModule = {
    activeTab: 'produccion',
    cache: {},
    page: {
        produccion: 1,
        origen_destino: 1,
    },
    odSelected: {
        origen: new Set(),
        destino: new Set(),
        categoria: new Set(),
    },
    kpiSelectedEquipos: new Set(),
    pageSize: 15,
    tables: {
        produccion: null,
        kpi_equipos: null,
        origen_destino: null,
    },
    charts: {
        kpi_equipos: null,
        origen_destino: null,
        origen_destino_carguio: null,
    },

    initFechasDefault() {
        const inputIni = document.getElementById('periodo-fecha-inicio');
        const inputFin = document.getElementById('periodo-fecha-fin');
        if (!inputIni || !inputFin) return;

        if (!inputIni.value || !inputFin.value) {
            const hoy = new Date();
            const primerDiaMes = new Date(hoy.getFullYear(), hoy.getMonth(), 1);
            const fmtDate = (d) => {
                const yyyy = d.getFullYear();
                const mm = String(d.getMonth() + 1).padStart(2, '0');
                const dd = String(d.getDate()).padStart(2, '0');
                return `${yyyy}-${mm}-${dd}`;
            };
            inputIni.value = fmtDate(primerDiaMes);
            inputFin.value = fmtDate(hoy);
        }
    },

    mostrarAviso(mensaje, tipo = 'error') {
        const kpisCont = document.getElementById('periodo-kpis-container');
        const anchor = kpisCont?.parentElement?.parentElement;
        if (!anchor) return;

        let banner = document.getElementById('periodo-aviso-banner');
        if (!banner) {
            banner = document.createElement('div');
            banner.id = 'periodo-aviso-banner';
            anchor.insertBefore(banner, anchor.children[1] || null);
        }

        const estilos =
            tipo === 'warn'
                ? 'bg-amber-50 dark:bg-amber-950/40 border-amber-200 dark:border-amber-800 text-amber-800 dark:text-amber-300'
                : 'bg-rose-50 dark:bg-rose-950/40 border-rose-200 dark:border-rose-800 text-rose-800 dark:text-rose-300';

        const textoSeguro = typeof escapeHtml === 'function' ? escapeHtml(mensaje) : mensaje;
        banner.className = `px-4 py-2.5 rounded-xl border text-xs font-semibold flex items-center justify-between gap-2 ${estilos}`;
        banner.innerHTML = `
            <span>${textoSeguro}</span>
            <button type="button" onclick="PeriodoModule.limpiarAviso()" class="px-1.5 py-0.5 rounded hover:bg-black/5 dark:hover:bg-white/10 font-bold cursor-pointer">✕</button>
        `;
    },

    limpiarAviso() {
        const banner = document.getElementById('periodo-aviso-banner');
        if (banner) banner.remove();
    },

    cambiarTab(tabKey) {
        this.activeTab = tabKey;
        const tabs = ['produccion', 'kpi_equipos', 'origen_destino'];
        const activeCls = ['bg-[#0B2545]', 'text-white', 'dark:bg-[#FFC800]', 'dark:text-[#07182E]'];
        const inactiveCls = ['bg-slate-100', 'text-slate-600', 'hover:bg-slate-200', 'dark:bg-slate-800', 'dark:text-slate-300', 'dark:hover:bg-slate-700'];

        tabs.forEach((t) => {
            const btn = document.getElementById(`tab-btn-${t}`);
            const panel = document.getElementById(`periodo-panel-${t}`);
            if (btn) {
                btn.classList.remove(...(t === tabKey ? inactiveCls : activeCls));
                btn.classList.add(...(t === tabKey ? activeCls : inactiveCls));
            }
            if (panel) {
                panel.classList.toggle('hidden', t !== tabKey);
                panel.classList.toggle('flex', t === tabKey);
            }
        });

        this.cargarDatos(false);
    },

    async cargarDatos(forceRefresh = true) {
        this.limpiarAviso();
        const inputIni = document.getElementById('periodo-fecha-inicio');
        const inputFin = document.getElementById('periodo-fecha-fin');
        const btnText = document.getElementById('btn-periodo-text');
        const btnIcon = document.getElementById('btn-periodo-icon');
        const btn = document.getElementById('btn-consultar-periodo');

        if (!inputIni || !inputFin) return;
        const fIni = inputIni.value;
        const fFin = inputFin.value;

        if (!fIni || !fFin) {
            this.mostrarAviso('Por favor selecciona ambas fechas.', 'warn');
            return;
        }
        if (fIni > fFin) {
            this.mostrarAviso('La fecha de inicio no puede ser posterior a la fecha de fin.', 'warn');
            return;
        }

        const cacheKey = `${this.activeTab}|${fIni}|${fFin}`;
        if (!forceRefresh && this.cache[cacheKey]) {
            this._renderSegunTab(this.cache[cacheKey]);
            return;
        }

        if (btn) btn.disabled = true;
        if (btnText) btnText.textContent = 'Consultando...';
        if (btnIcon) {
            btnIcon.outerHTML = '<i id="btn-periodo-icon" data-lucide="loader-2" class="w-3.5 h-3.5 text-[#FFC800] dark:text-[#07182E] animate-spin"></i>';
        }
        if (typeof lucide !== 'undefined') lucide.createIcons();
        const tabCargando = this.activeTab;
        const panelActivo = document.getElementById(`periodo-panel-${tabCargando}`);
        if (window.UIUtils && panelActivo) {
            window.UIUtils.toggleSkeleton(panelActivo, true, 'periodo');
        }

        try {
            let resp;
            if (this.activeTab === 'produccion') {
                resp = await API.getPeriodoProduccion(fIni, fFin);
            } else if (this.activeTab === 'kpi_equipos') {
                resp = await API.getPeriodoKpiEquipos(fIni, fFin);
            } else {
                resp = await API.getPeriodoOrigenDestino(fIni, fFin);
            }

            if (resp.status !== 'success') {
                throw new Error(resp.message || 'Error al obtener datos del período.');
            }
            this.cache[cacheKey] = resp;
            if (resp.sin_plan) {
                this.mostrarAviso('No existe plan cargado para esas fechas. Mostrando solo datos reales con planes en 0.', 'info');
            }
            this._renderSegunTab(resp);
        } catch (err) {
            console.error('Error en PeriodoModule.cargarDatos:', err);
            this.mostrarAviso(`Error al consultar período: ${err.message}`, 'error');
        } finally {
            const panelActivoFin = document.getElementById(`periodo-panel-${tabCargando}`);
            if (window.UIUtils && panelActivoFin) {
                window.UIUtils.toggleSkeleton(panelActivoFin, false, 'periodo');
            }
            if (btn) btn.disabled = false;
            if (btnText) btnText.textContent = 'Consultar';
            const iconFinal = document.getElementById('btn-periodo-icon');
            if (iconFinal) {
                iconFinal.outerHTML = '<i id="btn-periodo-icon" data-lucide="search" class="w-3.5 h-3.5 text-[#FFC800] dark:text-[#07182E]"></i>';
            }
            if (typeof lucide !== 'undefined') lucide.createIcons();
        }
    },

    _renderSegunTab(resp) {
        if (this.activeTab === 'produccion') {
            this.renderizarKPIs(resp.resumen);
            this.renderizarTablaProduccion(resp.detalle_diario, resp.periodo.dias_totales);
        } else if (this.activeTab === 'kpi_equipos') {
            this.renderizarKpiEquipos(resp);
        } else {
            this.renderizarOrigenDestino(resp);
        }
    },

    _crearTabulator(key, selector, options) {
        if (typeof Tabulator === 'undefined') return;
        const el = document.querySelector(selector);
        if (!el) return;

        if (this.tables[key]) {
            try {
                if (this.tables[key].element && document.body.contains(this.tables[key].element)) {
                    this.tables[key].destroy();
                }
            } catch (_) {
                // Ignorar si el nodo previo fue desmontado por el SPA
            }
            this.tables[key] = null;
        }
        el.innerHTML = '';
        this.tables[key] = new Tabulator(selector, options);
    },

    _paginarHTML(totalItems, pageActual, moduloKey) {
        const totalPages = Math.max(1, Math.ceil(totalItems / this.pageSize));
        if (totalItems <= this.pageSize) return '';

        const inicio = (pageActual - 1) * this.pageSize + 1;
        const fin = Math.min(totalItems, pageActual * this.pageSize);
        let btns = '';
        for (let i = 1; i <= totalPages; i++) {
            const cls = i === pageActual
                ? 'bg-[#0B2545] text-white dark:bg-[#FFC800] dark:text-[#07182E] border-[#0B2545] dark:border-[#FFC800]'
                : 'bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-700';
            btns += `<button type="button" onclick="PeriodoModule.irAPagina('${moduloKey}', ${i})" class="px-2.5 py-1 rounded-md border text-[11px] font-bold transition cursor-pointer ${cls}">${i}</button>`;
        }

        return `
            <div class="px-4 py-2.5 bg-slate-50/70 dark:bg-slate-800/40 border-t border-slate-200 dark:border-slate-800 flex flex-wrap items-center justify-between gap-2 text-xs">
                <span class="text-slate-500 dark:text-slate-400 font-medium">Mostrando <strong>${inicio}–${fin}</strong> de <strong>${totalItems}</strong></span>
                <div class="flex items-center gap-1 flex-wrap">${btns}</div>
            </div>`;
    },

    irAPagina(moduloKey, numPagina) {
        this.page[moduloKey] = numPagina;
        const fIni = document.getElementById('periodo-fecha-inicio')?.value;
        const fFin = document.getElementById('periodo-fecha-fin')?.value;
        if (moduloKey === 'produccion') {
            const resp = this.cache[`produccion|${fIni}|${fFin}`];
            if (resp) this.renderizarTablaProduccion(resp.detalle_diario, resp.periodo.dias_totales);
        } else if (moduloKey === 'origen_destino') {
            this.filtrarOrigenDestino(false);
        }
    },

    exportarExcel(submodulo) {
        const fIni = document.getElementById('periodo-fecha-inicio')?.value;
        const fFin = document.getElementById('periodo-fecha-fin')?.value;
        if (!fIni || !fFin || fIni > fFin) {
            this.mostrarAviso('Selecciona un rango de fechas válido antes de exportar.', 'warn');
            return;
        }
        window.location.href = API.getPeriodoExportUrl(submodulo, fIni, fFin);
    },

    // =========================================================================
    // SUBMÓDULO 1: PRODUCCIÓN MINA
    // =========================================================================
    renderizarKPIs(resumen) {
        const cont = document.getElementById('periodo-kpis-container');
        if (!cont || !resumen) return;

        const mov = resumen.total_movido;
        const min = resumen.total_minado;
        const mineral = resumen.mineral;
        const marginal = resumen.marginal;
        const rem = resumen.remanejo;

        const badgeClase = (cumpl) =>
            cumpl >= 100
                ? 'text-emerald-700 bg-emerald-100 dark:text-emerald-400 dark:bg-emerald-950/50'
                : 'text-rose-700 bg-rose-100 dark:text-rose-400 dark:bg-rose-950/50';

        cont.innerHTML = `
            <div class="bg-white dark:bg-slate-900 rounded-xl shadow-sm border border-slate-200 dark:border-slate-800 p-4 flex flex-col justify-between">
                <span class="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">Total Movido</span>
                <div class="my-1.5 flex items-baseline gap-1.5">
                    <span class="text-xl font-extrabold text-slate-900 dark:text-white">${fmt(mov.real)}</span>
                    <span class="text-xs font-semibold text-slate-400">Ton</span>
                </div>
                <div class="flex items-center justify-between text-xs pt-2 border-t border-slate-100 dark:border-slate-800">
                    <span class="text-slate-500 dark:text-slate-400">Plan: ${fmt(mov.plan)} Ton</span>
                    <span class="font-bold px-1.5 py-0.5 rounded text-[11px] ${badgeClase(mov.cumplimiento_pct)}">${mov.cumplimiento_pct}%</span>
                </div>
            </div>
            <div class="bg-white dark:bg-slate-900 rounded-xl shadow-sm border border-slate-200 dark:border-slate-800 p-4 flex flex-col justify-between">
                <span class="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">Total Minado</span>
                <div class="my-1.5 flex items-baseline gap-1.5">
                    <span class="text-xl font-extrabold text-slate-900 dark:text-white">${fmt(min.real)}</span>
                    <span class="text-xs font-semibold text-slate-400">Ton</span>
                </div>
                <div class="flex items-center justify-between text-xs pt-2 border-t border-slate-100 dark:border-slate-800">
                    <span class="text-slate-500 dark:text-slate-400">Plan: ${fmt(min.plan)} Ton</span>
                    <span class="font-bold px-1.5 py-0.5 rounded text-[11px] ${badgeClase(min.cumplimiento_pct)}">${min.cumplimiento_pct}%</span>
                </div>
            </div>
            <div class="bg-white dark:bg-slate-900 rounded-xl shadow-sm border border-slate-200 dark:border-slate-800 p-4 flex flex-col justify-between">
                <span class="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">Mineral (Alta Ley)</span>
                <div class="my-1.5 flex items-baseline gap-1.5">
                    <span class="text-xl font-extrabold text-slate-900 dark:text-white">${fmt(mineral.real)}</span>
                    <span class="text-xs font-semibold text-slate-400">Ton</span>
                </div>
                <div class="flex items-center justify-between text-xs pt-2 border-t border-slate-100 dark:border-slate-800">
                    <span class="text-slate-500 dark:text-slate-400">CuT: <strong class="text-slate-800 dark:text-slate-200">${mineral.ley_cut_real}%</strong> (${mineral.ley_cut_plan}%)</span>
                    <span class="font-bold px-1.5 py-0.5 rounded text-[11px] ${badgeClase(mineral.cumplimiento_pct)}">${mineral.cumplimiento_pct}%</span>
                </div>
            </div>
            <div class="bg-white dark:bg-slate-900 rounded-xl shadow-sm border border-slate-200 dark:border-slate-800 p-4 flex flex-col justify-between">
                <span class="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">Marginal (Baja Ley)</span>
                <div class="my-1.5 flex items-baseline gap-1.5">
                    <span class="text-xl font-extrabold text-slate-900 dark:text-white">${fmt(marginal.real)}</span>
                    <span class="text-xs font-semibold text-slate-400">Ton</span>
                </div>
                <div class="flex items-center justify-between text-xs pt-2 border-t border-slate-100 dark:border-slate-800">
                    <span class="text-slate-500 dark:text-slate-400">CuT: <strong class="text-slate-800 dark:text-slate-200">${marginal.ley_cut_real}%</strong></span>
                    <span class="font-bold px-1.5 py-0.5 rounded text-[11px] ${badgeClase(marginal.cumplimiento_pct)}">${marginal.cumplimiento_pct}%</span>
                </div>
            </div>
            <div class="bg-white dark:bg-slate-900 rounded-xl shadow-sm border border-slate-200 dark:border-slate-800 p-4 flex flex-col justify-between">
                <span class="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">Remanejo (Stock → Ch)</span>
                <div class="my-1.5 flex items-baseline gap-1.5">
                    <span class="text-xl font-extrabold text-slate-900 dark:text-white">${fmt(rem.real)}</span>
                    <span class="text-xs font-semibold text-slate-400">Ton</span>
                </div>
                <div class="flex items-center justify-between text-xs pt-2 border-t border-slate-100 dark:border-slate-800">
                    <span class="text-slate-500 dark:text-slate-400">Plan: ${fmt(rem.plan)} Ton</span>
                    <span class="font-bold px-1.5 py-0.5 rounded text-[11px] ${badgeClase(rem.cumplimiento_pct)}">${rem.cumplimiento_pct}%</span>
                </div>
            </div>
        `;
    },

    renderizarTablaProduccion(detalle, diasTotales) {
        const lblDias = document.getElementById('periodo-total-dias');
        if (lblDias) lblDias.textContent = `${diasTotales} días evaluados`;

        const rows = (detalle || []).map((d) => ({
            fecha: d.fecha,
            viajes: d.viajes,
            movido_real: d.total_movido.real,
            movido_plan: d.total_movido.plan,
            cumpl: d.total_movido.cumplimiento_pct,
            mineral_real: d.mineral.real,
            mineral_plan: d.mineral.plan,
            cut_real: d.mineral.ley_real,
            cut_plan: d.mineral.ley_plan,
            marginal_real: d.marginal.real,
            lastre_real: d.lastre.real,
            remanejo_real: d.remanejo.real,
        }));

        this._crearTabulator('produccion', '#periodo-tabulator-produccion', {
            data: rows,
            layout: 'fitColumns',
            pagination: 'local',
            paginationSize: 15,
            columns: [
                { title: 'Fecha', field: 'fecha', frozen: true },
                { title: 'Viajes', field: 'viajes', hozAlign: 'right' },
                { title: 'Movido Real', field: 'movido_real', hozAlign: 'right', formatter: (c) => fmt(c.getValue()) },
                { title: 'Movido Plan', field: 'movido_plan', hozAlign: 'right', formatter: (c) => fmt(c.getValue()) },
                {
                    title: 'Cumpl.',
                    field: 'cumpl',
                    hozAlign: 'center',
                    formatter: (c) => {
                        const v = c.getValue();
                        const cls = v >= 100 ? 'text-emerald-600 font-bold' : 'text-rose-600 font-bold';
                        return `<span class="${cls}">${v}%</span>`;
                    },
                },
                { title: 'Mineral Real', field: 'mineral_real', hozAlign: 'right', formatter: (c) => fmt(c.getValue()) },
                { title: 'Mineral Plan', field: 'mineral_plan', hozAlign: 'right', formatter: (c) => fmt(c.getValue()) },
                { title: 'CuT Real', field: 'cut_real', hozAlign: 'right', formatter: (c) => `${Number(c.getValue()).toFixed(3)}%` },
                { title: 'CuT Plan', field: 'cut_plan', hozAlign: 'right', formatter: (c) => `${Number(c.getValue()).toFixed(3)}%` },
                { title: 'Marginal', field: 'marginal_real', hozAlign: 'right', formatter: (c) => fmt(c.getValue()) },
                { title: 'Lastre', field: 'lastre_real', hozAlign: 'right', formatter: (c) => fmt(c.getValue()) },
                { title: 'Remanejo', field: 'remanejo_real', hozAlign: 'right', formatter: (c) => fmt(c.getValue()) },
            ],
        });
    },

    // =========================================================================
    // SUBMÓDULO 2: KPI EQUIPOS
    // =========================================================================
    renderizarKpiEquipos(resp) {
        const cont = document.getElementById('kpi-ms-equipo');
        if (cont && resp.equipos) {
            const items = resp.equipos.map((e) => e.equipo);
            for (const val of Array.from(this.kpiSelectedEquipos)) {
                if (!items.includes(val)) this.kpiSelectedEquipos.delete(val);
            }
            const sz = this.kpiSelectedEquipos.size;
            const btnLabel = sz === 0 ? 'Todos los Equipos' : `Equipos (${sz})`;
            const opcionesHtml = items.map((eq) => {
                const checked = this.kpiSelectedEquipos.has(eq) ? 'checked' : '';
                const eqEsc = escapeHtml(eq);
                return `
                    <label class="flex items-center gap-2 px-2.5 py-1.5 hover:bg-slate-100 dark:hover:bg-slate-700/70 rounded cursor-pointer text-xs text-slate-700 dark:text-slate-200">
                        <input type="checkbox" ${checked} onchange="PeriodoModule.toggleFiltroKpiEquipo('${eqEsc.replace(/'/g, "\\'")}', this.checked)" class="rounded border-slate-300 text-[#0B2545] focus:ring-0">
                        <span class="truncate">${eqEsc}</span>
                    </label>`;
            }).join('');

            cont.innerHTML = `
                <button type="button" onclick="document.getElementById('kpi-ms-equipo-menu')?.classList.toggle('hidden')" class="bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg px-2.5 py-1 text-xs font-bold text-slate-800 dark:text-slate-100 flex items-center gap-1.5 cursor-pointer">
                    <span id="kpi-ms-equipo-label">${escapeHtml(btnLabel)}</span>
                    <span class="text-[10px] opacity-60">▾</span>
                </button>
                <div id="kpi-ms-equipo-menu" class="hidden absolute left-0 mt-1 w-52 bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl shadow-xl z-40 p-1.5">
                    <div class="flex items-center justify-between px-2 py-1 border-b border-slate-100 dark:border-slate-700 mb-1">
                        <span class="text-[10px] font-bold uppercase text-slate-400">Equipos</span>
                        <button type="button" onclick="PeriodoModule.limpiarFiltroKpiEquipo()" class="text-[10px] font-bold text-blue-600 dark:text-amber-400 hover:underline cursor-pointer">Todos</button>
                    </div>
                    <div class="max-h-56 overflow-y-auto space-y-0.5">${opcionesHtml}</div>
                </div>`;
        }

        if (!document.body.dataset.kpiOutsideBound) {
            document.addEventListener('click', (e) => {
                if (!e.target.closest('#kpi-ms-equipo')) {
                    document.getElementById('kpi-ms-equipo-menu')?.classList.add('hidden');
                }
            });
            document.body.dataset.kpiOutsideBound = '1';
        }

        this.filtrarKpiEquipos();
    },

    toggleFiltroKpiEquipo(eq, checked) {
        if (checked) this.kpiSelectedEquipos.add(eq);
        else this.kpiSelectedEquipos.delete(eq);
        this.filtrarKpiEquipos();
    },

    limpiarFiltroKpiEquipo() {
        this.kpiSelectedEquipos.clear();
        document.querySelectorAll('#kpi-ms-equipo-menu input[type="checkbox"]').forEach((cb) => {
            cb.checked = false;
        });
        this.filtrarKpiEquipos();
    },

    _actualizarResumenKpiEquipos(lista) {
        const resCont = document.getElementById('kpi-equipos-resumen');
        if (!resCont) return;

        const calcGrupo = (tipo) => {
            const sub = lista.filter((e) => e.tipo_flota === tipo);
            const hrsNom = sub.reduce((a, e) => a + (e.hrs_nom || 0), 0);
            const hrsDisp = sub.reduce((a, e) => a + (e.hrs_disp || 0), 0);
            const hrsEf = sub.reduce((a, e) => a + (e.hrs_ef || 0), 0);
            const tonR = sub.reduce((a, e) => a + (e.ton_real || 0), 0);
            const tonP = sub.reduce((a, e) => a + (e.ton_plan || 0), 0);
            const dfR = hrsNom > 0 ? (hrsDisp / hrsNom) * 100 : 0;
            const utbdR = hrsDisp > 0 ? (hrsEf / hrsDisp) * 100 : 0;
            const rendR = hrsEf > 0 ? tonR / hrsEf : 0;
            const pNom = sub.reduce((a, e) => a + (e.hrs_nom_plan || 0), 0);
            const pDisp = sub.reduce((a, e) => a + (e.hrs_disp_plan || 0), 0);
            const pOp = sub.reduce((a, e) => a + (e.hrs_op_plan || 0), 0);

            const dfP = pNom > 0
                ? sub.reduce((a, e) => a + (e.df_plan_pct || 0) * (e.hrs_nom_plan || 0), 0) / pNom
                : (sub.length > 0 ? sub.reduce((a, e) => a + (e.df_plan_pct || 0), 0) / sub.length : 0);
            const utbdP = pDisp > 0
                ? sub.reduce((a, e) => a + (e.utbd_plan_pct || 0) * (e.hrs_disp_plan || 0), 0) / pDisp
                : (sub.length > 0 ? sub.reduce((a, e) => a + (e.utbd_plan_pct || 0), 0) / sub.length : 0);
            const rendP = pOp > 0
                ? sub.reduce((a, e) => a + (e.rend_plan || 0) * (e.hrs_op_plan || 0), 0) / pOp
                : (sub.length > 0 ? sub.reduce((a, e) => a + (e.rend_plan || 0), 0) / sub.length : 0);
            const cumpl = tonP > 0 ? (tonR / tonP) * 100 : (tonR > 0 ? 100 : 0);
            return {
                df_real_pct: dfR.toFixed(1),
                df_plan_pct: dfP.toFixed(1),
                utbd_real_pct: utbdR.toFixed(1),
                utbd_plan_pct: utbdP.toFixed(1),
                rend_real: rendR,
                rend_plan: rendP,
                ton_real: tonR,
                ton_plan: tonP,
                cumpl_pct: cumpl.toFixed(1),
            };
        };

        const c = calcGrupo('CARGUIO');
        const t = calcGrupo('TRANSPORTE');

        resCont.innerHTML = `
            <div class="bg-white dark:bg-slate-900 rounded-xl shadow-sm border border-slate-200 dark:border-slate-800 p-4 relative">
                <img src="/static/img/fel.svg" alt="Carguío" class="w-10 h-10 absolute top-3 right-3 dark:invert opacity-90">
                <div class="flex items-center gap-2 mb-2 pr-12">
                    <span class="text-xs font-bold uppercase text-slate-500">Resumen Carguío</span>
                    <span class="text-[11px] font-bold px-2 py-0.5 rounded ${Number(c.cumpl_pct) >= 100 ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300' : 'bg-rose-50 text-rose-700 dark:bg-rose-950/40 dark:text-rose-300'}">${c.cumpl_pct}% Cumpl.</span>
                </div>
                <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs pt-2 border-t border-slate-100 dark:border-slate-800">
                    <div><span class="text-[13px] font-semibold text-slate-500 dark:text-slate-400 block">Disponibilidad</span><strong class="text-slate-800 dark:text-white">${c.df_real_pct}%</strong> <span class="text-[10px] text-slate-400">/ ${c.df_plan_pct}%</span></div>
                    <div><span class="text-[13px] font-semibold text-slate-500 dark:text-slate-400 block">UEBD</span><strong class="text-slate-800 dark:text-white">${c.utbd_real_pct}%</strong> <span class="text-[10px] text-slate-400">/ ${c.utbd_plan_pct}%</span></div>
                    <div><span class="text-[13px] font-semibold text-slate-500 dark:text-slate-400 block">Rendimiento</span><strong class="text-slate-800 dark:text-white">${fmt(c.rend_real)}</strong> <span class="text-[10px] text-slate-400">/ ${fmt(c.rend_plan)}</span></div>
                    <div><span class="text-[13px] font-semibold text-slate-500 dark:text-slate-400 block">Tonelaje</span><strong class="text-slate-800 dark:text-white">${fmt(c.ton_real)}</strong> <span class="text-[10px] text-slate-400">/ ${fmt(c.ton_plan)}</span></div>
                </div>
            </div>
            <div class="bg-white dark:bg-slate-900 rounded-xl shadow-sm border border-slate-200 dark:border-slate-800 p-4 relative">
                <img src="/static/img/caex.svg" alt="Transporte" class="w-10 h-10 absolute top-3 right-3 dark:invert opacity-90">
                <div class="flex items-center gap-2 mb-2 pr-12">
                    <span class="text-xs font-bold uppercase text-slate-500">Resumen Transporte</span>
                    <span class="text-[11px] font-bold px-2 py-0.5 rounded ${Number(t.cumpl_pct) >= 100 ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300' : 'bg-rose-50 text-rose-700 dark:bg-rose-950/40 dark:text-rose-300'}">${t.cumpl_pct}% Cumpl.</span>
                </div>
                <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs pt-2 border-t border-slate-100 dark:border-slate-800">
                    <div><span class="text-[13px] font-semibold text-slate-500 dark:text-slate-400 block">Disponibilidad</span><strong class="text-slate-800 dark:text-white">${t.df_real_pct}%</strong> <span class="text-[10px] text-slate-400">/ ${t.df_plan_pct}%</span></div>
                    <div><span class="text-[13px] font-semibold text-slate-500 dark:text-slate-400 block">UEBD</span><strong class="text-slate-800 dark:text-white">${t.utbd_real_pct}%</strong> <span class="text-[10px] text-slate-400">/ ${t.utbd_plan_pct}%</span></div>
                    <div><span class="text-[13px] font-semibold text-slate-500 dark:text-slate-400 block">Rendimiento</span><strong class="text-slate-800 dark:text-white">${fmt(t.rend_real)}</strong> <span class="text-[10px] text-slate-400">/ ${fmt(t.rend_plan)}</span></div>
                    <div><span class="text-[13px] font-semibold text-slate-500 dark:text-slate-400 block">Tonelaje</span><strong class="text-slate-800 dark:text-white">${fmt(t.ton_real)}</strong> <span class="text-[10px] text-slate-400">/ ${fmt(t.ton_plan)}</span></div>
                </div>
            </div>
        `;
    },

    filtrarKpiEquipos() {
        const fIni = document.getElementById('periodo-fecha-inicio')?.value;
        const fFin = document.getElementById('periodo-fecha-fin')?.value;
        const resp = this.cache[`kpi_equipos|${fIni}|${fFin}`];
        if (!resp) return;

        const lbl = document.getElementById('kpi-ms-equipo-label');
        if (lbl) {
            const sz = this.kpiSelectedEquipos.size;
            lbl.textContent = sz === 0 ? 'Todos los Equipos' : `Equipos (${sz})`;
        }

        const filtro = document.getElementById('kpi-filtro-flota')?.value || 'ALL';
        const lista = resp.equipos.filter((e) =>
            (filtro === 'ALL' || e.tipo_flota === filtro) &&
            (this.kpiSelectedEquipos.size === 0 || this.kpiSelectedEquipos.has(e.equipo))
        );

        this._actualizarResumenKpiEquipos(lista);
        this._renderChartKpiEquipos(lista);

        const cont = document.getElementById('periodo-tabulator-kpi');
        if (!cont) return;

        const bodyHtml = lista.length === 0
            ? '<tr><td colspan="7" class="py-6 text-center text-slate-400">Sin registros para el período seleccionado</td></tr>'
            : lista.map((r) => {
                const okBadge = r.cumpl_pct >= 90 || r.ton_plan === 0;
                const label = r.cumpl_pct >= 100 || r.ton_plan === 0 ? 'Óptimo' : (r.cumpl_pct >= 90 ? 'En Meta' : 'Desviado');
                const badgeCls = okBadge
                    ? 'bg-emerald-50 dark:bg-emerald-950 text-emerald-600 dark:text-emerald-400'
                    : 'bg-rose-50 dark:bg-rose-950 text-rose-600 dark:text-rose-400';
                const tonCls = r.cumpl_pct >= 100 || r.ton_plan === 0
                    ? 'text-emerald-600 dark:text-emerald-400'
                    : 'text-rose-600 dark:text-rose-400';

                return `
                    <tr class="hover:bg-slate-50/50 dark:hover:bg-slate-800/40 transition">
                        <td class="py-2.5 px-2 font-bold text-slate-900 dark:text-white">${escapeHtml(r.equipo)}</td>
                        <td class="py-2 px-2 text-center">
                            <span class="${badgeCls} px-2 py-0.5 rounded font-bold text-[10px]">${label}</span>
                        </td>
                        <td class="py-2 px-2 text-right font-semibold">${fmt(r.total_viajes)}</td>
                        <td class="py-2 px-2 text-center font-bold">
                            ${r.df_real_pct}% <span class="text-[10px] text-slate-400">/${r.df_plan_pct}%</span>
                        </td>
                        <td class="py-2 px-2 text-center font-bold">
                            ${r.utbd_real_pct}% <span class="text-[10px] text-slate-400">/${r.utbd_plan_pct}%</span>
                        </td>
                        <td class="py-2 px-2 text-center font-bold">
                            ${fmt(r.rend_real)} <span class="text-[10px] text-slate-400 font-normal">/${fmt(r.rend_plan)}</span>
                        </td>
                        <td class="py-2.5 px-2 text-right font-black ${tonCls}">
                            ${fmt(r.ton_real)} Ton <span class="text-[10px] text-slate-400 font-medium">/ ${fmt(r.ton_plan)} Ton (${r.cumpl_pct}%)</span>
                        </td>
                    </tr>`;
            }).join('');

        cont.innerHTML = `
            <div class="overflow-x-auto w-full p-2">
                <table class="w-full text-left text-xs whitespace-nowrap">
                    <thead class="bg-slate-50 dark:bg-slate-800 text-slate-600 dark:text-slate-300 uppercase font-semibold">
                        <tr>
                            <th class="py-1.5 px-2 font-bold">Equipo / Flota</th>
                            <th class="py-1.5 px-2 text-center font-bold">Estatus</th>
                            <th class="py-1.5 px-2 text-right font-bold">Viajes</th>
                            <th class="py-1.5 px-2 text-center font-bold">Disponibilidad</th>
                            <th class="py-1.5 px-2 text-center font-bold">Utilización</th>
                            <th class="py-1.5 px-2 text-center font-bold">Rendimiento</th>
                            <th class="py-1.5 px-2 text-right font-bold">Tonelaje</th>
                        </tr>
                    </thead>
                    <tbody class="divide-y divide-slate-100 dark:divide-slate-800 font-medium">${bodyHtml}</tbody>
                </table>
            </div>`;
    },

    _renderChartKpiEquipos(lista) {
        const canvas = document.getElementById('kpiEquiposChart');
        if (!canvas) return;
        if (this.charts.kpi_equipos) {
            this.charts.kpi_equipos.destroy();
            this.charts.kpi_equipos = null;
        }
        this.charts.kpi_equipos = new Chart(canvas.getContext('2d'), {
            type: 'bar',
            data: {
                labels: lista.map((e) => e.equipo),
                datasets: [
                    { label: 'Real (Ton)', data: lista.map((e) => e.ton_real), backgroundColor: '#0B2545', borderRadius: 4 },
                    { label: 'Plan (Ton)', data: lista.map((e) => e.ton_plan), backgroundColor: '#FFC800', borderRadius: 4 },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                layout: { padding: { top: 22 } },
                plugins: {
                    legend: { display: false },
                    datalabels: {
                        display: (ctx) => (ctx.dataset.data[ctx.dataIndex] || 0) > 0,
                        anchor: 'end',
                        align: 'top',
                        offset: 2,
                        font: { size: 10, weight: 'bold' },
                        color: document.documentElement.classList.contains('dark') ? '#e2e8f0' : '#1e293b',
                        formatter: (v) => fmt(v),
                    },
                },
                scales: { y: { beginAtZero: true } },
            },
        });
    },

    // =========================================================================
    // SUBMÓDULO 3: PERFIL ORIGEN - DESTINO
    // =========================================================================
    _renderMultiSelect(containerId, key, labelAll, labelPlural, items) {
        const cont = document.getElementById(containerId);
        if (!cont) return;

        const selected = this.odSelected[key];
        for (const val of Array.from(selected)) {
            if (!items.includes(val)) selected.delete(val);
        }

        const btnLabel = selected.size === 0 ? labelAll : `${labelPlural} (${selected.size})`;
        const opcionesHtml = (items || []).map((v) => {
            const checked = selected.has(v) ? 'checked' : '';
            const valEsc = escapeHtml(v);
            return `
                <label class="flex items-center gap-2 px-2.5 py-1.5 hover:bg-slate-100 dark:hover:bg-slate-700/70 rounded cursor-pointer text-xs text-slate-700 dark:text-slate-200">
                    <input type="checkbox" ${checked} onchange="PeriodoModule.toggleFiltroOD('${key}', '${valEsc.replace(/'/g, "\\'")}', this.checked)" class="rounded border-slate-300 text-[#0B2545] focus:ring-0">
                    <span class="truncate">${valEsc}</span>
                </label>`;
        }).join('');

        cont.innerHTML = `
            <button type="button" onclick="PeriodoModule.toggleDropdownOD('${containerId}')" class="bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg px-2.5 py-1.5 text-xs font-bold text-slate-800 dark:text-slate-100 flex items-center gap-1.5 cursor-pointer hover:border-slate-300 dark:hover:border-slate-600">
                <span>${escapeHtml(btnLabel)}</span>
                <span class="text-[10px] opacity-60">▾</span>
            </button>
            <div id="${containerId}-menu" class="hidden absolute left-0 mt-1 w-56 bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl shadow-xl z-40 p-1.5">
                <div class="flex items-center justify-between px-2 py-1 border-b border-slate-100 dark:border-slate-700 mb-1">
                    <span class="text-[10px] font-bold uppercase text-slate-400">${escapeHtml(labelPlural)}</span>
                    <button type="button" onclick="PeriodoModule.limpiarFiltroOD('${key}')" class="text-[10px] font-bold text-blue-600 dark:text-amber-400 hover:underline cursor-pointer">Todos</button>
                </div>
                <div class="max-h-56 overflow-y-auto space-y-0.5">${opcionesHtml}</div>
            </div>`;
    },

    toggleDropdownOD(containerId) {
        const menus = ['od-ms-origen-menu', 'od-ms-destino-menu', 'od-ms-categoria-menu'];
        menus.forEach((id) => {
            const el = document.getElementById(id);
            if (!el) return;
            if (id === `${containerId}-menu`) {
                el.classList.toggle('hidden');
            } else {
                el.classList.add('hidden');
            }
        });
    },

    toggleFiltroOD(key, value, checked) {
        if (checked) this.odSelected[key].add(value);
        else this.odSelected[key].delete(value);
        this.filtrarOrigenDestino(true);
    },

    limpiarFiltroOD(key) {
        this.odSelected[key].clear();
        document.querySelectorAll(`#od-ms-${key}-menu input[type="checkbox"]`).forEach((cb) => {
            cb.checked = false;
        });
        this.filtrarOrigenDestino(true);
    },

    renderizarOrigenDestino(resp) {
        if (resp.filtros) {
            this._renderMultiSelect('od-ms-origen', 'origen', 'Todos los Orígenes', 'Orígenes', resp.filtros.origenes);
            this._renderMultiSelect('od-ms-destino', 'destino', 'Todos los Destinos', 'Destinos', resp.filtros.destinos);
            this._renderMultiSelect('od-ms-categoria', 'categoria', 'Todas las Categorías', 'Categorías', resp.filtros.categorias);
        }

        if (!document.body.dataset.odOutsideBound) {
            document.addEventListener('click', (e) => {
                if (!e.target.closest('#od-ms-origen, #od-ms-destino, #od-ms-categoria')) {
                    ['od-ms-origen-menu', 'od-ms-destino-menu', 'od-ms-categoria-menu'].forEach((id) => {
                        document.getElementById(id)?.classList.add('hidden');
                    });
                }
            });
            document.body.dataset.odOutsideBound = '1';
        }

        this.filtrarOrigenDestino(true);
    },

    _esRutaCompletaOD(p) {
        return (
            Number(p.t_viaje_vacio_min || 0) > 0 &&
            Number(p.t_viaje_cargado_min || 0) > 0 &&
            Number(p.t_ciclo_carguio_min || 0) > 0 &&
            p.destino !== 'SIN_DESTINO'
        );
    },

    _actualizarResumenOD(filtrados) {
        const resCont = document.getElementById('od-resumen-cards');
        if (!resCont) return;

        const totViajes = filtrados.reduce((acc, p) => acc + (p.total_viajes || 0), 0);
        const totTon = filtrados.reduce((acc, p) => acc + (p.ton_total || 0), 0);
        const completas = filtrados.filter((p) => this._esRutaCompletaOD(p));
        const baseProm = completas.length > 0 ? completas : filtrados;
        const viajesProm = baseProm.reduce((acc, p) => acc + (p.total_viajes || 0), 0);

        const distMedia = viajesProm > 0
            ? baseProm.reduce((acc, p) => acc + ((p.dist_vacio_km + p.dist_cargado_km) / 2.0) * p.total_viajes, 0) / viajesProm
            : 0;
        const velMedia = viajesProm > 0
            ? baseProm.reduce((acc, p) => acc + ((p.vel_vacio_kmh + p.vel_cargado_kmh) / 2.0) * p.total_viajes, 0) / viajesProm
            : 0;
        const cicloTransp = viajesProm > 0
            ? baseProm.reduce((acc, p) => acc + p.t_ciclo_transporte_min * p.total_viajes, 0) / viajesProm
            : 0;
        const cicloCarg = viajesProm > 0
            ? baseProm.reduce((acc, p) => acc + p.t_ciclo_carguio_min * p.total_viajes, 0) / viajesProm
            : 0;

        resCont.innerHTML = `
            <div class="bg-white dark:bg-slate-900 rounded-xl shadow-sm border border-slate-200 dark:border-slate-800 p-4 relative">
                <img src="/static/img/caex.svg" alt="Viajes" class="w-10 h-10 absolute top-3 right-3 dark:invert">
                <span class="text-[11px] font-bold uppercase text-slate-400">Total Viajes / Tonelaje</span>
                <div class="text-lg font-extrabold text-slate-900 dark:text-white mt-1">${fmt(totViajes)} / ${fmt(totTon)} t</div>
            </div>
            <div class="bg-white dark:bg-slate-900 rounded-xl shadow-sm border border-slate-200 dark:border-slate-800 p-4 relative">
                <img src="/static/img/distancia.svg" alt="Distancia" class="w-10 h-10 absolute top-3 right-3 dark:invert">
                <span class="text-[11px] font-bold uppercase text-slate-400">Distancia Media Global</span>
                <div class="text-lg font-extrabold text-slate-900 dark:text-white mt-1">${distMedia.toFixed(1)} km</div>
            </div>
            <div class="bg-white dark:bg-slate-900 rounded-xl shadow-sm border border-slate-200 dark:border-slate-800 p-4 relative">
                <img src="/static/img/velocidad.svg?v=3" alt="Velocidad" class="w-14 h-12 absolute top-2.5 right-3 dark:invert">
                <span class="text-[11px] font-bold uppercase text-slate-400">Velocidad Media Global</span>
                <div class="text-lg font-extrabold text-slate-900 dark:text-white mt-1">${velMedia.toFixed(1)} km/h</div>
            </div>
            <div class="bg-white dark:bg-slate-900 rounded-xl shadow-sm border border-slate-200 dark:border-slate-800 p-4 relative">
                <img src="/static/img/tiempociclo.svg?v=2" alt="Ciclo" class="w-10 h-10 absolute top-3 right-3 dark:invert">
                <span class="text-[11px] font-bold uppercase text-slate-400">Ciclo Transp. / Carguío</span>
                <div class="text-lg font-extrabold text-slate-900 dark:text-white mt-1">${cicloTransp.toFixed(1)} / ${cicloCarg.toFixed(1)} min</div>
            </div>
        `;
    },

    filtrarOrigenDestino(resetPage = true) {
        if (resetPage) this.page.origen_destino = 1;
        const fIni = document.getElementById('periodo-fecha-inicio')?.value;
        const fFin = document.getElementById('periodo-fecha-fin')?.value;
        const resp = this.cache[`origen_destino|${fIni}|${fFin}`];
        if (!resp) return;

        const actualizarBtn = (id, key, labelAll, labelPlural) => {
            const btn = document.querySelector(`#${id} > button > span:first-child`);
            if (!btn) return;
            const sz = this.odSelected[key].size;
            btn.textContent = sz === 0 ? labelAll : `${labelPlural} (${sz})`;
        };
        actualizarBtn('od-ms-origen', 'origen', 'Todos los Orígenes', 'Orígenes');
        actualizarBtn('od-ms-destino', 'destino', 'Todos los Destinos', 'Destinos');
        actualizarBtn('od-ms-categoria', 'categoria', 'Todas las Categorías', 'Categorías');

        const sOri = this.odSelected.origen;
        const sDes = this.odSelected.destino;
        const sCat = this.odSelected.categoria;

        const filtrados = resp.perfiles.filter((p) =>
            (sOri.size === 0 || sOri.has(p.origen)) &&
            (sDes.size === 0 || sDes.has(p.destino)) &&
            (sCat.size === 0 || sCat.has(p.categoria))
        );

        this._actualizarResumenOD(filtrados);
        const rutasGrafico = filtrados.filter((p) => this._esRutaCompletaOD(p)).slice(0, 10);
        this._renderChartOrigenDestino(rutasGrafico);

        const cont = document.getElementById('periodo-tabulator-od');
        if (!cont) return;

        const totalPages = Math.max(1, Math.ceil(filtrados.length / this.pageSize));
        if (this.page.origen_destino > totalPages) this.page.origen_destino = 1;
        const start = (this.page.origen_destino - 1) * this.pageSize;
        const paginaRows = filtrados.slice(start, start + this.pageSize);

        const bodyHtml = paginaRows.length === 0
            ? '<tr><td colspan="12" class="py-6 text-center text-slate-400">Sin rutas para los filtros seleccionados</td></tr>'
            : paginaRows.map((p) => {
                const esCompleta = this._esRutaCompletaOD(p);
                const badgeIncomp = esCompleta
                    ? ''
                    : ' <span class="ml-1 px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300 text-[9px] font-bold">Incompleto</span>';
                return `
                <tr class="hover:bg-slate-50/50 dark:hover:bg-slate-800/40 transition">
                    <td class="py-2 px-2 font-bold text-slate-900 dark:text-white">${escapeHtml(p.origen)}</td>
                    <td class="py-2 px-2 font-semibold">${escapeHtml(p.destino)}${badgeIncomp}</td>
                    <td class="py-2 px-2 text-center"><span class="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-[10px] font-bold">${escapeHtml(p.categoria)}</span></td>
                    <td class="py-2 px-2 text-right">${fmt(p.total_viajes)}</td>
                    <td class="py-2 px-2 text-right font-bold">${fmt(p.ton_total)}</td>
                    <td class="py-2 px-2 text-right">${Number(p.dist_vacio_km).toFixed(1)} km</td>
                    <td class="py-2 px-2 text-right">${Number(p.dist_cargado_km).toFixed(1)} km</td>
                    <td class="py-2 px-2 text-right">${Number(p.efh_cargado_km).toFixed(1)} km</td>
                    <td class="py-2 px-2 text-right">${Number(p.vel_vacio_kmh).toFixed(1)} km/h</td>
                    <td class="py-2 px-2 text-right">${Number(p.vel_cargado_kmh).toFixed(1)} km/h</td>
                    <td class="py-2 px-2 text-right">${Number(p.t_ciclo_carguio_min).toFixed(1)} min</td>
                    <td class="py-2 px-2 text-right font-bold text-[#0B2545] dark:text-[#FFC800]">${Number(p.t_ciclo_transporte_min).toFixed(1)} min</td>
                </tr>`;
            }).join('');

        cont.innerHTML = `
            <div class="overflow-x-auto w-full p-2">
                <table class="w-full text-left text-xs whitespace-nowrap">
                    <thead class="bg-slate-50 dark:bg-slate-800 text-slate-600 dark:text-slate-300 uppercase font-semibold">
                        <tr>
                            <th class="py-1.5 px-2 font-bold">Origen</th>
                            <th class="py-1.5 px-2 font-bold">Destino</th>
                            <th class="py-1.5 px-2 text-center font-bold">Categoría</th>
                            <th class="py-1.5 px-2 text-right font-bold">Viajes</th>
                            <th class="py-1.5 px-2 text-right font-bold">Ton Total</th>
                            <th class="py-1.5 px-2 text-right font-bold">Dist. Vacío</th>
                            <th class="py-1.5 px-2 text-right font-bold">Dist. Carg.</th>
                            <th class="py-1.5 px-2 text-right font-bold">EFH</th>
                            <th class="py-1.5 px-2 text-right font-bold">Vel. Vacío</th>
                            <th class="py-1.5 px-2 text-right font-bold">Vel. Carg.</th>
                            <th class="py-1.5 px-2 text-right font-bold">Ciclo Carg.</th>
                            <th class="py-1.5 px-2 text-right font-bold">Ciclo Transp.</th>
                        </tr>
                    </thead>
                    <tbody class="divide-y divide-slate-100 dark:divide-slate-800 font-medium">${bodyHtml}</tbody>
                </table>
            </div>
            ${this._paginarHTML(filtrados.length, this.page.origen_destino, 'origen_destino')}`;
    },

    _renderChartOrigenDestino(topRutas) {
        const canvas = document.getElementById('origenDestinoChart');
        if (!canvas) return;
        if (this.charts.origen_destino) {
            this.charts.origen_destino.destroy();
            this.charts.origen_destino = null;
        }
        const totalCicloPlugin = {
            id: 'totalCicloPlugin',
            afterDatasetsDraw(chart) {
                const { ctx } = chart;
                const metaLast = chart.getDatasetMeta(chart.data.datasets.length - 1);
                if (!metaLast || !metaLast.data) return;
                const isDark = document.documentElement.classList.contains('dark');

                ctx.save();
                ctx.font = 'bold 10px Inter, sans-serif';
                ctx.fillStyle = isDark ? '#FFC800' : '#0B2545';
                ctx.textAlign = 'left';
                ctx.textBaseline = 'middle';

                metaLast.data.forEach((bar, index) => {
                    const total = chart.data.datasets.reduce((acc, ds, dsIdx) => {
                        if (chart.isDatasetVisible && !chart.isDatasetVisible(dsIdx)) return acc;
                        return acc + (Number(ds.data[index]) || 0);
                    }, 0);
                    if (total > 0) {
                        ctx.fillText(`${total.toFixed(1)} min`, bar.x + 6, bar.y);
                    }
                });
                ctx.restore();
            },
        };

        const labelsRutas = topRutas.map((r) => `${r.origen} → ${r.destino}`);
        const crearOpciones = () => ({
            indexAxis: 'y',
            responsive: true,
            maintainAspectRatio: false,
            devicePixelRatio: Math.max(window.devicePixelRatio || 1, 2),
            layout: { padding: { right: 62 } },
            plugins: {
                legend: {
                    display: true,
                    position: 'top',
                    labels: { boxWidth: 10, padding: 10, font: { size: 10, weight: 'bold' } },
                },
                datalabels: {
                    display: (ctx) => (Number(ctx.dataset.data[ctx.dataIndex]) || 0) >= 0.8,
                    color: '#ffffff',
                    font: { size: 9, weight: 'bold' },
                    formatter: (v) => Number(v).toFixed(1),
                },
            },
            scales: {
                x: { stacked: true, beginAtZero: true },
                y: { stacked: true },
            },
        });

        this.charts.origen_destino = new Chart(canvas.getContext('2d'), {
            type: 'bar',
            plugins: [totalCicloPlugin],
            data: {
                labels: labelsRutas,
                datasets: [
                    { label: 'Viaje Vacío', data: topRutas.map((r) => r.t_viaje_vacio_min), backgroundColor: '#64748b' },
                    { label: 'Cola', data: topRutas.map((r) => Number(((r.t_cola_carguio_min || 0) + (r.t_cola_descarga_min || 0)).toFixed(2))), backgroundColor: '#f59e0b' },
                    { label: 'Aculatamiento', data: topRutas.map((r) => Number(((r.t_aculatamiento_carguio_min || 0) + (r.t_aculatamiento_descarga_min || 0)).toFixed(2))), backgroundColor: '#6366f1' },
                    { label: 'Carguío', data: topRutas.map((r) => r.t_carguio_min), backgroundColor: '#10b981' },
                    { label: 'Viaje Cargado', data: topRutas.map((r) => r.t_viaje_cargado_min), backgroundColor: '#0B2545' },
                    { label: 'Descarga', data: topRutas.map((r) => r.t_descarga_min), backgroundColor: '#3b82f6' },
                ],
            },
            options: crearOpciones(),
        });

        const canvasCarg = document.getElementById('origenDestinoCarguioChart');
        if (this.charts.origen_destino_carguio) {
            this.charts.origen_destino_carguio.destroy();
            this.charts.origen_destino_carguio = null;
        }
        if (canvasCarg) {
            this.charts.origen_destino_carguio = new Chart(canvasCarg.getContext('2d'), {
                type: 'bar',
                plugins: [totalCicloPlugin],
                data: {
                    labels: labelsRutas,
                    datasets: [
                        { label: 'Hang (Espera)', data: topRutas.map((r) => r.t_carguio_hang_min), backgroundColor: '#f59e0b' },
                        { label: 'Spot (Aculat.)', data: topRutas.map((r) => r.t_carguio_spot_min), backgroundColor: '#6366f1' },
                        { label: 'Carguío', data: topRutas.map((r) => r.t_carguio_cargando_min), backgroundColor: '#10b981' },
                    ],
                },
                options: crearOpciones(),
            });
        }
    },
};

window.PeriodoModule = PeriodoModule;
