/*
 * Forms that keep what was typed (form[data-keep-form]).
 *
 * The form is sent in the background. If the server finds a mistake, its
 * message is shown at the top of the form, the field at fault is marked, and
 * everything typed stays. When it is saved, the page goes on to the next page
 * (the server's redirect, or data-success-url) and the "saved" message shows
 * there. No internet: the form stays, with a message.
 *
 * Page scripts that check the form first keep working: a submit they stop
 * (event.preventDefault) is not sent. A page can also call KeepForm.send(form).
 */
(function () {
    'use strict';

    var tr = window.gettext || function (s) { return s; };
    var NOTICE_KEY = 'keepFormNotice';

    function toast(text, kind) {
        var box = document.createElement('div');
        box.className = 'off-toast off-toast-' + (kind || 'ok');
        box.setAttribute('role', 'status');
        box.textContent = text;
        document.body.appendChild(box);
        setTimeout(function () { box.classList.add('off-gone'); }, 5000);
        setTimeout(function () { box.remove(); }, 5600);
    }

    // "Saved" message carried over to the next page.
    function showCarriedNotice() {
        var text = null;
        try { text = sessionStorage.getItem(NOTICE_KEY); sessionStorage.removeItem(NOTICE_KEY); } catch (e) { /* private mode */ }
        if (text) toast(text, 'ok');
    }

    function showError(form, message, field) {
        var box = form.querySelector('.keep-form-error');
        if (!box) {
            box = document.createElement('div');
            box.className = 'keep-form-error';
            box.setAttribute('role', 'alert');
            form.insertBefore(box, form.firstChild);
        }
        box.textContent = message;
        box.hidden = false;
        form.querySelectorAll('.keep-form-invalid').forEach(function (el) { el.classList.remove('keep-form-invalid'); });
        var input = field && form.querySelector('[name="' + field + '"]');
        if (input) {
            input.classList.add('keep-form-invalid');
            input.addEventListener('input', function clear() {
                input.classList.remove('keep-form-invalid');
                input.removeEventListener('input', clear);
            });
        }
        box.scrollIntoView({ behavior: 'smooth', block: 'center' });
        if (input && typeof input.focus === 'function') setTimeout(function () { input.focus({ preventScroll: true }); }, 350);
    }

    function setBusy(form, busy) {
        form.dataset.sending = busy ? '1' : '';
        // form.elements also has Save buttons placed outside the form (form="id").
        Array.prototype.forEach.call(form.elements, function (button) {
            if (button.type === 'submit') button.disabled = busy;
        });
    }

    async function send(form, options) {
        options = options || {};
        if (form.dataset.sending === '1') return;      // double tap: sent once
        var data = new FormData(form);
        var submitter = options.submitter;
        if (submitter && submitter.name) data.set(submitter.name, submitter.value);
        var box = form.querySelector('.keep-form-error');
        if (box) box.hidden = true;
        setBusy(form, true);

        var response;
        try {
            response = await fetch(form.getAttribute('action') || window.location.href, {
                method: 'POST',
                body: data,
                credentials: 'same-origin',
                headers: { 'X-Requested-With': 'XMLHttpRequest' },
            });
        } catch (error) {
            setBusy(form, false);
            showError(form, tr('No internet connection. Your details are kept. Please try again.'));
            if (options.onError) options.onError();
            return;
        }

        var type = response.headers.get('content-type') || '';
        if (type.indexOf('json') === -1) {
            // A page that answers the old way: follow it, as a normal form would.
            if (response.redirected) { window.location.href = response.url; return; }
            var html = await response.text();
            document.open(); document.write(html); document.close();
            return;
        }

        var reply = await response.json().catch(function () { return null; });
        if (reply && (reply.success || (response.ok && reply.redirect))) {
            var notice = [reply.message, reply.warning].filter(Boolean).join(' ');
            if (notice) { try { sessionStorage.setItem(NOTICE_KEY, notice); } catch (e) { /* ignore */ } }
            window.location.href = reply.redirect || form.dataset.successUrl || window.location.href;
            return;
        }
        setBusy(form, false);
        showError(form,
            (reply && (reply.message || reply.error)) || tr('Could not save. Your details are kept. Please check and try again.'),
            reply && reply.field);
        if (options.onError) options.onError();
    }

    // Runs after the page's own submit checks (they listen on the form itself).
    document.addEventListener('submit', function (event) {
        var form = event.target;
        if (!form.matches || !form.matches('form[data-keep-form]') || event.defaultPrevented) return;
        event.preventDefault();
        send(form, { submitter: event.submitter });
    });

    window.KeepForm = { send: send, showError: showError };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', showCarriedNotice);
    else showCarriedNotice();
})();
