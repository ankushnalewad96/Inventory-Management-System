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

### Upload Bill (New Purchase) - free, no AI needed

Shops upload the supplier's bill and the purchase form fills itself for them
to check before saving. Nothing here costs money to run:

| Bill | How it is read |
|---|---|
| Excel / CSV file from the supplier's billing software | On the server (`openpyxl`, `xlrd`) |
| PDF made by billing software | Text and positions on the server (`pdfplumber`) |
| E-invoice QR code (in the PDF or photo) | On the server (OpenCV) or the phone's own QR reader: exact GSTIN, bill no., date, total, item count |
| Photo | Text recognised **on the shop's phone** (Tesseract.js, loaded from jsDelivr, about 10 MB the first time), then turned into rows on the server |

The app learns per shop (`BillImportMemory`): columns matched by hand once
are reused for bills with the same columns, and every purchase saved from a
bill teaches it which product a printed name means.

Optional paid AI (Anthropic Claude): add `ANTHROPIC_API_KEY` on Render and a
"Read with AI instead" button appears. Without the key nothing is charged.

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
    bill_import.py   Upload Bill without AI: Excel/CSV, PDF, QR, phone photo text
    bill_scan.py     optional paid AI bill reading
    templates/       HTML pages
    static/          CSS and JavaScript
    locale/          Hindi and Marathi translations
    management/      commands: build_translations, load_sample_data, seed_demo_shops
    tests.py         automated tests
```
