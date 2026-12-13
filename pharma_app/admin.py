from django import forms
from django.contrib import admin
from django.contrib.admin.helpers import ActionForm
from django.contrib.auth.admin import UserAdmin
from .models import CustomUser, Retailer, Category, Brand, Unit, Product, Purchase, PurchaseItem, Supplier, ProductBatch, Quotation, QuotationItem, SaleReturn, PurchaseReturn


@admin.register(CustomUser)
class CustomUserAdmin(UserAdmin):
    list_display = (
        "username",
        "email",
        "user_type",
        "is_active",
    )


@admin.register(Retailer)
class RetailerAdmin(admin.ModelAdmin):
    list_display = (
        "shop_name",
        "shop_type",
        "owner_name",
        "mobile",
        "city",
        "state",
        "is_active",
        "trial_ends_on",
        "paid_until",
        "access_status",
    )

    list_filter = (
        "shop_type",
        "is_active",
        ("trial_ends_on", admin.EmptyFieldListFilter),
        "paid_until",
    )

    # To let a shop keep using the app, set "Paid until" to the last day of its plan.
    list_editable = ("paid_until",)

    search_fields = (
        "shop_name",
        "owner_name",
        "mobile",
    )

    @admin.display(description="Access")
    def access_status(self, obj):
        state = obj.access_state
        if state in ("trial", "paid"):
            return f"{state} ({obj.access_days_left} days left)"
        return state


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):

    list_display = (
        "retailer",
        "supplier_name",
        "mobile",
        "city",
        "state",
        "credit_days",
        "opening_balance",
        "is_active",
    )

    search_fields = (
        "supplier_name",
        "mobile",
        "gst_number",
    )

    list_filter = (
        "state",
        "is_active",
    )

    ordering = (
        "supplier_name",
    )


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):

    list_display = (
        "product_name",
        "category",
        "brand",
        "unit",
        "purchase_price",
        "selling_price",
        "mrp",
        "current_stock",
        "minimum_stock",
        "gst",
        "is_active",
    )

    search_fields = (
        "product_name",
        "barcode",
        "hsn_code",
    )

    list_filter = (
        "category",
        "brand",
        "unit",
        "is_active",
    )

    ordering = (
        "product_name",
    )


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "category_name",
        "retailer",
    )

    search_fields = (
        "category_name",
        "retailer__shop_name",
    )

    list_filter = (
        "retailer",
    )

    ordering = (
        "category_name",
    )


@admin.register(Brand)
class BrandAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "brand_name",
        "retailer",
    )

    search_fields = (
        "brand_name",
        "retailer__shop_name",
    )

    list_filter = (
        "retailer",
    )

    ordering = (
        "brand_name",
    )


class UnitLooksWrongFilter(admin.SimpleListFilter):
    title = "looks right?"
    parameter_name = "looks"

    def lookups(self, request, model_admin):
        return (("wrong", "Looks wrong (no letters, e.g. \"20\")"), ("ok", "Looks right"))

    def queryset(self, request, queryset):
        from .units import looks_wrong

        if self.value() in ("wrong", "ok"):
            wanted = self.value() == "wrong"
            ids = [u.pk for u in queryset if looks_wrong(u) == wanted]
            return queryset.filter(pk__in=ids)
        return queryset


class UnitMergeForm(ActionForm):
    merge_into = forms.ModelChoiceField(
        queryset=Unit.objects.order_by("name"),
        required=False,
        label="Merge into",
    )


@admin.register(Unit)
class UnitAdmin(admin.ModelAdmin):
    """
    Units are one list shared by all shops. A unit typed by mistake ("20", "1")
    is fixed by merging it into the right one (Pcs, Box...): select it, pick
    "Merge into", run "Merge selected units into...". Products and bills move
    over; the wrong unit is removed. A unit in use cannot be deleted (that
    would delete its products).
    """

    list_display = (
        "id",
        "name",
        "short_name",
        "used_by",
        "looks_right",
    )

    search_fields = (
        "name",
        "short_name",
    )

    ordering = (
        "name",
    )

    list_filter = (UnitLooksWrongFilter,)
    action_form = UnitMergeForm
    actions = ["merge_selected"]

    @admin.display(description="Used by (products, bill lines)")
    def used_by(self, obj):
        from .units import unit_usage

        return unit_usage(obj)

    @admin.display(description="Looks right", boolean=True)
    def looks_right(self, obj):
        from .units import looks_wrong

        return not looks_wrong(obj)

    @admin.action(description="Merge selected units into the unit chosen in \"Merge into\"")
    def merge_selected(self, request, queryset):
        from django.contrib import messages as admin_messages

        from .units import merge_units

        target = Unit.objects.filter(pk=request.POST.get("merge_into") or None).first()
        if target is None:
            self.message_user(request, "Choose the right unit in \"Merge into\" first.", admin_messages.ERROR)
            return
        sources = [u for u in queryset if u.pk != target.pk]
        if not sources:
            self.message_user(request, "Select the wrong unit(s), not only the one to keep.", admin_messages.ERROR)
            return
        moved = merge_units(sources, target)
        self.message_user(
            request,
            f"Merged {', '.join(str(u) for u in sources)} into {target}: {moved} product(s) / bill line(s) moved.",
            admin_messages.SUCCESS,
        )

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)      # deleting a unit deletes its products
        return actions

    def has_delete_permission(self, request, obj=None):
        from .units import unit_usage

        if obj is not None and unit_usage(obj):
            return False
        return super().has_delete_permission(request, obj)


@admin.register(Purchase)
class PurchaseAdmin(admin.ModelAdmin):

    list_display = (
        "bill_number",
        "supplier",
        "retailer",
        "bill_date",
        "grand_total",
        "paid_amount",
        "due_amount",
        "payment_status",
    )

    search_fields = (
        "bill_number",
        "supplier",
        "retailer__shop_name",
    )

    list_filter = (
        "payment_status",
        "bill_date",
    )

    ordering = (
        "-bill_date",
    )


@admin.register(PurchaseItem)
class PurchaseItemAdmin(admin.ModelAdmin):

    list_display = (
        "purchase",
        "product",
        "quantity",
        "free_quantity",
        "purchase_price",
        "selling_price",
        "mrp",
        "amount",
    )

    search_fields = (
        "purchase__bill_number",
        "product__product_name",
        "batch_number",
    )

    list_filter = (
        "unit",
        "gst",
    )

    ordering = (
        "purchase",
    )


from django.contrib import admin

from .models import (
    Customer,
    Sale,
    SaleItem,
    Payment,
    CustomerLedger,
)


# ============================================================
# Customer Admin
# ============================================================

@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    """
    Admin configuration for Customer model.
    """

    list_display = (
        "customer_name",
        "mobile",
        "email",
        "retailer",
        "opening_balance",
        "credit_limit",
        "is_active",
        "created_at",
    )

    list_filter = (
        "is_active",
        "retailer",
        "created_at",
    )

    search_fields = (
        "customer_name",
        "mobile",
        "email",
        "gst_number",
    )

    autocomplete_fields = (
        "retailer",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    ordering = (
        "customer_name",
    )

    list_per_page = 25


# ============================================================
# Sale Item Inline
# ============================================================

class SaleItemInline(admin.TabularInline):
    """
    Display SaleItem records directly inside Sale admin.
    """

    model = SaleItem

    extra = 0

    autocomplete_fields = (
        "product",
        "unit",
    )

    readonly_fields = (
        "amount",
        "created_at",
    )

    fields = (
        "product",
        "unit",
        "quantity",
        "selling_price",
        "mrp",
        "gst",
        "discount",
        "amount",
    )


# ============================================================
# Payment Inline
# ============================================================

class PaymentInline(admin.TabularInline):
    """
    Display payments associated with a sale.
    """

    model = Payment

    extra = 0

    autocomplete_fields = (
        "customer",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    fields = (
        "customer",
        "payment_date",
        "amount",
        "receipt_number",
        "remarks",
    )


# ============================================================
# Customer Ledger Inline
# ============================================================

class CustomerLedgerInline(admin.TabularInline):
    """
    Display ledger entries associated with a sale.
    """

    model = CustomerLedger

    extra = 0

    readonly_fields = (
        "balance",
        "created_at",
    )

    fields = (
        "customer",
        "date",
        "debit",
        "credit",
        "balance",
        "remarks",
    )


# ============================================================
# Sale Admin
# ============================================================

@admin.register(Sale)
class SaleAdmin(admin.ModelAdmin):
    """
    Admin configuration for Sale model.
    """

    list_display = (
        "invoice_number",
        "invoice_date",
        "retailer",
        "customer",
        "grand_total",
        "paid_amount",
        "due_amount",
        "payment_status",
        "created_at",
    )

    list_filter = (
        "payment_status",
        "invoice_date",
        "retailer",
    )

    search_fields = (
        "invoice_number",
        "customer__customer_name",
        "customer__mobile",
    )

    autocomplete_fields = (
        "retailer",
        "customer",
    )

    readonly_fields = (
        "invoice_number",
        "due_amount",
        "payment_status",
        "created_at",
        "updated_at",
    )

    date_hierarchy = "invoice_date"

    ordering = (
        "-invoice_date",
        "-created_at",
    )

    list_per_page = 25

    fieldsets = (
        (
            "Invoice Information",
            {
                "fields": (
                    "retailer",
                    "customer",
                    "invoice_number",
                    "invoice_date",
                )
            },
        ),
        (
            "Amount Details",
            {
                "fields": (
                    "subtotal",
                    "discount",
                    "gst",
                    "grand_total",
                )
            },
        ),
        (
            "Payment Details",
            {
                "fields": (
                    "paid_amount",
                    "due_amount",
                    "payment_status",
                )
            },
        ),
        (
            "Additional Information",
            {
                "fields": (
                    "remarks",
                )
            },
        ),
        (
            "System Information",
            {
                "fields": (
                    "created_at",
                    "updated_at",
                )
            },
        ),
    )

    inlines = (
        SaleItemInline,
        PaymentInline,
    )


# ============================================================
# Sale Item Admin
# ============================================================

@admin.register(SaleItem)
class SaleItemAdmin(admin.ModelAdmin):
    """
    Admin configuration for SaleItem model.
    """

    list_display = (
        "sale",
        "product",
        "unit",
        "quantity",
        "selling_price",
        "mrp",
        "gst",
        "discount",
        "amount",
        "created_at",
    )

    list_filter = (
        "unit",
        "created_at",
    )

    search_fields = (
        "sale__invoice_number",
        "product__product_name",
    )

    autocomplete_fields = (
        "sale",
        "product",
        "unit",
    )

    readonly_fields = (
        "amount",
        "created_at",
    )

    ordering = (
        "-created_at",
    )

    list_per_page = 25


# ============================================================
# Payment Admin
# ============================================================

@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    """
    Admin configuration for Payment model.
    """

    list_display = (
        "payment_date",
        "receipt_number",
        "customer",
        "sale",
        "retailer",
        "amount",
        "created_at",
    )

    list_filter = (
        "payment_date",
        "retailer",
    )

    search_fields = (
        "receipt_number",
        "customer__customer_name",
        "customer__mobile",
        "sale__invoice_number",
    )

    autocomplete_fields = (
        "retailer",
        "customer", 
        "sale",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    date_hierarchy = "payment_date"

    ordering = (
        "-payment_date",
        "-created_at",
    )

    list_per_page = 25


# ============================================================
# Customer Ledger Admin
# ============================================================

@admin.register(CustomerLedger)
class CustomerLedgerAdmin(admin.ModelAdmin):
    """
    Admin configuration for CustomerLedger model.
    """

    list_display = (
        "date",
        "customer",
        "sale",
        "payment",
        "debit",
        "credit",
        "balance",
        "created_at",
    )

    list_filter = (
        "date",
        "created_at",
    )

    search_fields = (
        "customer__customer_name",
        "customer__mobile",
        "sale__invoice_number",
        "payment__receipt_number",
    )

    autocomplete_fields = (
        "customer",
        "sale",
        "payment",
    )

    readonly_fields = (
        "balance",
        "created_at",
    )

    date_hierarchy = "date"

    ordering = (
        "-date",
        "-id",
    )

    list_per_page = 25

@admin.register(ProductBatch)
class ProductBatchAdmin(admin.ModelAdmin):
    # Read-only view: batch stock changes only through purchases and
    # sales so that product stock stays equal to the sum of batches.
    list_display = ("product", "batch_number", "expiry_date", "quantity", "mrp", "retailer")
    list_filter = ("retailer",)
    search_fields = ("product__product_name", "batch_number")
    readonly_fields = ("retailer", "product", "batch_number", "expiry_date", "mrp", "purchase_price", "quantity", "created_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

class QuotationItemInline(admin.TabularInline):
    model = QuotationItem
    extra = 0
    readonly_fields = ("amount",)


@admin.register(Quotation)
class QuotationAdmin(admin.ModelAdmin):
    list_display = ("quotation_number", "retailer", "customer", "quotation_date", "status", "grand_total")
    list_filter = ("status", "retailer")
    search_fields = ("quotation_number", "customer__customer_name", "customer__mobile")
    readonly_fields = ("quotation_number", "converted_sale")
    inlines = [QuotationItemInline]

@admin.register(SaleReturn)
class SaleReturnAdmin(admin.ModelAdmin):
    # Read-only: returns change stock and accounts, so they are made
    # only from the app's return pages.
    list_display = ("credit_note_number", "retailer", "customer", "sale", "return_date", "total", "refund_amount")
    list_filter = ("retailer",)
    search_fields = ("credit_note_number", "sale__invoice_number", "customer__customer_name")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PurchaseReturn)
class PurchaseReturnAdmin(admin.ModelAdmin):
    list_display = ("debit_note_number", "retailer", "supplier", "purchase", "return_date", "total", "refund_amount")
    list_filter = ("retailer",)
    search_fields = ("debit_note_number", "purchase__bill_number", "supplier__supplier_name")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


from .models import ShopTypeService


@admin.register(ShopTypeService)
class ShopTypeServiceAdmin(admin.ModelAdmin):
    # One row per shop type (made by migration 0011). The app's
    # "Shop types" page is the normal place to switch them.
    list_display = ("shop_type", "is_active", "changed_by", "changed_at")
    readonly_fields = ("shop_type", "changed_by", "changed_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        obj.changed_by = request.user
        super().save_model(request, obj, form, change)
