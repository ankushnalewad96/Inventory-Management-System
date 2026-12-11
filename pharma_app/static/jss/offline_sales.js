/*
 * Offline billing: sales bills made with no internet.
 *
 *  - New Sale opens from the saved copy when there is no internet (service worker).
 *  - Saving a bill with no internet keeps it on this device (IndexedDB) and shows a
 *    printable bill. It is sent to the server by itself when the internet is back.
 *  - Every bill carries its own id (offline_id): the server saves it once, even if
 *    it is sent twice.
 *  - A bill the server refuses (e.g. stock really ran out) is never thrown away:
 *    it stays here as "needs attention" with the reason, to fix and send again.
 *
 * Bills belong to the signed-in user; another user on the same device does not see
 * or send them.
 */
(function () {
    'use strict';

    var meta = document.querySelector('meta[name="dukaan-offline"]');
    if (!meta || !('indexedDB' in window)) return;

    var USER = meta.getAttribute('data-user');
    var SHOP = meta.getAttribute('data-shop') || '';
    var SALE_URL = meta.getAttribute('data-sale-url');
    var PAGE_CACHE = 'dukaanpro-pages';
    var REFRESH_EVERY = 30 * 60 * 1000;          // saved New Sale page refreshed every 30 min
    var DB_NAME = 'dukaanpro-offline', STORE = 'sales';

    var tr = window.gettext || function (s) { return s; };
    var fmt = window.interpolate || function (f, a) { var i = 0; return f.replace(/%s/g, function () { return a[i++]; }); };
    var ntr = window.ngettext || function (a, b, n) { return n === 1 ? a : b; };

    // ---------------------------------------------------------------- storage
    var dbPromise = null;
    function db() {
        if (!dbPromise) {
            dbPromise = new Promise(function (resolve, reject) {
                var req = indexedDB.open(DB_NAME, 1);
                req.onupgradeneeded = function () {
                    var store = req.result.createObjectStore(STORE, { keyPath: 'id' });
                    store.createIndex('user', 'user');
                };
                req.onsuccess = function () { resolve(req.result); };
                req.onerror = function () { reject(req.error); };
            });
        }
        return dbPromise;
    }
    function tx(mode, work) {
        return db().then(function (d) {
            return new Promise(function (resolve, reject) {
                var t = d.transaction(STORE, mode);
                var result = work(t.objectStore(STORE));
                t.oncomplete = function () { resolve(result && 'result' in result ? result.result : result); };
                t.onerror = function () { reject(t.error); };
            });
        });
    }
    function listMine() {
        return tx('readonly', function (s) { return s.index('user').getAll(USER); })
            .then(function (rows) { return (rows || []).sort(function (a, b) { return a.created < b.created ? -1 : 1; }); });
    }
    function put(rec) { return tx('readwrite', function (s) { s.put(rec); }); }
    function remove(id) { return tx('readwrite', function (s) { s.delete(id); }); }

    // ---------------------------------------------------------------- helpers
    function newBillId() {
        if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
        var a = new Uint8Array(16);
        (window.crypto || window.msCrypto).getRandomValues(a);
        return Array.prototype.map.call(a, function (b) { return ('0' + b.toString(16)).slice(-2); }).join('');
    }
    function localDate(d) {
        d = d || new Date();
        return d.getFullYear() + '-' + ('0' + (d.getMonth() + 1)).slice(-2) + '-' + ('0' + d.getDate()).slice(-2);
    }
    function money(v) { return '₹ ' + (Number(v) || 0).toFixed(2); }
    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
    }
    function when(iso) {
        try { return new Date(iso).toLocaleString([], { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }); }
        catch (e) { return iso; }
    }
    function csrfToken() {
        var m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
        if (m) return decodeURIComponent(m[1]);
        var input = document.querySelector('[name=csrfmiddlewaretoken]');
        return input ? input.value : '';
    }
    function toast(text, kind) {
        var box = document.createElement('div');
        box.className = 'off-toast off-toast-' + (kind || 'ok');
        box.setAttribute('role', 'status');
        box.textContent = text;
        document.body.appendChild(box);
        setTimeout(function () { box.classList.add('off-gone'); }, 6000);
        setTimeout(function () { box.remove(); }, 6600);
    }

    // ---------------------------------------------------------------- keep a bill
    var SKIP_FIELDS = { csrfmiddlewaretoken: 1, action: 1, quotation: 1, offline_sync: 1, offline_date: 1 };

    function queueSale(formData, summary) {
        var fields = [];
        formData.forEach(function (value, key) {
            if (!SKIP_FIELDS[key] && typeof value === 'string') fields.push([key, value]);
        });
        var id = formData.get('offline_id') || newBillId();
        if (!formData.get('offline_id')) fields.push(['offline_id', id]);
        var rec = {
            id: id,
            user: USER,
            shop: SHOP,
            created: new Date().toISOString(),
            date: localDate(),
            fields: fields,
            summary: summary || {},
            status: 'waiting',
            error: '',
        };
        return put(rec).then(function () { refreshBadge(); return rec; });
    }

    // ---------------------------------------------------------------- send them
    var syncing = false;

    function sync() {
        if (syncing || !navigator.onLine) return Promise.resolve();
        syncing = true;
        var saved = [], problems = 0;
        return listMine().then(function (rows) {
            var waiting = rows.filter(function (r) { return r.status === 'waiting'; });
            if (!waiting.length) return;
            setBadgeBusy(true);
            // One at a time, oldest first: stock is used in the order bills were made.
            return waiting.reduce(function (chain, rec) {
                return chain.then(function (stop) {
                    if (stop) return true;
                    return sendOne(rec).then(function (outcome) {
                        if (outcome.saved) saved.push(outcome.invoice);
                        if (outcome.problem) problems++;
                        return outcome.stop;
                    });
                });
            }, Promise.resolve(false));
        }).catch(function () { /* storage not available: nothing to send */ })
          .then(function () {
            syncing = false;
            setBadgeBusy(false);
            refreshBadge();
            if (saved.length) {
                toast(fmt(ntr('%s offline bill saved: %s', '%s offline bills saved: %s', saved.length), [saved.length, saved.join(', ')]), 'ok');
            }
            if (problems) {
                toast(fmt(ntr('%s offline bill needs attention. Tap the offline badge.', '%s offline bills need attention. Tap the offline badge.', problems), [problems]), 'warn');
            }
        });
    }

    function sendOne(rec) {
        var body = new FormData();
        rec.fields.forEach(function (pair) { body.append(pair[0], pair[1]); });
        body.set('offline_id', rec.id);
        body.set('offline_sync', '1');
        body.set('offline_date', rec.date);
        return fetch(SALE_URL, {
            method: 'POST',
            body: body,
            credentials: 'same-origin',
            headers: { 'X-Requested-With': 'XMLHttpRequest', 'X-CSRFToken': csrfToken() },
        }).then(function (response) {
            var type = response.headers.get('content-type') || '';
            // Signed out (sent to the login page), trial over, server busy: try later.
            if (response.redirected || type.indexOf('json') === -1 || response.status === 402 || response.status === 403
                    || response.status === 409 || response.status >= 500) {
                return { stop: true };
            }
            return response.json().then(function (data) {
                if (data && data.success) {
                    return remove(rec.id).then(function () { return { saved: true, invoice: data.invoice_number || '' }; });
                }
                rec.status = 'problem';
                rec.error = (data && (data.error || data.message)) || tr('The server did not accept this bill.');
                return put(rec).then(function () { return { problem: true }; });
            });
        }).catch(function () { return { stop: true }; });   // no internet after all
    }

    // ---------------------------------------------------------------- printable bill
    function receiptHtml(rec) {
        var s = rec.summary || {};
        var rows = (s.items || []).map(function (it) {
            return '<tr><td>' + esc(it.name) + '</td><td class="n">' + esc(it.qty) + (it.unit ? ' ' + esc(it.unit) : '') +
                '</td><td class="n">' + money(it.rate) + '</td><td class="n">' + money(it.amount) + '</td></tr>';
        }).join('');
        return '' +
            '<div class="off-receipt" id="offReceipt">' +
            '<h2>' + esc(rec.shop || s.shop || '') + '</h2>' +
            '<p class="off-receipt-tag">' + esc(tr('Bill made offline')) + ' · ' + esc(when(rec.created)) + '</p>' +
            '<p class="off-receipt-note">' + esc(tr('Bill number is given when the internet is back.')) + '</p>' +
            (s.customer ? '<p><strong>' + esc(tr('Customer')) + ':</strong> ' + esc(s.customer) + '</p>' : '') +
            '<table><thead><tr><th>' + esc(tr('Item')) + '</th><th class="n">' + esc(tr('Qty')) + '</th><th class="n">' +
            esc(tr('Rate')) + '</th><th class="n">' + esc(tr('Amount')) + '</th></tr></thead><tbody>' + rows + '</tbody></table>' +
            '<dl>' +
            '<dt>' + esc(tr('Subtotal')) + '</dt><dd>' + money(s.subtotal) + '</dd>' +
            (Number(s.discount) ? '<dt>' + esc(tr('Discount')) + '</dt><dd>- ' + money(s.discount) + '</dd>' : '') +
            (Number(s.gst) ? '<dt>GST</dt><dd>+ ' + money(s.gst) + '</dd>' : '') +
            '<dt class="big">' + esc(tr('Total')) + '</dt><dd class="big">' + money(s.total) + '</dd>' +
            '<dt>' + esc(tr('Paid')) + '</dt><dd>' + money(s.paid) + '</dd>' +
            (Number(s.due) ? '<dt>' + esc(tr('Due')) + '</dt><dd>' + money(s.due) + '</dd>' : '') +
            '</dl>' +
            '</div>';
    }

    function showReceipt(rec, options) {
        options = options || {};
        closeOverlay();
        var overlay = document.createElement('div');
        overlay.className = 'off-overlay';
        overlay.id = 'offOverlay';
        overlay.innerHTML =
            '<div class="off-sheet" role="dialog" aria-modal="true">' +
            (options.title ? '<p class="off-sheet-title"><i class="fas fa-wifi"></i> ' + esc(options.title) + '</p>' : '') +
            receiptHtml(rec) +
            '<div class="off-actions">' +
            '<button type="button" class="off-btn off-btn-primary" data-act="print"><i class="fas fa-print"></i> ' + esc(tr('Print')) + '</button>' +
            (options.newBill
                ? '<button type="button" class="off-btn" data-act="new"><i class="fas fa-plus"></i> ' + esc(tr('New bill')) + '</button>'
                : '<button type="button" class="off-btn" data-act="close">' + esc(tr('Close')) + '</button>') +
            '</div></div>';
        document.body.appendChild(overlay);
        overlay.addEventListener('click', function (e) {
            var act = e.target.closest('[data-act]');
            if (!act) return;
            var what = act.getAttribute('data-act');
            if (what === 'print') printReceipt();
            if (what === 'close') closeOverlay();
            if (what === 'new') { closeOverlay(); window.location.href = SALE_URL; }
        });
        if (options.print) setTimeout(printReceipt, 300);
    }

    function printReceipt() {
        document.body.classList.add('off-printing');
        window.print();
        setTimeout(function () { document.body.classList.remove('off-printing'); }, 500);
    }

    function closeOverlay() {
        var old = document.getElementById('offOverlay');
        if (old) old.remove();
    }

    // ---------------------------------------------------------------- badge + list
    var badge = null;

    function ensureBadge() {
        if (badge) return badge;
        badge = document.createElement('button');
        badge.type = 'button';
        badge.className = 'off-badge';
        badge.hidden = true;
        badge.addEventListener('click', openList);
        document.body.appendChild(badge);
        return badge;
    }

    function setBadgeBusy(on) { if (badge) badge.classList.toggle('off-busy', on); }

    function refreshBadge() {
        return listMine().then(function (rows) {
            var b = ensureBadge();
            var waiting = rows.filter(function (r) { return r.status === 'waiting'; }).length;
            var problems = rows.length - waiting;
            var offline = !navigator.onLine;
            var parts = [];
            if (offline) parts.push(tr('Offline'));
            if (waiting) parts.push(fmt(ntr('%s bill waiting', '%s bills waiting', waiting), [waiting]));
            if (problems) parts.push(fmt(ntr('%s needs attention', '%s need attention', problems), [problems]));
            b.hidden = !parts.length;
            b.classList.toggle('off-warn', problems > 0);
            b.classList.toggle('off-offline', offline);
            b.innerHTML = '<i class="fas ' + (offline ? 'fa-wifi' : problems ? 'fa-triangle-exclamation' : 'fa-cloud-arrow-up') +
                '" aria-hidden="true"></i> <span>' + esc(parts.join(' · ')) + '</span>';
        }).catch(function () { /* storage blocked: no badge */ });
    }

    function openList() {
        listMine().then(function (rows) {
            closeOverlay();
            var overlay = document.createElement('div');
            overlay.className = 'off-overlay';
            overlay.id = 'offOverlay';
            var items = rows.map(function (r) {
                var s = r.summary || {};
                return '<li class="off-item' + (r.status === 'problem' ? ' off-item-problem' : '') + '" data-id="' + esc(r.id) + '">' +
                    '<div class="off-item-main"><strong>' + esc(s.customer || tr('Customer')) + '</strong> · ' + money(s.total) +
                    '<span class="off-item-when">' + esc(when(r.created)) + '</span></div>' +
                    (r.status === 'problem'
                        ? '<p class="off-item-error"><i class="fas fa-triangle-exclamation"></i> ' + esc(r.error) + '</p>'
                        : '<p class="off-item-wait">' + esc(navigator.onLine ? tr('Sending...') : tr('Will be sent when the internet is back.')) + '</p>') +
                    '<div class="off-item-actions">' +
                    '<button type="button" class="off-btn off-btn-sm" data-act="view">' + esc(tr('View / print')) + '</button>' +
                    (r.status === 'problem' ? '<button type="button" class="off-btn off-btn-sm off-btn-primary" data-act="retry">' + esc(tr('Send again')) + '</button>' : '') +
                    '<button type="button" class="off-btn off-btn-sm off-btn-danger" data-act="delete">' + esc(tr('Delete')) + '</button>' +
                    '</div></li>';
            }).join('');
            overlay.innerHTML =
                '<div class="off-sheet" role="dialog" aria-modal="true">' +
                '<p class="off-sheet-title">' + esc(tr('Bills made offline')) + '</p>' +
                (rows.length ? '<ul class="off-list">' + items + '</ul>' : '<p class="off-empty">' + esc(tr('All offline bills have been sent.')) + '</p>') +
                '<p class="off-help">' + esc(tr('Bills that need attention were not accepted by the server, usually because the stock ran out. Add the stock (purchase), then tap Send again.')) + '</p>' +
                '<div class="off-actions"><button type="button" class="off-btn" data-act="close">' + esc(tr('Close')) + '</button></div>' +
                '</div>';
            document.body.appendChild(overlay);
            overlay.addEventListener('click', function (e) {
                var btn = e.target.closest('[data-act]');
                if (!btn) { if (e.target === overlay) closeOverlay(); return; }
                var act = btn.getAttribute('data-act');
                if (act === 'close') { closeOverlay(); return; }
                var li = btn.closest('[data-id]');
                var rec = li && rows.filter(function (r) { return r.id === li.getAttribute('data-id'); })[0];
                if (!rec) return;
                if (act === 'view') showReceipt(rec);
                if (act === 'retry') {
                    rec.status = 'waiting'; rec.error = '';
                    put(rec).then(function () { closeOverlay(); return sync(); }).then(openListIfAny);
                }
                if (act === 'delete') {
                    // Two taps to delete (no pop-up): the first asks, the second deletes.
                    if (btn.getAttribute('data-sure') !== '1') {
                        btn.setAttribute('data-sure', '1');
                        btn.textContent = tr('Tap again to delete');
                        return;
                    }
                    remove(rec.id).then(function () { refreshBadge(); openList(); });
                }
            });
        });
    }

    function openListIfAny() {
        return listMine().then(function (rows) {
            if (rows.some(function (r) { return r.status === 'problem'; })) openList();
        });
    }

    // ---------------------------------------------------------------- keep New Sale fresh
    function refreshSalePage(force) {
        if (!navigator.onLine || !('caches' in window) || !navigator.serviceWorker || !navigator.serviceWorker.controller) return;
        if (window.location.pathname === SALE_URL) return;   // the service worker saves it on this page
        var last = 0;
        try { last = Number(localStorage.getItem('dukaan-sale-page-at')) || 0; } catch (e) { /* private mode */ }
        if (!force && Date.now() - last < REFRESH_EVERY) return;
        fetch(SALE_URL, { credentials: 'same-origin' }).then(function (response) {
            var type = response.headers.get('content-type') || '';
            if (!response.ok || response.redirected || type.indexOf('text/html') === -1) return;
            return caches.open(PAGE_CACHE).then(function (cache) { return cache.put(SALE_URL, response); }).then(function () {
                try { localStorage.setItem('dukaan-sale-page-at', String(Date.now())); } catch (e) { /* ignore */ }
            });
        }).catch(function () { /* no internet: try next time */ });
    }

    // ---------------------------------------------------------------- start
    window.DukaanOffline = {
        newBillId: newBillId,
        queueSale: queueSale,
        sync: sync,
        showReceipt: showReceipt,
        list: listMine,
        openList: openList,
    };

    function start() {
        refreshBadge();
        setTimeout(function () { sync(); refreshSalePage(false); }, 1500);
        setInterval(sync, 60000);
        window.addEventListener('online', function () { refreshBadge(); sync(); });
        window.addEventListener('offline', refreshBadge);
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
    else start();
})();
