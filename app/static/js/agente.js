// app/static/js/agente.js
const AgenteModule = {
    historial: [],
    _guiaPromptsCargada: false,
    _enviando: false,

    init() {
        const input = document.getElementById('agente-input');
        if (input) input.focus();
        this.cargarGuiaPrompts().then(() => {
            if (localStorage.getItem('nexus_ai_ocultar_guia') !== '1') {
                this.abrirGuiaPrompts();
            }
        });
    },

    async cargarGuiaPrompts() {
        try {
            const resp = await fetch('/static/data/prompts_sugeridos.json', { cache: 'no-store' });
            if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
            const data = await resp.json();
            this._renderizarGuiaPrompts(data);
            this._guiaPromptsCargada = true;
        } catch (err) {
            console.warn('No se pudo cargar prompts_sugeridos.json:', err);
        }
    },

    _renderizarGuiaPrompts(data) {
        const titulo = document.getElementById('agente-prompts-titulo');
        const subtitulo = document.getElementById('agente-prompts-subtitulo');
        const aviso = document.getElementById('agente-prompts-aviso');
        const body = document.getElementById('agente-prompts-body');
        if (!body) return;

        if (titulo && data.titulo) titulo.textContent = data.titulo;
        if (subtitulo && data.subtitulo) subtitulo.textContent = data.subtitulo;
        if (aviso && data.aviso_alcance) aviso.textContent = data.aviso_alcance;

        body.innerHTML = '';
        (data.categorias || []).forEach((cat) => {
            const card = document.createElement('div');
            card.className = 'rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-800/40 p-3 flex flex-col gap-2';

            const header = document.createElement('div');
            header.className = 'flex items-center gap-1.5 text-xs font-bold text-[#0B2545] dark:text-[#FFC800]';
            header.innerHTML = `<i data-lucide="${escapeHtml(cat.icono || 'sparkles')}" class="w-3.5 h-3.5"></i><span>${escapeHtml(cat.nombre || '')}</span>`;
            card.appendChild(header);

            (cat.prompts || []).forEach((item) => {
                const texto = typeof item === 'string' ? item : (item.texto || '');
                const enviarDirecto = typeof item === 'string' ? true : item.enviar_directo !== false;
                if (!texto) return;

                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'text-left text-[11px] leading-snug px-2.5 py-2 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:border-[#FFC800] hover:bg-amber-50/40 dark:hover:bg-slate-800 transition cursor-pointer flex items-center justify-between gap-2';

                const spanTxt = document.createElement('span');
                spanTxt.textContent = texto;
                const spanTag = document.createElement('span');
                spanTag.className = 'text-[10px] font-semibold text-slate-400 flex-shrink-0';
                spanTag.textContent = enviarDirecto ? 'Enviar' : 'Editar';

                btn.appendChild(spanTxt);
                btn.appendChild(spanTag);
                btn.addEventListener('click', () => this.seleccionarPromptSugerido(texto, enviarDirecto));
                card.appendChild(btn);
            });

            body.appendChild(card);
        });

        if (typeof lucide !== 'undefined') lucide.createIcons();
    },

    async abrirGuiaPrompts() {
        if (!this._guiaPromptsCargada) {
            await this.cargarGuiaPrompts();
        }
        const modal = document.getElementById('agente-prompts-modal');
        const chk = document.getElementById('agente-prompts-no-mostrar');
        if (chk) chk.checked = localStorage.getItem('nexus_ai_ocultar_guia') === '1';
        if (modal) modal.classList.remove('hidden');
        if (typeof lucide !== 'undefined') lucide.createIcons();
    },

    cerrarGuiaPrompts() {
        const modal = document.getElementById('agente-prompts-modal');
        const chk = document.getElementById('agente-prompts-no-mostrar');
        if (chk) {
            if (chk.checked) {
                localStorage.setItem('nexus_ai_ocultar_guia', '1');
            } else {
                localStorage.removeItem('nexus_ai_ocultar_guia');
            }
        }
        if (modal) modal.classList.add('hidden');
    },

    seleccionarPromptSugerido(texto, enviarDirecto = true) {
        this.cerrarGuiaPrompts();
        const input = document.getElementById('agente-input');
        if (enviarDirecto) {
            this.enviarRapida(texto);
        } else if (input) {
            input.value = texto;
            input.focus();
        }
    },

    enviarRapida(texto) {
        const input = document.getElementById('agente-input');
        if (input) input.value = texto;
        this.enviarMensaje(texto);
    },

    enviarFormulario(event) {
        event.preventDefault();
        const input = document.getElementById('agente-input');
        if (!input) return;
        const texto = input.value.trim();
        if (!texto) return;
        input.value = '';
        this.enviarMensaje(texto);
    },

    _avatarHMC() {
        return `<div class="w-8 h-8 rounded-lg bg-white border border-slate-200 p-0.5 flex items-center justify-center flex-shrink-0 shadow-sm"><img src="/static/img/HMC.png" alt="Nexus AI" class="w-full h-full object-contain"></div>`;
    },

    _formatearTexto(texto) {
        const mathTokens = [];
        const guardarMath = (expr, displayMode) => {
            const idx = mathTokens.length;
            mathTokens.push({ expr: expr.trim(), displayMode });
            return `@@MATH_${idx}@@`;
        };

        // Extraer bloques LaTeX ($$...$$ y $...$) antes de escapar HTML
        let proc = String(texto || '')
            .replace(/\$\$([\s\S]+?)\$\$/g, (_, e) => guardarMath(e, true))
            .replace(/\$([^\n$]+?)\$/g, (_, e) => guardarMath(e, false));

        let html = escapeHtml(proc)
            .replace(/^###\s+(.+)$/gm, '<div class="font-bold text-[#0B2545] dark:text-[#FFC800] mt-2 mb-0.5">$1</div>')
            .replace(/^---$/gm, '<hr class="my-2 border-slate-200 dark:border-slate-700">')
            .replace(/`([^`]+)`/g, '<code class="px-1 py-0.5 rounded bg-slate-200/70 dark:bg-slate-700/70 font-mono text-[11px]">$1</code>')
            .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
            .replace(/\*([^*\n]+)\*/g, '<em>$1</em>')
            .replace(/\n/g, '<br>');

        html = html.replace(/@@MATH_(\d+)@@/g, (_, idxStr) => {
            const item = mathTokens[Number(idxStr)];
            if (!item) return '';
            if (typeof katex !== 'undefined') {
                try {
                    const rendered = katex.renderToString(item.expr, {
                        throwOnError: false,
                        displayMode: item.displayMode,
                    });
                    return item.displayMode
                        ? `<div class="my-1.5 overflow-x-auto">${rendered}</div>`
                        : rendered;
                } catch (_) {}
            }
            return `<code>${escapeHtml(item.expr)}</code>`;
        });
        return html;
    },

    _footerRespuestaHTML(latenciaMs) {
        const tiempo = latenciaMs !== null && latenciaMs !== undefined
            ? `<span>⏱ ${(latenciaMs / 1000).toFixed(2)}s</span>`
            : '<span></span>';
        return `<div class="mt-2 pt-1.5 border-t border-slate-200/60 dark:border-slate-700/60 flex items-center justify-between gap-3 text-[10px] text-slate-400">
            <div class="flex items-center gap-1.5">
                <button type="button" data-voto="up" class="agente-fb-btn px-1.5 py-0.5 rounded hover:bg-emerald-100 hover:text-emerald-700 dark:hover:bg-emerald-950/50 transition cursor-pointer" title="Respuesta útil">👍</button>
                <button type="button" data-voto="down" class="agente-fb-btn px-1.5 py-0.5 rounded hover:bg-rose-100 hover:text-rose-700 dark:hover:bg-rose-950/50 transition cursor-pointer" title="Respuesta imprecisa o por mejorar">👎</button>
            </div>
            ${tiempo}
        </div>`;
    },

    _enlazarFeedback(bubbleDiv, pregunta, respuesta, fecha, turno) {
        if (!bubbleDiv) return;
        const btns = bubbleDiv.querySelectorAll('.agente-fb-btn');
        btns.forEach((btn) => {
            btn.addEventListener('click', async () => {
                const voto = btn.dataset.voto;
                btns.forEach((b) => { b.disabled = true; b.classList.remove('bg-emerald-100', 'bg-rose-100', 'text-emerald-700', 'text-rose-700'); });
                btn.classList.add(voto === 'up' ? 'bg-emerald-100' : 'bg-rose-100', voto === 'up' ? 'text-emerald-700' : 'text-rose-700');
                try {
                    await API.enviarFeedbackAgente({ mensaje: pregunta, respuesta, fecha, turno, voto });
                } catch (e) {
                    console.warn('No se pudo guardar feedback:', e);
                }
            });
        });
    },

    _agregarBurbuja(autor, texto, esError = false, latenciaMs = null) {
        const cont = document.getElementById('agente-chat-messages');
        if (!cont) return null;

        const seguro = this._formatearTexto(texto);
        const div = document.createElement('div');

        if (autor === 'user') {
            div.className = 'flex items-start justify-end gap-2.5 self-end max-w-[85%]';
            div.innerHTML = `
                <div class="bg-[#0B2545] text-white dark:bg-[#FFC800] dark:text-[#07182E] rounded-xl rounded-tr-none px-3.5 py-2.5 text-xs leading-relaxed">
                    ${seguro}
                </div>`;
        } else {
            const bg = esError
                ? 'bg-rose-50 dark:bg-rose-950/40 text-rose-700 dark:text-rose-300 border border-rose-200 dark:border-rose-800'
                : 'bg-slate-100 dark:bg-slate-800 text-slate-800 dark:text-slate-100';
            const footerHtml = !esError && latenciaMs !== null && latenciaMs !== undefined
                ? this._footerRespuestaHTML(latenciaMs)
                : '';
            div.className = 'flex items-start gap-2.5 max-w-[85%]';
            div.innerHTML = `
                ${this._avatarHMC()}
                <div class="${bg} rounded-xl rounded-tl-none px-3.5 py-2.5 text-xs leading-relaxed">${seguro}${footerHtml}</div>`;
        }

        cont.appendChild(div);
        cont.scrollTop = cont.scrollHeight;
        return div;
    },

    _mostrarCargando(cont) {
        const fases = [
            'Trabajando...',
            'Buscando datos...',
            'Cruzando métricas de Nexus...',
            'Elaborando análisis...',
        ];
        let faseIdx = 0;

        const div = document.createElement('div');
        div.id = 'agente-loading-bubble';
        div.className = 'flex items-start gap-2.5 max-w-[85%]';
        div.innerHTML = `
            ${this._avatarHMC()}
            <div class="bg-slate-100 dark:bg-slate-800 rounded-xl rounded-tl-none px-3.5 py-2.5 text-xs flex items-center gap-2.5">
                <span class="w-3.5 h-3.5 border-2 border-[#0B2545] dark:border-[#FFC800] border-t-transparent rounded-full animate-spin inline-block flex-shrink-0"></span>
                <span id="agente-status-text" class="nexus-shimmer-text font-semibold tracking-tight">${fases[0]}</span>
                <span id="agente-live-timer" class="font-mono font-bold text-[#0B2545] dark:text-[#FFC800] ml-1">0.0s</span>
            </div>`;
        cont.appendChild(div);
        cont.scrollTop = cont.scrollHeight;

        const setStatus = (nuevoTexto) => {
            const stEl = div.querySelector('#agente-status-text');
            if (!stEl || stEl.textContent === nuevoTexto) return;
            stEl.style.opacity = '0.25';
            setTimeout(() => {
                stEl.textContent = nuevoTexto;
                stEl.style.opacity = '1';
            }, 150);
        };

        const inicio = performance.now();
        const timerId = setInterval(() => {
            const el = div.querySelector('#agente-live-timer');
            if (el) {
                el.textContent = `${((performance.now() - inicio) / 1000).toFixed(1)}s`;
            }
        }, 100);

        const faseTimerId = setInterval(() => {
            faseIdx = Math.min(faseIdx + 1, fases.length - 1);
            setStatus(fases[faseIdx]);
        }, 2100);

        return {
            setStatus,
            stop: () => {
                clearInterval(timerId);
                clearInterval(faseTimerId);
                div.remove();
            },
        };
    },

    _fechaLocalYYYYMMDD() {
        const d = new Date();
        const yyyy = d.getFullYear();
        const mm = String(d.getMonth() + 1).padStart(2, '0');
        const dd = String(d.getDate()).padStart(2, '0');
        return `${yyyy}-${mm}-${dd}`;
    },

    limpiarChat() {
        if (this._enviando) return;
        this.historial = [];
        const cont = document.getElementById('agente-chat-messages');
        if (cont) {
            cont.innerHTML = `
                <div class="flex items-start gap-2.5 max-w-[85%]">
                    ${this._avatarHMC()}
                    <div class="bg-slate-100 dark:bg-slate-800 text-slate-800 dark:text-slate-100 rounded-xl rounded-tl-none px-3.5 py-2.5 text-xs leading-relaxed">
                        Hola, soy <strong>Nexus AI (Beta)</strong>. Puedo responder consultas operacionales sobre tonelaje, cumplimiento vs plan, disponibilidad de flota, rendimiento y perfiles Origen-Destino.
                    </div>
                </div>`;
        }
        const input = document.getElementById('agente-input');
        if (input) input.focus();
    },

    async enviarMensaje(texto) {
        if (this._enviando) return;
        this._enviando = true;
        const btn = document.getElementById('agente-btn-enviar');
        const badge = document.getElementById('agente-modo-badge');
        const cont = document.getElementById('agente-chat-messages');
        const fecha = document.getElementById('query-date')?.value || this._fechaLocalYYYYMMDD();
        const turno = document.getElementById('query-shift')?.value || 'A';

        this._agregarBurbuja('user', texto);
        const loader = cont ? this._mostrarCargando(cont) : null;
        if (btn) {
            btn.disabled = true;
            btn.innerHTML = '<span class="w-3.5 h-3.5 border-2 border-current border-t-transparent rounded-full animate-spin"></span><span>Pensando...</span>';
        }

        let streamDiv = null;
        try {
            const res = await API.chatAgenteStream(
                texto,
                fecha,
                turno,
                this.historial,
                (parcial) => {
                    if (!streamDiv) {
                        if (loader) loader.stop();
                        streamDiv = this._agregarBurbuja('ia', parcial, false, null);
                    } else {
                        const bubbleBody = streamDiv.querySelector('div:last-child');
                        if (bubbleBody) bubbleBody.innerHTML = this._formatearTexto(parcial);
                        if (cont) cont.scrollTop = cont.scrollHeight;
                    }
                },
                (statusTxt) => {
                    if (loader && !streamDiv) loader.setStatus(statusTxt);
                }
            );
            if (loader) loader.stop();
            if (badge && res.modo) {
                const labels = {
                    gemini: 'Modo: Gemini IA',
                    fallback: 'Modo: Fallback Operacional',
                    guardrail: 'Modo: Guardrail Dominio',
                };
                badge.textContent = labels[res.modo] || `Modo: ${res.modo}`;
            }
            if (!streamDiv) {
                streamDiv = this._agregarBurbuja('ia', res.respuesta, false, res.latencia_ms);
            } else {
                const bubbleBody = streamDiv.querySelector('div:last-child');
                if (bubbleBody) {
                    bubbleBody.innerHTML = `${this._formatearTexto(res.respuesta)}${this._footerRespuestaHTML(res.latencia_ms)}`;
                }
            }
            this._enlazarFeedback(streamDiv, texto, res.respuesta, fecha, turno);
            if (res.en_dominio) {
                this.historial.push({ role: 'user', text: texto });
                this.historial.push({ role: 'ia', text: res.respuesta });
                if (this.historial.length > 12) {
                    this.historial = this.historial.slice(-12);
                }
            }
        } catch (err) {
            if (loader) loader.stop();
            this._agregarBurbuja('ia', `Error al consultar al agente: ${err.message}`, true);
        } finally {
            this._enviando = false;
            if (btn) {
                btn.disabled = false;
                btn.innerHTML = '<i data-lucide="send" class="w-3.5 h-3.5"></i><span>Enviar</span>';
                if (typeof lucide !== 'undefined') lucide.createIcons();
            }
        }
    },
};

window.AgenteModule = AgenteModule;
