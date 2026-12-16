// app/static/js/api.js
const API = {
    async fetchJSON(url) {
        const response = await fetch(url);
        if (!response.ok) {
            let detail = response.statusText;
            try {
                const errBody = await response.json();
                detail = errBody.detail || errBody.message || detail;
            } catch (_) {
                // Ignorar si la respuesta de error no es JSON
            }
            throw new Error(`Error HTTP ${response.status}: ${detail}`);
        }
        return await response.json();
    },

    // HORA HORA
    async getBalance(fecha, turno) {
        return this.fetchJSON(
            `/api/v1/horahora/balance?fecha=${encodeURIComponent(fecha)}&turno=${encodeURIComponent(turno)}`
        );
    },

    async getCarguio(fecha, turno) {
        return this.fetchJSON(
            `/api/v1/horahora/carguio?fecha=${encodeURIComponent(fecha)}&turno=${encodeURIComponent(turno)}`
        );
    },

    async getTransporte(fecha, turno) {
        return this.fetchJSON(
            `/api/v1/horahora/transporte?fecha=${encodeURIComponent(fecha)}&turno=${encodeURIComponent(turno)}`
        );
    },

    async getAcumSemanaMes(fecha) {
        return this.fetchJSON(`/api/v1/horahora/semanames?fecha=${encodeURIComponent(fecha)}`);
    },

    async getFleetStatus(fecha, turno) {
        return this.fetchJSON(
            `/api/v1/horahora/fleetstatus?fecha=${encodeURIComponent(fecha)}&turno=${encodeURIComponent(turno)}`
        );
    },

    async getCaexVsTon(fecha, turno) {
        return this.fetchJSON(
            `/api/v1/horahora/caex-vs-ton?fecha=${encodeURIComponent(fecha)}&turno=${encodeURIComponent(turno)}`
        );
    },

    async getFleetTimeline(fecha, turno) {
        return this.fetchJSON(
            `/api/v1/horahora/statustimeline?fecha=${encodeURIComponent(fecha)}&turno=${encodeURIComponent(turno)}`
        );
    },

    async getKpiFlotasHora(fecha, turno) {
        return this.fetchJSON(
            `/api/v1/horahora/kpi-flotas-hora?fecha=${encodeURIComponent(fecha)}&turno=${encodeURIComponent(turno)}`
        );
    },

    // PERÍODO
    async getPeriodoProduccion(fechaInicio, fechaFin) {
        return this.fetchJSON(
            `/api/v1/periodo/produccion?fecha_inicio=${encodeURIComponent(fechaInicio)}&fecha_fin=${encodeURIComponent(fechaFin)}`
        );
    },

    async getPeriodoKpiEquipos(fechaInicio, fechaFin) {
        return this.fetchJSON(
            `/api/v1/periodo/kpi-equipos?fecha_inicio=${encodeURIComponent(fechaInicio)}&fecha_fin=${encodeURIComponent(fechaFin)}`
        );
    },

    async getPeriodoOrigenDestino(fechaInicio, fechaFin) {
        return this.fetchJSON(
            `/api/v1/periodo/origen-destino?fecha_inicio=${encodeURIComponent(fechaInicio)}&fecha_fin=${encodeURIComponent(fechaFin)}`
        );
    },

    getPeriodoExportUrl(submodulo, fechaInicio, fechaFin) {
        return `/api/v1/periodo/exportar?submodulo=${encodeURIComponent(submodulo)}&fecha_inicio=${encodeURIComponent(fechaInicio)}&fecha_fin=${encodeURIComponent(fechaFin)}`;
    },

    // AGENTE IA
    async chatAgente(mensaje, fecha, turno, historial = []) {
        const response = await fetch('/api/v1/agente/chat', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ mensaje, fecha, turno, historial }),
        });
        if (!response.ok) {
            let detail = response.statusText;
            try {
                const errBody = await response.json();
                detail = errBody.detail || errBody.message || detail;
            } catch (_) {}
            throw new Error(`Error HTTP ${response.status}: ${detail}`);
        }
        return await response.json();
    },

    async chatAgenteStream(mensaje, fecha, turno, historial = [], onChunk = null, onStatus = null) {
        const response = await fetch('/api/v1/agente/chat/stream', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ mensaje, fecha, turno, historial }),
        });
        if (!response.ok || !response.body) {
            throw new Error(`Error HTTP ${response.status}: ${response.statusText}`);
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder('utf-8');
        let buffer = '';
        let textoCompleto = '';
        let metaDone = { modo: 'gemini', en_dominio: true, latencia_ms: null };

        while (true) {
            const { value, done } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const eventos = buffer.split('\n\n');
            buffer = eventos.pop() || '';

            for (const ev of eventos) {
                const linea = ev.trim();
                if (!linea.startsWith('data:')) continue;
                try {
                    const data = JSON.parse(linea.slice(5).trim());
                    if (data.type === 'reset') {
                        textoCompleto = '';
                    } else if (data.type === 'chunk' && data.text) {
                        textoCompleto += data.text;
                        if (onChunk) onChunk(textoCompleto);
                    } else if (data.type === 'status' && data.text) {
                        if (onStatus) onStatus(data.text);
                    } else if (data.type === 'done') {
                        metaDone = data;
                    }
                } catch (_) {}
            }
        }
        return { respuesta: textoCompleto, ...metaDone };
    },

    async enviarFeedbackAgente(payload) {
        const response = await fetch('/api/v1/agente/feedback', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return await response.json();
    },
};

const UIUtils = {
    toggleSkeleton(targetEl, show, variant = 'periodo') {
        if (!targetEl || !targetEl.parentNode) return;
        const skId = `nexus-skeleton-${variant}`;
        const existing = document.getElementById(skId);

        if (show) {
            if (!existing) {
                const sk = document.createElement('div');
                sk.id = skId;
                sk.className = 'flex flex-col gap-4 w-full';
                const cardHtml = `
                    <div class="bg-white dark:bg-slate-900 rounded-xl border border-slate-200 dark:border-slate-800 p-4 flex flex-col gap-3">
                        <div class="nexus-skeleton h-3 w-28"></div>
                        <div class="nexus-skeleton h-6 w-36"></div>
                        <div class="nexus-skeleton h-2.5 w-24"></div>
                    </div>`;
                const rowsHtml = Array.from({ length: 7 }, () => `
                    <div class="grid grid-cols-6 gap-3 py-2 border-b border-slate-100 dark:border-slate-800/70">
                        <div class="nexus-skeleton h-3.5 col-span-2"></div>
                        <div class="nexus-skeleton h-3.5"></div>
                        <div class="nexus-skeleton h-3.5"></div>
                        <div class="nexus-skeleton h-3.5"></div>
                        <div class="nexus-skeleton h-3.5"></div>
                    </div>`).join('');
                sk.innerHTML = `
                    <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">${cardHtml.repeat(4)}</div>
                    <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
                        <div class="bg-white dark:bg-slate-900 rounded-xl border border-slate-200 dark:border-slate-800 p-4 flex flex-col gap-3">
                            <div class="nexus-skeleton h-3.5 w-48"></div>
                            <div class="nexus-skeleton h-56 w-full"></div>
                        </div>
                        <div class="bg-white dark:bg-slate-900 rounded-xl border border-slate-200 dark:border-slate-800 p-4 flex flex-col gap-3">
                            <div class="nexus-skeleton h-3.5 w-48"></div>
                            <div class="nexus-skeleton h-56 w-full"></div>
                        </div>
                    </div>
                    <div class="bg-white dark:bg-slate-900 rounded-xl border border-slate-200 dark:border-slate-800 p-4 flex flex-col gap-1">
                        <div class="nexus-skeleton h-4 w-56 mb-2"></div>
                        ${rowsHtml}
                    </div>`;
                targetEl.parentNode.insertBefore(sk, targetEl);
            }
            targetEl.style.visibility = 'hidden';
            targetEl.style.position = 'absolute';
            targetEl.style.left = '-9999px';
            targetEl.style.width = '100%';
            targetEl.style.pointerEvents = 'none';
        } else {
            if (existing) existing.remove();
            targetEl.style.visibility = '';
            targetEl.style.position = '';
            targetEl.style.left = '';
            targetEl.style.width = '';
            targetEl.style.pointerEvents = '';
        }
    },
};
window.UIUtils = UIUtils;
