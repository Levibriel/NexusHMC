// app/static/js/main.js
let seagullChartInstance = null;
let sidebarVisible = true;

// Inicialización del Tema: Por defecto Modo Claro
if (localStorage.getItem('theme') === 'dark') {
    document.documentElement.classList.add('dark');
} else {
    document.documentElement.classList.remove('dark');
    localStorage.setItem('theme', 'light');
}

if (typeof ChartDataLabels !== 'undefined') {
    Chart.register(ChartDataLabels);
}

function fmt(num) {
    if (num === null || num === undefined || isNaN(num)) return '0';
    return Math.round(num)
        .toString()
        .replace(/\B(?=(\d{3})+(?!\d))/g, ',');
}

function escapeHtml(value) {
    if (value === null || value === undefined) return '';
    return String(value)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

function syncThemeButton() {
    const isDark = document.documentElement.classList.contains('dark');
    const textEl = document.getElementById('theme-text');
    const iconEl = document.getElementById('theme-icon-sun');
    if (textEl) textEl.textContent = isDark ? 'Oscuro' : 'Claro';
    if (iconEl) iconEl.setAttribute('data-lucide', isDark ? 'moon' : 'sun');
}

function toggleSidebar() {
    const sidebar = document.getElementById('sidebar');
    const mainContainer = document.getElementById('main-container');
    const toggleIcon = document.getElementById('sidebar-toggle-icon');
    if (!sidebar || !mainContainer) return;

    if (window.innerWidth < 768) {
        sidebar.classList.toggle('-translate-x-full');
        return;
    }

    sidebarVisible = !sidebarVisible;
    if (sidebarVisible) {
        sidebar.classList.remove('md:-translate-x-full', '-translate-x-full', 'md:translate-x-full');
        sidebar.classList.add('md:translate-x-0');
        mainContainer.classList.remove('md:ml-0');
        mainContainer.classList.add('md:ml-64');
        if (toggleIcon) toggleIcon.setAttribute('data-lucide', 'chevrons-left');
    } else {
        sidebar.classList.remove('md:translate-x-0', 'translate-x-0');
        sidebar.classList.add('md:-translate-x-full');
        mainContainer.classList.remove('md:ml-64');
        mainContainer.classList.add('md:ml-0');
        if (toggleIcon) toggleIcon.setAttribute('data-lucide', 'chevrons-right');
    }

    if (window.lucide) lucide.createIcons();
    setTimeout(() => {
        if (seagullChartInstance) {
            seagullChartInstance.resize();
        }
    }, 310);
}

function toggleTheme() {
    const isDark = document.documentElement.classList.toggle('dark');
    localStorage.setItem('theme', isDark ? 'dark' : 'light');
    syncThemeButton();
    if (window.lucide) lucide.createIcons();
    if (typeof currentView !== 'undefined' && currentView === 'monitoreo' && seagullChartInstance) {
        loadShiftData();
    }
}

function iniciarRelojEnVivo() {
    const relojEl = document.getElementById('live-clock');
    if (!relojEl) return;

    const meses = ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic'];

    function actualizar() {
        const ahora = new Date();
        const dia = String(ahora.getDate()).padStart(2, '0');
        const mes = meses[ahora.getMonth()];
        const anio = ahora.getFullYear();
        const hh = String(ahora.getHours()).padStart(2, '0');
        const mm = String(ahora.getMinutes()).padStart(2, '0');
        const ss = String(ahora.getSeconds()).padStart(2, '0');
        relojEl.textContent = `${dia} ${mes} ${anio} - ${hh}:${mm}:${ss}`;
    }

    actualizar();
    setInterval(actualizar, 1000);
}
