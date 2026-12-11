# DukaanPro

Billing and stock software for small Indian shops, built with Django.

One app serves five kinds of shop. Each shop type gets only the features it needs:

| Shop type | Extra features |
|---|---|
| General / Kirana store | Loose quantities (2.5 kg), buy in boxes and sell in pieces |
| Stationery | Buy in boxes and sell in pieces |
| Cosmetics / Gifts / Mobile accessories | Standard billing |
| Pharmacy | Batches, expiry dates, FEFO selling, Schedule H1 register, drug licence |
| Hardware | Loose quantities, retail and wholesale prices, quotations, specifications |

Every shop gets:
- GST invoices with the CGST + SGST / IGST split
- Purchases, suppliers and supplier dues
- Customer dues (udhari), sale returns (credit notes) and purchase returns (debit notes)
- Low stock alerts and a dashboard
- English, Hindi and Marathi

The admin sees every shop and can switch a whole shop type on or off from the **Shop types** page.

## Run it on your computer

```bash
python -m venv venv
venv\Scripts\activate            # Windows  (Linux/macOS: source venv/bin/activate)
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Open http://127.0.0.1:8000 and sign in.

To add demo logins for every shop type, with realistic sample data (shops that already have products are skipped):

```bash
python manage.py load_sample_data
```

## Tests

```bash
python manage.py test pharma_app
```

## Translations

Texts are in `pharma_app/locale/<language>/LC_MESSAGES/*.po`. After editing them run:

```bash
python manage.py build_translations            # rebuild the .mo files
python manage.py build_translations --update   # also pick up new texts from the code
```

## Put it live (desktop and mobile app)

DukaanPro is an installable web app (PWA). Once it is on a server with an
https address, shops can use it in any browser **and** install it:

- **Android (Chrome):** open the site, tap the menu, then **Install app** / **Add to Home screen**.
- **iPhone / iPad (Safari):** tap **Share**, then **Add to Home Screen**.
- **Windows / Mac (Chrome or Edge):** click the install icon at the right of the address bar.

It then opens full screen with its own icon, like a normal app. Stock and bills
always come fresh from the server; with no internet it shows a "No internet" page.

### Deploy on Render (recommended)

1. Sign in at https://render.com with GitHub.
2. **New > Blueprint**, pick this repository. `render.yaml` creates the web app
   and a PostgreSQL database in Singapore (closest region to India) and links them.
3. When asked, fill in `DJANGO_SUPERUSER_USERNAME`, `DJANGO_SUPERUSER_EMAIL` and
   `DJANGO_SUPERUSER_PASSWORD` (the admin login created on the first deploy).
   Leave `DJANGO_ALLOWED_HOSTS` empty unless you have your own domain.
4. Wait for the first deploy, then open the `https://<name>.onrender.com` address.

Every push to the branch Render deploys from redeploys automatically. `build.sh` installs packages,
builds translations, collects static files and runs migrations.

Own domain: add it under **Settings > Custom Domains** in Render, then set
`DJANGO_ALLOWED_HOSTS=yourdomain.in,www.yourdomain.in`.

### AI bill reading (New Purchase > Upload Bill)

Shops can photograph or upload a supplier's bill; AI (Anthropic's Claude)
reads it and fills the purchase form for them to check before saving.

1. Create an API key at https://console.anthropic.com (add billing there).
2. On Render: **dukaanpro > Environment > Add Environment Variable**
   `ANTHROPIC_API_KEY` = your key, then **Save, rebuild, and deploy**.
3. Optional: `BILL_SCAN_MODEL` to use a different model (default `claude-sonnet-5-5`).

Without the key the button shows "AI bill reading is not set up yet".
Each bill costs roughly ₹1-3 of AI usage. Bill images are sent to
Anthropic to be read and are not stored by DukaanPro.

### Any other server

Install `requirements.txt`, run `./build.sh`, start
`gunicorn pharmacy.wsgi:application`, and set these environment variables:

| Variable | Value |
|---|---|
| `DJANGO_SECRET_KEY` | a long random value |
| `DJANGO_DEBUG` | `0` |
| `DJANGO_ALLOWED_HOSTS` | your domain(s), comma separated |
| `DATABASE_URL` | `postgres://user:password@host:5432/dbname` (without it, SQLite is used) |

The site must be served over **https**, or phones will not offer to install it.

## Project layout

```
pharmacy/            Django project settings and URLs
pharma_app/
    shop_types.py    which features each shop type has (the one place to change this)
    shop_services.py switching shop types on / off
    models.py        shops, products, batches, purchases, sales, returns, accounts
    *_views.py       pages
    pwa_views.py     installable app: manifest, service worker, offline page
    templates/       HTML pages
    static/          CSS and JavaScript
    locale/          Hindi and Marathi translations
    management/      commands: build_translations, load_sample_data, seed_demo_shops
    tests.py         automated tests
```
