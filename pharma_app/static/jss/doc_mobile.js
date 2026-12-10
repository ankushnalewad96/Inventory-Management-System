/*
 * Invoices, bills, notes and registers on a phone.
 * A table wider than the screen scrolls sideways inside the page (with
 * readable column widths) instead of being cut off. Printing and PDF
 * downloads are not affected: the rules apply only on screens up to 640px.
 */
(function () {
    'use strict';
    var me = document.currentScript;
    var HINT = (me && me.dataset.hint) || 'Swipe the table sideways to see all columns';

    var style = document.createElement('style');
    style.textContent =
        '.doc-scroll-hint { display: none; }' +
        '@media screen and (max-width: 640px) {' +
        '  .doc-scroll { overflow-x: auto; -webkit-overflow-scrolling: touch; }' +
        '  .doc-scroll > table { min-width: 600px; }' +
        '  .doc-scroll > table th:nth-child(2), .doc-scroll > table td:nth-child(2) { min-width: 150px; }' +
        '  .doc-scroll-hint { display: block; margin: 8px 0 4px; font-size: 12px; color: #64748b; }' +
        '}' +
        '@media print {' +
        '  .doc-scroll { overflow: visible !important; }' +
        '  .doc-scroll > table { min-width: 0 !important; }' +
        '  .doc-scroll > table th, .doc-scroll > table td { min-width: 0 !important; }' +
        '  .doc-scroll-hint { display: none !important; }' +
        '}';
    document.head.appendChild(style);

    function wrap() {
        if (!window.matchMedia('(max-width: 640px)').matches) return;
        document.querySelectorAll('table').forEach(function (table) {
            if (table.closest('.doc-scroll')) return;
            var parent = table.parentElement;
            var available = parent.clientWidth;
            // Small tables (totals, 2-3 columns) fit already.
            var cols = table.rows.length ? table.rows[0].cells.length : 0;
            if (cols < 4 && table.scrollWidth <= available + 2) return;
            var box = document.createElement('div');
            box.className = 'doc-scroll';
            parent.insertBefore(box, table);
            box.appendChild(table);
            if (box.scrollWidth > box.clientWidth + 2) {
                var hint = document.createElement('span');
                hint.className = 'doc-scroll-hint';
                hint.textContent = '↔ ' + HINT;
                box.parentNode.insertBefore(hint, box);
            }
        });
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wrap);
    else wrap();
})();
