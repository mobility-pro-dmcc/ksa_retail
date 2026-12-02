"""Buying with Purchase Invoices that update stock.

* `make_purchase_invoice_from_sales_invoice`: a Sales Invoice issued by another site (our
  supplier) becomes our draft Purchase Invoice: same items, quantities, rates, UOMs and
  inventory dimension values, Update Stock on, warehouse left empty to be chosen before
  submitting.
* `purchase_for_order`: the POS "Order from supplier" lines of a Sales Order, bought into
  the selling warehouse either with a Purchase Invoice that updates stock, or (the supplier
  delivers) with a Purchase Receipt plus a Purchase Invoice made from it without stock.

The purchase taxes come from this site's Purchase Taxes and Charges Template: the selling
site's tax accounts do not exist here.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, getdate, nowdate

from ksa_retail.pos import dimensions

MONEY_EPSILON = 0.01


# --------------------------------------------------------------------------- shared builder
def build_purchase_invoice(
	supplier: str,
	company: str,
	rows: list[dict],
	warehouse: str | None = None,
	bill_no: str | None = None,
	bill_date=None,
	currency: str | None = None,
):
	"""An unsaved Purchase Invoice with Update Stock on.

	rows: {item_code, qty, rate, uom?, conversion_factor?, dims: {fieldname: value}}.
	ERPNext fills accounts, UOMs and item defaults; rates, dimension values and the
	warehouse are then set exactly as given (no warehouse = left empty)."""
	return _build_purchase(
		"Purchase Invoice",
		supplier,
		company,
		rows,
		warehouse,
		{
			"update_stock": 1,
			"bill_no": bill_no,
			"bill_date": getdate(bill_date) if bill_date else (nowdate() if bill_no else None),
		},
		currency,
	)


def build_purchase_receipt(supplier: str, company: str, rows: list[dict], warehouse: str):
	"""An unsaved Purchase Receipt (the supplier delivered the goods into our warehouse)."""
	return _build_purchase("Purchase Receipt", supplier, company, rows, warehouse, {})


def _build_purchase(doctype, supplier, company, rows, warehouse, values, currency=None):
	from ksa_retail.pos.fulfilment import purchase_tax_template, set_purchase_taxes

	doc = frappe.new_doc(doctype)
	doc.update(
		{
			"supplier": supplier,
			"company": company,
			"posting_date": nowdate(),
			"set_warehouse": warehouse,
			**values,
		}
	)
	if currency:
		doc.currency = currency
	for row in rows:
		item = {"item_code": row["item_code"], "qty": flt(row["qty"])}
		for key in ("uom", "conversion_factor", "item_name", "description"):
			if row.get(key):
				item[key] = row[key]
		doc.append("items", item)

	doc.run_method("set_missing_values")
	for item, row in zip(doc.items, rows, strict=True):
		rate = flt(row["rate"])
		item.update(
			{
				"price_list_rate": rate,
				"discount_percentage": 0,
				"discount_amount": 0,
				"margin_type": None,
				"margin_rate_or_amount": 0,
				"rate": rate,
				"warehouse": warehouse,
				"rejected_warehouse": None,
			}
		)
		for fieldname, value in (row.get("dims") or {}).items():
			if value and item.meta.has_field(fieldname):
				item.set(fieldname, value)
	doc.set_warehouse = warehouse
	if not warehouse:
		doc.flags.ksa_keep_warehouse_empty = True  # see keep_warehouse_empty()
	if purchase_tax_template(company):
		set_purchase_taxes(doc)
	doc.calculate_taxes_and_totals()
	return doc


def keep_warehouse_empty(doc, method=None):
	"""Purchase Invoice validate hook: ERPNext refills empty item warehouses from item
	defaults while validating; a converted invoice keeps them empty until a person picks one."""
	if doc.flags.ksa_keep_warehouse_empty and doc.docstatus == 0:
		doc.set_warehouse = None
		for row in doc.items:
			row.warehouse = None
			row.rejected_warehouse = None


# --------------------------------------------------------------------------- Sales Invoice -> Purchase Invoice
@frappe.whitelist(methods=["POST"])
def make_purchase_invoice_from_sales_invoice(
	doc=None, sales_invoice=None, supplier: str | None = None, company: str | None = None
) -> dict:
	"""Create our draft Purchase Invoice from a supplier's Sales Invoice document.

	`doc` (or `sales_invoice`): the Sales Invoice as JSON or a dict (e.g. the `data` of
	GET /api/resource/Sales Invoice/<name> on the supplier's site).
	`supplier`: our Supplier; default: the Supplier that represents the invoice's company,
	else the one named like it. `company`: ours; default: the user's / site default.

	Idempotent: the supplier invoice number is the Sales Invoice name, so sending the same
	invoice again returns the Purchase Invoice already made from it."""
	source = _source_invoice(doc if doc is not None else sales_invoice)
	frappe.has_permission("Purchase Invoice", "create", throw=True)

	company = company or _default_company()
	supplier = supplier or _supplier_for(source.get("company"))
	bill_no = cstr(source.get("name")).strip()
	if not bill_no:
		frappe.throw(_("The Sales Invoice has no name (it is the supplier invoice number)."))

	existing = frappe.db.get_value(
		"Purchase Invoice",
		{"supplier": supplier, "bill_no": bill_no, "docstatus": ["<", 2], "company": company},
		"name",
	)
	if existing:
		return _result(frappe.get_doc("Purchase Invoice", existing), source, created=False)

	invoice = build_purchase_invoice(
		supplier,
		company,
		_rows_from(source, supplier),
		warehouse=None,
		bill_no=bill_no,
		bill_date=source.get("posting_date"),
		currency=source.get("currency"),
	)
	_copy_transaction_discount(source, invoice)
	invoice.calculate_taxes_and_totals()
	invoice.remarks = _("Created from Sales Invoice {0} of {1}").format(bill_no, source.get("company") or supplier)
	# the warehouse is chosen before submitting; on this site it is mandatory, so the
	# draft is saved without the mandatory check (every other validation still runs)
	invoice.flags.ignore_mandatory = True
	invoice.insert()
	return _result(invoice, source, created=True)


def _source_invoice(raw) -> frappe._dict:
	if isinstance(raw, str):
		try:
			raw = json.loads(raw)
		except ValueError:
			frappe.throw(_("The Sales Invoice must be a JSON document."))
	if isinstance(raw, dict) and isinstance(raw.get("data"), dict) and not raw.get("items"):
		raw = raw["data"]  # the whole /api/resource response
	if not isinstance(raw, dict) or not isinstance(raw.get("items"), list) or not raw["items"]:
		frappe.throw(_("Send the Sales Invoice document with its items."))
	if raw.get("doctype") not in (None, "Sales Invoice"):
		frappe.throw(_("Expected a Sales Invoice, got {0}.").format(raw.get("doctype")))
	if cint(raw.get("is_return")):
		frappe.throw(_("Return (credit note) Sales Invoices are not converted. Make a Debit Note instead."))
	if cint(raw.get("docstatus")) == 2:
		frappe.throw(_("Sales Invoice {0} is cancelled.").format(raw.get("name")))
	return frappe._dict(raw)


def _rows_from(source, supplier: str) -> list[dict]:
	"""Our rows for the seller's lines. Item codes are translated through each Item's
	Supplier Items table (supplier + supplier part no); a few bulk queries whatever the
	length of the invoice."""
	dimension_fields = [d.source for d in dimensions.get_dimensions()]
	lines = sorted(source["items"], key=lambda r: cint(r.get("idx")))
	ours = _our_items(supplier, lines)
	units = _item_units(set(ours.values()))

	rows = []
	for row in lines:
		item_code = ours[cstr(row.get("item_code")).strip()]
		uom = row.get("uom")
		if uom and uom not in units.get(item_code, ()):
			uom = None  # unit unknown here: use the stock UOM (qty and rate converted below)
		qty = flt(row.get("qty")) if uom else flt(row.get("stock_qty")) or flt(row.get("qty"))
		rate = flt(row.get("rate")) if uom else flt(row.get("stock_uom_rate")) or flt(row.get("rate"))
		if qty <= 0:
			frappe.throw(_("Row {0}: quantity must be positive.").format(row.get("idx")))
		rows.append(
			{
				"item_code": item_code,
				"qty": qty,
				"rate": rate,
				"uom": uom,
				"conversion_factor": flt(row.get("conversion_factor")) if uom else None,
				"dims": {f: row.get(f) for f in dimension_fields if row.get(f)},
			}
		)
	return rows


def _our_items(supplier: str, lines: list[dict]) -> dict[str, str]:
	"""{seller's item code: our Item}. First the Item whose Supplier Items table has this
	supplier with that Supplier Part No; else an Item with the very same code. Every
	unmatched or ambiguous code is reported at once."""
	names = {}
	for row in lines:
		code = cstr(row.get("item_code")).strip()
		if not code:
			frappe.throw(_("Row {0} has no item code.").format(row.get("idx")))
		names.setdefault(code, row.get("item_name") or "")
	codes = list(names)

	by_part_no: dict[str, set] = {}
	for part_no, item in frappe.db.sql(
		"""select isup.supplier_part_no, isup.parent
		from `tabItem Supplier` isup join `tabItem` item on item.name = isup.parent
		where isup.parenttype = 'Item' and isup.supplier = %s and isup.supplier_part_no in %s
			and item.disabled = 0""",
		(supplier, tuple(codes)),
	):
		by_part_no.setdefault(part_no, set()).add(item)

	same_code = set(
		frappe.get_all(
			"Item",
			filters={"name": ["in", [c for c in codes if c not in by_part_no]], "disabled": 0},
			pluck="name",
		)
	) if len(by_part_no) < len(codes) else set()

	ours, ambiguous, missing = {}, [], []
	for code in codes:
		matches = by_part_no.get(code)
		if matches and len(matches) == 1:
			ours[code] = next(iter(matches))
		elif matches:
			ambiguous.append(f"{code} → {', '.join(sorted(matches))}")
		elif code in same_code:
			ours[code] = code
		else:
			missing.append(f"{code} {names[code]}".strip())
	if missing or ambiguous:
		problems = []
		if missing:
			problems.append(
				_("No item has these Supplier Part Nos for supplier {0} (Item > Supplier Items): {1}").format(
					frappe.bold(supplier), "; ".join(missing)
				)
			)
		if ambiguous:
			problems.append(
				_("Supplier Part No used by more than one item: {0}").format("; ".join(ambiguous))
			)
		frappe.throw("<br>".join(problems), title=_("Unknown Items"))
	return ours


def _item_units(item_codes: set[str]) -> dict[str, set]:
	"""Units each item can be bought in: its stock UOM and its UOM conversions."""
	if not item_codes:
		return {}
	units: dict[str, set] = {}
	for name, uom in frappe.get_all(
		"Item", filters={"name": ["in", list(item_codes)]}, fields=["name", "stock_uom"], as_list=True
	):
		units.setdefault(name, set()).add(uom)
	for name, uom in frappe.get_all(
		"UOM Conversion Detail",
		filters={"parent": ["in", list(item_codes)], "parenttype": "Item"},
		fields=["parent", "uom"],
		as_list=True,
	):
		units.setdefault(name, set()).add(uom)
	return units


def _copy_transaction_discount(source, invoice) -> None:
	if flt(source.get("discount_amount")) <= 0 and flt(source.get("additional_discount_percentage")) <= 0:
		return
	invoice.apply_discount_on = source.get("apply_discount_on") or "Grand Total"
	if flt(source.get("additional_discount_percentage")) > 0:
		invoice.additional_discount_percentage = flt(source["additional_discount_percentage"])
	else:
		invoice.discount_amount = flt(source["discount_amount"])


def _supplier_for(source_company: str | None) -> str:
	if not source_company:
		frappe.throw(_("Pass the supplier: the Sales Invoice has no company."))
	supplier = (
		frappe.db.get_value("Supplier", {"represents_company": source_company, "disabled": 0}, "name")
		if frappe.get_meta("Supplier").has_field("represents_company")
		else None
	)
	supplier = (
		supplier
		or frappe.db.get_value("Supplier", {"name": source_company, "disabled": 0}, "name")
		or frappe.db.get_value("Supplier", {"supplier_name": source_company, "disabled": 0}, "name")
	)
	if not supplier:
		frappe.throw(
			_(
				"No supplier for {0}. Create a Supplier with that name (or one that represents that company), "
				"or pass the supplier."
			).format(frappe.bold(source_company)),
			title=_("Supplier Not Found"),
		)
	return supplier


def _default_company() -> str:
	company = frappe.defaults.get_user_default("Company") or frappe.db.get_single_value(
		"Global Defaults", "default_company"
	)
	if not company:
		frappe.throw(_("Pass the company: no default company is set."))
	return company


def _result(invoice, source, created: bool) -> dict:
	source_total = flt(source.get("rounded_total")) or flt(source.get("grand_total"))
	total = flt(invoice.get("rounded_total")) or flt(invoice.grand_total)
	return {
		"name": invoice.name,
		"created": created,
		"docstatus": invoice.docstatus,
		"supplier": invoice.supplier,
		"bill_no": invoice.bill_no,
		"grand_total": total,
		"source_grand_total": source_total,
		# taxes come from our purchase template: a difference means they differ from the seller's
		"difference": flt(total - source_total, 2) if source_total else None,
	}


# --------------------------------------------------------------------------- POS: order from supplier
def default_purchase_rates(item_codes, supplier: str | None = None) -> dict[str, float]:
	"""Suggested buying rate per stock UOM: buying price list (the supplier's, else Buying
	Settings), then the item's last purchase rate, then its valuation rate."""
	from ksa_retail.pos import margins

	codes = sorted(set(item_codes or []))
	if not codes:
		return {}
	price_list = (supplier and frappe.get_cached_value("Supplier", supplier, "default_price_list")) or (
		frappe.db.get_single_value("Buying Settings", "buying_price_list")
	)
	rates: dict[str, float] = {}
	if price_list:
		today = getdate()
		for row in frappe.get_all(
			"Item Price",
			filters={"price_list": price_list, "item_code": ["in", codes], "buying": 1},
			fields=["item_code", "price_list_rate", "valid_from", "valid_upto", "supplier"],
			order_by="valid_from desc",
		):
			if row.supplier and row.supplier != supplier:
				continue
			if (row.valid_upto and getdate(row.valid_upto) < today) or (
				row.valid_from and getdate(row.valid_from) > today
			):
				continue
			rates.setdefault(row.item_code, flt(row.price_list_rate))
	missing = [c for c in codes if not rates.get(c)]
	if missing:
		rates.update({c: r for c, r in margins.valuation_rates(missing, None).items() if r})
	return {c: flt(rates.get(c), 2) for c in codes}


def purchase_for_order(
	order, bill_no: str | None, rates: dict[str, float], supplier_delivers: bool = False
) -> list[tuple]:
	"""Buys the order's "from supplier" lines into the order's warehouse, per supplier:

	* default: a Purchase Invoice with Update Stock on;
	* `supplier_delivers`: a Purchase Receipt (stock comes in with it) and a Purchase
	  Invoice made from that receipt, Update Stock off.

	The Purchase Invoice is submitted when the supplier's invoice number is known (or not
	required); otherwise it is a draft to complete in ERPNext. Without a receipt, the lines
	can be delivered only once that invoice is submitted."""
	from ksa_retail.pos.fulfilment import bill_no_required

	by_supplier: dict[str, list] = {}
	for row in order.items:
		if row.get("ksa_supplier"):
			by_supplier.setdefault(row.ksa_supplier, []).append(row)
	if not by_supplier:
		return []
	frappe.has_permission("Purchase Invoice", "create", throw=True)
	if supplier_delivers:
		frappe.has_permission("Purchase Receipt", "submit", throw=True)
	submit = bool(bill_no) or not bill_no_required()
	if submit:
		frappe.has_permission("Purchase Invoice", "submit", throw=True)
	dimension_fields = [d.source for d in dimensions.order_line_dimensions()]
	created = []
	for supplier, lines in by_supplier.items():
		rows = []
		for line in lines:
			rate = flt((rates or {}).get(line.item_code))
			if rate <= 0:
				frappe.throw(
					_("Enter the purchase rate for {0}.").format(frappe.bold(line.item_code)),
					title=_("Missing Value"),
				)
			rows.append(
				{
					"item_code": line.item_code,
					"qty": flt(line.stock_qty) or flt(line.qty),
					"rate": rate,
					"dims": {f: line.get(f) for f in dimension_fields if line.get(f)},
				}
			)
		warehouse = lines[0].warehouse or order.set_warehouse
		if supplier_delivers:
			receipt = build_purchase_receipt(supplier, order.company, rows, warehouse)
			receipt.ksa_sales_order = order.name
			if bill_no and receipt.meta.has_field("supplier_delivery_note"):
				receipt.supplier_delivery_note = bill_no
			receipt.insert()
			receipt.submit()
			created.append(("Purchase Receipt", receipt.name))
			invoice = _invoice_from_receipt(receipt.name, bill_no)
		else:
			invoice = build_purchase_invoice(supplier, order.company, rows, warehouse=warehouse, bill_no=bill_no)
		invoice.ksa_sales_order = order.name
		if submit:
			invoice.insert()
			invoice.submit()
		else:
			invoice.flags.ignore_mandatory = True  # the supplier invoice number comes later
			invoice.insert()
		created.append(("Purchase Invoice", invoice.name, "created" if submit else "draft"))
	return created


def _invoice_from_receipt(receipt_name: str, bill_no: str | None):
	"""ERPNext's own Purchase Receipt -> Purchase Invoice mapping: linked rows, receipt's
	rates, taxes and dimension values; the stock already came in with the receipt."""
	from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice

	invoice = make_purchase_invoice(receipt_name)
	invoice.update_stock = 0
	invoice.posting_date = nowdate()
	invoice.set_posting_time = 0
	invoice.bill_no = bill_no
	invoice.bill_date = nowdate() if bill_no else None
	return invoice
