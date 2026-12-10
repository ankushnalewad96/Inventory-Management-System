/*
 * Phone layout helpers (see css/mobile.css). Desktop is not affected:
 * the classes added here only change the look on screens up to 640px.
 *
 * 1. Lists: each table row becomes a card. Column names are copied
 *    into the cells (data-label) so every value keeps its label.
 * 2. Filters: the filter form folds behind one "Search & filter" button.
 * 3. The bottom bar hides while typing, so the keyboard has room.
 */
(function () {
    'use strict';

    var t = window.gettext || function (s) { return s; };
    var SKIP_TABLE = /totals|summary|print|no-m-cards/;

    function text(el) { return (el.textContent || '').replace(/\s+/g, ' ').trim(); }

    function headerLabels(table) {
        var row = table.tHead && table.tHead.rows[table.tHead.rows.length - 1];
        if (!row) return null;
        var labels = [];
        Array.prototype.forEach.call(row.cells, function (th) {
            var span = parseInt(th.getAttribute('colspan') || '1', 10);
            for (var i = 0; i < span; i++) labels.push(text(th));
        });
        return labels;
    }

    function labelRow(tr, labels) {
        var col = 0;
        Array.prototype.forEach.call(tr.cells, function (td, i) {
            var span = parseInt(td.getAttribute('colspan') || '1', 10);
            if (td.tagName !== 'TD' || span > 1) { col += span; return; }
            var label = labels[col] || '';
            col++;
            td.setAttribute('data-label', label);
            var hasBox = td.querySelector('input:not([type=hidden]):not([type=checkbox]):not([type=radio]), select, textarea');
            var onlyButtons = !hasBox && td.querySelector('a, button') && !/[A-Za-z0-9ऀ-ॿ]/.test(text(td));
            // A plain row number ("#") is not worth a line on a phone.
            td.classList.toggle('m-index', label === '#');
            td.classList.toggle('m-input', !!hasBox);
            // Product pickers and long text get the full card width.
            td.classList.toggle('m-wide', !!td.querySelector('select, textarea, .select2-container') || text(td).length > 28);
            td.classList.toggle('m-actions', !!onlyButtons);
            // First real column is the card title (unless it is just a row number).
            td.classList.toggle('m-title', i === 0 && !hasBox && !onlyButtons && label.length > 1);
        });
    }

    function makeCards(table) {
        if (table.dataset.mCards) return;
        if (SKIP_TABLE.test(table.className) || table.closest('details, .modal, [class*="modal"]')) return;
        var labels = headerLabels(table);
        if (!labels || labels.length < 3 || !table.tBodies.length) return;
        table.dataset.mCards = '1';
        table.classList.add('m-cards');
        if (table.parentElement) table.parentElement.classList.add('m-cards-wrap');
        Array.prototype.forEach.call(table.tBodies, function (tbody) {
            var relabel = function () {
                Array.prototype.forEach.call(tbody.rows, function (tr) { labelRow(tr, labels); });
            };
            relabel();
            // Rows added later (e.g. items added to a bill) get labels too.
            new MutationObserver(relabel).observe(tbody, { childList: true });
        });
    }

    function foldFilters(form) {
        if (form.dataset.mFold) return;
        var fields = form.querySelectorAll('input:not([type=hidden]):not([type=submit]):not([type=button]), select');
        if (fields.length < 2) return;
        form.dataset.mFold = '1';
        var params = new URLSearchParams(location.search);
        var active = Array.prototype.filter.call(fields, function (f) {
            return f.name && f.value && params.has(f.name);
        }).length;
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'm-filter-toggle';
        btn.setAttribute('aria-expanded', 'false');
        btn.innerHTML = '<i class="fas fa-sliders"></i><span class="m-filter-label"></span>' +
            (active ? '<span class="m-badge"></span>' : '') + '<i class="fas fa-chevron-down"></i>';
        btn.querySelector('.m-filter-label').textContent = t('Search & filter');
        if (active) btn.querySelector('.m-badge').textContent = active + ' ' + t('applied');
        btn.addEventListener('click', function () {
            var open = !form.classList.toggle('m-collapsed');
            btn.setAttribute('aria-expanded', open ? 'true' : 'false');
        });
        form.classList.add('m-collapsed');
        form.parentNode.insertBefore(btn, form);
    }

    function init() {
        var root = document.querySelector('.page-body') || document.body;
        root.querySelectorAll('table').forEach(makeCards);
        root.querySelectorAll('form.filters-bar, form.db-filter').forEach(foldFilters);
    }

    // Hide the bottom bar while the keyboard is open.
    var TYPING = 'input:not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]), textarea, select';
    document.addEventListener('focusin', function (e) {
        if (e.target.matches && e.target.matches(TYPING)) document.body.classList.add('m-typing');
    });
    document.addEventListener('focusout', function () {
        setTimeout(function () {
            var a = document.activeElement;
            if (!a || !a.matches || !a.matches(TYPING)) document.body.classList.remove('m-typing');
        }, 150);
    });

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
    // Some pages build their tables after loading.
    window.addEventListener('load', init);
})();
