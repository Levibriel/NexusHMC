// app/static/js/loader.js
const VIEWS = {
    monitoreo: '/static/views/horahora.html',
    periodo: '/static/views/periodo.html',
    agente: '/static/views/agente.html'
};

const COMPONENTS = {
    sidebar: '/static/components/sidebar.html',
    header: '/static/components/header.html'
};

let currentView = 'monitoreo';

async function loadComponent(containerId, componentUrl) {
    try {
        const res = await fetch(componentUrl, { cache: 'no-store' });
        if (!res.ok) throw new Error(`Error HTTP ${res.status} al cargar ${componentUrl}`);
        const html = await res.text();
        const container = document.getElementById(containerId);
        if (container) {
            container.innerHTML = html;
        }
    } catch (err) {
        console.error(`Error cargando componente ${componentUrl}:`, err);
    }
}

function inicializarFechaYTurnoDefault() {
    const ahora = new Date();
    const hora = ahora.getHours();
    let turnoAuto = 'A';
    const fechaOperacional = new Date(ahora);

    if (hora >= 8 && hora < 20) {
        turnoAuto = 'A';
    } else {
        turnoAuto = 'B';
        if (hora < 8) {
            fechaOperacional.setDate(fechaOperacional.getDate() - 1);
        }
    }

    const yyyy = fechaOperacional.getFullYear();
    const mm = String(fechaOperacional.getMonth() + 1).padStart(2, '0');
    const dd = String(fechaOperacional.getDate()).padStart(2, '0');
    const fechaStr = `${yyyy}-${mm}-${dd}`;

    const inputFecha = document.getElementById('query-date');
    if (inputFecha) inputFecha.value = fechaStr;

    const selectTurno = document.getElementById('query-shift');
    if (selectTurno) selectTurno.value = turnoAuto;
}

function actualizarNavActiva(viewKey) {
    const botones = [
        { id: 'btn-nav-monitoreo', key: 'monitoreo' },
        { id: 'btn-nav-periodo', key: 'periodo' },
        { id: 'btn-nav-agente', key: 'agente' }
    ];
    const clasesActivas = ['bg-hmcYellow', 'text-hmcDark', 'shadow-md'];
    const clasesInactivas = ['hover:bg-slate-800', 'hover:text-white', 'text-slate-300'];

    botones.forEach(({ id, key }) => {
        const btn = document.getElementById(id);
        if (!btn) return;
        const icon = btn.querySelector('svg, i');
        if (key === viewKey) {
            btn.classList.remove(...clasesInactivas);
            btn.classList.add(...clasesActivas);
            if (icon) icon.classList.add('text-hmcDark');
        } else {
            btn.classList.remove(...clasesActivas);
            btn.classList.add(...clasesInactivas);
            if (icon) icon.classList.remove('text-hmcDark');
        }
    });
}

async function switchView(viewKey) {
    if (!VIEWS[viewKey]) return;

    if (currentView === 'monitoreo' && viewKey !== 'monitoreo' && window.HoraHoraModule) {
        window.HoraHoraModule.unmount();
    }
    currentView = viewKey;

    const mainContainer = document.getElementById('main-content-area');
    const progressBar = document.getElementById('top-progress-bar');

    if (progressBar) {
        progressBar.style.width = '30%';
        progressBar.style.opacity = '1';
    }

    try {
        const res = await fetch(VIEWS[viewKey], { cache: 'no-store' });
        if (!res.ok) throw new Error(`Error HTTP ${res.status} al cargar vista ${viewKey}`);
        const html = await res.text();

        if (mainContainer) {
            mainContainer.innerHTML = html;
        }

        if (typeof lucide !== 'undefined') {
            lucide.createIcons();
        }

        actualizarNavActiva(viewKey);
        if (window.history && window.history.replaceState) {
            window.history.replaceState(null, '', `?view=${encodeURIComponent(viewKey)}`);
        }

        const controlsHorahora = document.getElementById('header-controls-horahora');
        const controlsPeriodo = document.getElementById('header-controls-periodo');
        const titleSpan = document.getElementById('header-view-title');

        if (viewKey === 'monitoreo') {
            if (controlsHorahora) {
                controlsHorahora.classList.remove('hidden');
                controlsHorahora.classList.add('flex');
            }
            if (controlsPeriodo) {
                controlsPeriodo.classList.add('hidden');
                controlsPeriodo.classList.remove('flex');
            }
            if (titleSpan) {
                titleSpan.textContent = 'Monitoreo Hora a Hora';
            }
            if (window.HoraHoraModule) {
                window.HoraHoraModule.mount();
            } else if (typeof loadShiftData === 'function') {
                loadShiftData();
            }
        } else if (viewKey === 'periodo') {
            if (controlsHorahora) {
                controlsHorahora.classList.add('hidden');
                controlsHorahora.classList.remove('flex');
            }
            if (controlsPeriodo) {
                controlsPeriodo.classList.remove('hidden');
                controlsPeriodo.classList.add('flex');
            }
            if (titleSpan) {
                titleSpan.textContent = 'Consulta por Período';
            }
            if (typeof PeriodoModule !== 'undefined') {
                PeriodoModule.initFechasDefault();
                PeriodoModule.cambiarTab(PeriodoModule.activeTab || 'produccion');
            }
        } else if (viewKey === 'agente') {
            if (controlsHorahora) {
                controlsHorahora.classList.add('hidden');
                controlsHorahora.classList.remove('flex');
            }
            if (controlsPeriodo) {
                controlsPeriodo.classList.add('hidden');
                controlsPeriodo.classList.remove('flex');
            }
            if (titleSpan) {
                titleSpan.textContent = 'Nexus AI (Beta)';
            }
            if (typeof AgenteModule !== 'undefined') {
                AgenteModule.init();
            }
        }
    } catch (err) {
        console.error(`Error cargando vista ${viewKey}:`, err);
    } finally {
        if (progressBar) {
            progressBar.style.width = '100%';
            setTimeout(() => {
                progressBar.style.width = '0';
                progressBar.style.opacity = '0';
            }, 300);
        }
    }
}

async function initLayout() {
    await Promise.all([
        loadComponent('sidebar-container', COMPONENTS.sidebar),
        loadComponent('header-container', COMPONENTS.header)
    ]);

    if (typeof syncThemeButton === 'function') {
        syncThemeButton();
    }

    inicializarFechaYTurnoDefault();
    if (typeof iniciarRelojEnVivo === 'function') {
        iniciarRelojEnVivo();
    }

    if (typeof lucide !== 'undefined') {
        lucide.createIcons();
    }

    const params = new URLSearchParams(window.location.search);
    const vistaInicial = VIEWS[params.get('view')] ? params.get('view') : 'monitoreo';
    await switchView(vistaInicial);
}

document.addEventListener('DOMContentLoaded', () => {
    initLayout();
});

window.SPA = {
    loadView: switchView
};
