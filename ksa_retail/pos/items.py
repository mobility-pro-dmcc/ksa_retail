"""Creating Items from the POS: the Item DocType's quick entry, as in Desk.

Fields: the item code (only when Items are named by it and it is visible), every Item
field that is mandatory or marked Allow in Quick Entry, and the standard selling rate
(ERPNext turns it into an Item Price on the default selling price list). Left out: fixed-
asset fields (the POS sells stock) and fields fetched from another one (e.g. Country of
Origin from the Brand), which ERPNext fills itself.

Automatic: the item code (naming series) and, when Item Name is read-only, the item name,
built like the Item form does (public/js/item.js):
"<brand abbreviation> <tire size> | <ply rating> | <pattern>".
"""

import frappe
from frappe import _
from frappe.utils import cstr, flt

from ksa_retail.pos.customers import LAYOUT_TYPES, SKIPPED_FORM_FIELD_TYPES, form_field

CHOICES_LIMIT = 2000
SKIPPED_FIELDS = {"is_fixed_asset", "asset_category", "naming_series", "opening_stock"}
NAME_PARTS = ("brand", "ply_rating", "tire_pattern")
TIRE_SIZE_FIELDS = ("custom_tire_size", "tire_size")


def item_form() -> list[dict]:
	frappe.has_permission("Item", "create", throw=True)
	meta = frappe.get_meta("Item")
	defaults = {"stock_uom": frappe.db.get_single_value("Stock Settings", "stock_uom")}
	fields = []
	code = meta.get_field("item_code")
	if _named_by_code(meta) and code and not code.hidden:
		fields.append(form_field(frappe._dict({**code.as_dict(), "reqd": 1}), defaults))
	for df in meta.fields:
		if (
			(df.reqd or df.allow_in_quick_entry)
			and not df.read_only
			and not df.hidden
			and not df.get("is_virtual")
			and df.fieldname not in SKIPPED_FIELDS
			and df.fieldname != "item_code"
			and not (df.fetch_from and not df.fetch_if_empty)
			and df.fieldtype not in SKIPPED_FORM_FIELD_TYPES
			and df.fieldtype not in LAYOUT_TYPES
		):
			fields.append(form_field(df, defaults, CHOICES_LIMIT))
	return fields


def create_item(values: dict) -> dict:
	frappe.has_permission("Item", "create", throw=True)
	allowed = {f["fieldname"] for f in item_form()}
	clean = {k: (cstr(v).strip() if isinstance(v, str) else v) for k, v in (values or {}).items()}
	clean = {k: v for k, v in clean.items() if k in allowed and v not in (None, "")}
	meta = frappe.get_meta("Item")
	if meta.get_field("item_name") and meta.get_field("item_name").read_only:
		clean["item_name"] = build_item_name(clean)
	if not clean.get("item_name"):
		clean["item_name"] = clean.get("item_code")
	if clean.get("standard_rate") is not None:
		clean["standard_rate"] = flt(clean["standard_rate"])
	existing = frappe.db.get_value("Item", {"item_name": clean["item_name"]}, "name")
	if existing:
		frappe.throw(
			_("An item named {0} already exists: {1}.").format(frappe.bold(clean["item_name"]), existing),
			frappe.DuplicateEntryError,
			title=_("Item Exists"),
		)
	_require_fetched_values(meta, clean)
	item = frappe.get_doc({"doctype": "Item", **clean})
	item.insert()
	return {"item_code": item.name, "item_name": item.item_name}


def build_item_name(values: dict) -> str:
	"""Same rule as the Item form script: brand abbreviation + tire size | ply | pattern."""
	brand = values.get("brand")
	abbreviation = brand
	if brand and frappe.get_meta("Brand").has_field("custom_abbreviation"):
		abbreviation = frappe.db.get_value("Brand", brand, "custom_abbreviation") or brand
	size = next((values.get(f) for f in TIRE_SIZE_FIELDS if values.get(f)), None)
	head = " ".join(p for p in (abbreviation, size) if p)
	name = " | ".join(p for p in (head, values.get("ply_rating"), values.get("tire_pattern")) if p)
	if not name:
		frappe.throw(_("Enter the brand, tire size, ply rating and pattern: they make the item name."))
	return name


def _require_fetched_values(meta, values: dict) -> None:
	"""A mandatory field fetched from a link (Country of Origin <- Brand) must have its
	source filled, otherwise say where to fill it instead of a bare "mandatory" error."""
	for df in meta.fields:
		if not (df.reqd and df.fetch_from and "." in df.fetch_from):
			continue
		link_field, source_field = df.fetch_from.split(".", 1)
		link = meta.get_field(link_field)
		if not link or not values.get(link_field):
			continue
		if not frappe.db.get_value(link.options, values[link_field], source_field):
			source_label = frappe.get_meta(link.options).get_label(source_field)
			frappe.throw(
				_("Set {0} on {1} {2}: the item takes its {3} from it.").format(
					_(source_label), _(link.options), frappe.bold(values[link_field]), _(df.label)
				),
				title=_("Missing Value"),
			)


def _named_by_code(meta) -> bool:
	"""ERPNext names Items by their code unless Stock Settings says Naming Series."""
	return frappe.db.get_single_value("Stock Settings", "item_naming_by") != "Naming Series"


# --------------------------------------------------------------------------- brands
def brand_form() -> list[dict]:
	"""The Brand quick entry (mandatory and quick-entry fields): on this site the name, its
	abbreviation (it starts the item names) and its origin (the items' Country of Origin)."""
	frappe.has_permission("Brand", "create", throw=True)
	meta = frappe.get_meta("Brand")
	defaults = {"custom_origin": frappe.db.get_single_value("System Settings", "country")}
	return [
		form_field(df, defaults, CHOICES_LIMIT)
		for df in meta.fields
		if (df.reqd or df.allow_in_quick_entry)
		and not df.read_only
		and not df.hidden
		and not df.get("is_virtual")
		and df.fieldtype not in SKIPPED_FORM_FIELD_TYPES
		and df.fieldtype not in LAYOUT_TYPES
	]


def create_brand(values: dict) -> dict:
	frappe.has_permission("Brand", "create", throw=True)
	allowed = {f["fieldname"] for f in brand_form()}
	clean = {k: cstr(v).strip() for k, v in (values or {}).items() if k in allowed and cstr(v).strip()}
	if clean.get("brand") and frappe.db.exists("Brand", clean["brand"]):
		frappe.throw(_("Brand {0} already exists.").format(frappe.bold(clean["brand"])), frappe.DuplicateEntryError)
	brand = frappe.get_doc({"doctype": "Brand", **clean})
	brand.insert()
	return {"name": brand.name}
