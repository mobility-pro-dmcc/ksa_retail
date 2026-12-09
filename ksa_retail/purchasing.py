"""Buying: always a Purchase Order first, then the documents made from it by ERPNext.

* `make_purchase_invoice_from_sales_invoice`: a Sales Invoice issued by another site (our
  supplier) becomes our draft Purchase Invoice (same items, quantities, rates, UOMs and
  inventory dimension values). Its lines are billed against the supplier's open Purchase
  Orders when there are some (e.g. made by the POS "Order from supplier"): received lines
  against their Purchase Receipt (Update Stock off), the others against the order
  (Update Stock on, the order's warehouse). Lines without an order keep an empty warehouse,
  chosen before submitting.
* `make_purchase_order_from_sales_order`: a supplier's Sales Order becomes our Purchase
  Order (same items through Supplier Part No, quantities, rates; due on its delivery
  dates). Its name, stored as that Sales Order's Customer's Purchase Order, comes back on
  the supplier's Sales Invoice, which is then billed against it.
* `purchase_for_order`: the POS "Order from supplier" lines of a Sales Order: a Purchase
  Order linked to those lines; with supplier delivery also a Purchase Receipt made from
  it. When the supplier's invoice number is known, the Purchase Invoice too (from the
  order with Update Stock on, or from the receipt without); otherwise the supplier's
  Sales Invoice arrives later through the API above and is billed against the order.

Purchase Order rows carry no inventory dimensions (ERPNext does not add them to orders):
the values are set on the receipt / invoice rows made from each order row.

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
def build_purchase_order(
	supplier: str, company: str, rows: list[dict], warehouse: str | None = None, currency: str | None = None
):
	"""An unsaved Purchase Order, due today.

	rows: {item_code, qty, rate, uom?, conversion_factor?, dims?, fields?}; `fields` are set
	on the order row as given (e.g. sales_order / sales_order_item). No warehouse: ERPNext's
	item default."""
	today = nowdate()
	for row in rows:
		row["fields"] = {"schedule_date": today, **(row.get("fields") or {})}
	return _build_purchase(
		"Purchase Order",
		supplier,
		company,
		rows,
		warehouse,
		{"transaction_date": today, "schedule_date": today},
		currency,
	)


def _submit(doc) -> None:
	doc.insert()
	doc.submit()


def _set_rows_from_order(doc, values_by_order_row: dict, warehouse: str | None) -> None:
	"""Rows of a Purchase Invoice / Receipt made from a Purchase Order: dimension values of
	the order row they come from, and the warehouse (none: left empty to be chosen)."""
	for row in doc.items:
		values = values_by_order_row.get(row.get("po_detail") or row.get("purchase_order_item")) or {}
		for fieldname, value in values.items():
			if value and row.meta.has_field(fieldname):
				row.set(fieldname, value)
		row.warehouse = warehouse
		row.rejected_warehouse = None
	doc.set_warehouse = warehouse
	if not warehouse:
		doc.flags.ksa_keep_warehouse_empty = True  # see keep_warehouse_empty()


def _build_purchase(doctype, supplier, company, rows, warehouse, values, currency=None):
	from ksa_retail.pos.fulfilment import purchase_tax_template, set_purchase_taxes

	doc = frappe.new_doc(doctype)
	doc.update({"supplier": supplier, "company": company, "set_warehouse": warehouse, **values})
	if doc.meta.has_field("posting_date"):
		doc.posting_date = nowdate()
	if currency:
		doc.currency = currency
	for row in rows:
		item = {"item_code": row["item_code"], "qty": flt(row["qty"])}
		for key in ("uom", "conversion_factor", "item_name", "description"):
			if row.get(key):
				item[key] = row[key]
		item.update(row.get("fields") or {})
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
			}
		)
		if row.get("warehouse") or warehouse or doctype != "Purchase Order":
			item.warehouse = row.get("warehouse") or warehouse  # an order keeps the item's default
		if item.meta.has_field("rejected_warehouse"):
			item.rejected_warehouse = None
		for fieldname, value in (row.get("dims") or {}).items():
			if value and item.meta.has_field(fieldname):
				item.set(fieldname, value)
	if warehouse:
		doc.set_warehouse = warehouse
	elif doctype != "Purchase Order":
		doc.flags.ksa_keep_warehouse_empty = True  # see keep_warehouse_empty()
	# the rates are the agreed ones (the supplier's document, or typed by the cashier): no
	# price list or pricing rule may re-price the lines later (e.g. when the draft is
	# opened and edited in Desk)
	doc.ignore_pricing_rule = 1
	if doc.meta.has_field("buying_price_list"):
		doc.buying_price_list = None
	if purchase_tax_template(company):
		set_purchase_taxes(doc)
	doc.calculate_taxes_and_totals()
	return doc


def keep_warehouse_empty(doc, method=None):
	"""Purchase Invoice validate hook: ERPNext refills empty item warehouses from item
	defaults while validating; a converted invoice keeps them empty until a person picks
	one. Lines billed against a Purchase Order keep the order's warehouse."""
	if doc.flags.ksa_keep_warehouse_empty and doc.docstatus == 0:
		for row in doc.items:
			if not row.get("po_detail"):
				row.warehouse = None
			row.rejected_warehouse = None
		doc.set_warehouse = common_warehouse(doc)


def common_warehouse(doc) -> str | None:
	"""The rows' warehouse when they all have the same one (the header shows it)."""
	warehouses = {row.warehouse for row in doc.items}
	return warehouses.pop() if len(warehouses) == 1 else None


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

	rows = _rows_from(source, supplier)
	rows, received = _bill_against_open_orders(
		supplier, company, rows, cstr(source.get("po_no")).strip() or None
	)
	invoice = _build_purchase(
		"Purchase Invoice",
		supplier,
		company,
		rows,
		None,
		{
			# lines received with a Purchase Receipt already brought the stock in
			"update_stock": 0 if received else 1,
			"bill_no": bill_no,
			"bill_date": getdate(source.get("posting_date")) if source.get("posting_date") else nowdate(),
		},
		source.get("currency"),
	)
	invoice.set_warehouse = common_warehouse(invoice)
	orders = {row.get("sales_order") for row in rows if row.get("sales_order")}
	if len(orders) == 1:
		invoice.ksa_sales_order = orders.pop()
	_copy_transaction_discount(source, invoice)
	invoice.calculate_taxes_and_totals()
	invoice.remarks = _("Created from Sales Invoice {0} of {1}").format(bill_no, source.get("company") or supplier)
	# the warehouse is chosen before submitting; on this site it is mandatory, so the
	# draft is saved without the mandatory check (every other validation still runs)
	invoice.flags.ignore_mandatory = True
	invoice.insert()
	return _result(invoice, source, created=True)


# --------------------------------------------------------------------------- Sales Order -> Purchase Order
@frappe.whitelist(methods=["POST"])
def make_purchase_order_from_sales_order(
	doc=None, sales_order=None, supplier: str | None = None, company: str | None = None, submit=0
) -> dict:
	"""Create our Purchase Order from a supplier's Sales Order document.

	`doc` (or `sales_order`): the Sales Order as JSON or a dict (e.g. the `data` of
	GET /api/resource/Sales Order/<name> on the supplier's site). `supplier` / `company`:
	as for make_purchase_invoice_from_sales_invoice. `submit`: 1 submits the order (only
	submitted orders are billed by the Sales Invoice API); default: a draft to review.

	Same items (through the Items' Supplier Part No), quantities, rates and UOMs; each row
	due on the Sales Order's delivery date. The supplier's Sales Order number is kept as the
	order's Order Confirmation No, so sending the same Sales Order again returns the
	Purchase Order already made from it. Store the returned name as the Sales Order's
	Customer's Purchase Order (po_no): ERPNext carries it to the supplier's Sales Invoice,
	and that invoice is then billed against this order.

	A supplier's Delivery Note sent to the same endpoint is received: see
	_receive_delivery_note (submitted Purchase Order, Purchase Receipt draft or submitted
	as `submit` says)."""
	source = _source_document(doc if doc is not None else sales_order, ("Sales Order", "Delivery Note"))
	if source.doctype == "Delivery Note":
		return _receive_delivery_note(source, supplier, company, cint(submit))
	frappe.has_permission("Purchase Order", "create", throw=True)
	if cint(submit):
		frappe.has_permission("Purchase Order", "submit", throw=True)

	company = company or _default_company()
	supplier = supplier or _supplier_for(source.get("company"))
	reference = cstr(source.get("name")).strip()
	if not reference:
		frappe.throw(_("The Sales Order has no name."))
	tracks_reference = frappe.get_meta("Purchase Order").has_field("order_confirmation_no")

	if tracks_reference:
		existing = frappe.db.get_value(
			"Purchase Order",
			{"supplier": supplier, "order_confirmation_no": reference, "docstatus": ["<", 2], "company": company},
			"name",
		)
		if existing:
			return _order_result(frappe.get_doc("Purchase Order", existing), source, created=False)

	today = getdate()
	rows = _rows_from(source, supplier)
	for row, line in zip(rows, sorted(source["items"], key=lambda r: cint(r.get("idx"))), strict=True):
		due = line.get("delivery_date") or source.get("delivery_date")
		due = max(getdate(due), today) if due else today
		row["fields"] = {"schedule_date": due}
		# dimension values stay: set on the order rows when the site gives Purchase Orders the field

	_require_dimension_values(rows, "Purchase Order Item")
	order = build_purchase_order(supplier, company, rows, currency=source.get("currency"))
	order.schedule_date = min(getdate(r["fields"]["schedule_date"]) for r in rows)
	if tracks_reference:
		order.order_confirmation_no = reference
		order.order_confirmation_date = getdate(source.get("transaction_date")) if source.get("transaction_date") else today
	_copy_transaction_discount(source, order)
	order.calculate_taxes_and_totals()
	if cint(submit):
		_submit(order)
	else:
		order.flags.ignore_mandatory = True  # a draft to review and complete
		order.insert()
	return _order_result(order, source, created=True)


def _receive_delivery_note(source, supplier: str | None, company: str | None, submit: int) -> dict:
	"""The supplier delivered: our Purchase Receipt for their Delivery Note, made from
	submitted Purchase Orders.

	Lines go first to the orders the delivery refers to (the customer's order number po_no,
	or the order made from the supplier's Sales Order it delivers, by Order Confirmation No);
	lines those orders do not cover get a new, submitted Purchase Order. The receipt carries
	the delivered quantities and inventory dimension values (e.g. Production Year), into each
	order row's warehouse. `submit`: 1 submits the receipt (stock comes in), else a draft.
	Sending the same Delivery Note again returns the receipt already made from it."""
	if source.get("is_return") and cint(source.get("is_return")):
		frappe.throw(_("Return Delivery Notes are not converted. Make a Purchase Return instead."))
	frappe.has_permission("Purchase Order", "submit", throw=True)
	frappe.has_permission("Purchase Receipt", "submit" if submit else "create", throw=True)
	company = company or _default_company()
	supplier = supplier or _supplier_for(source.get("company"))
	reference = cstr(source.get("name")).strip()
	if not reference:
		frappe.throw(_("The Delivery Note has no name."))

	existing = frappe.db.get_value(
		"Purchase Receipt",
		{"supplier": supplier, "supplier_delivery_note": reference, "docstatus": ["<", 2], "company": company},
		"name",
	)
	if existing:
		return _receipt_result(frappe.get_doc("Purchase Receipt", existing), source, created=False)

	rows = _rows_from(source, supplier)
	_require_dimension_values(rows, "Purchase Receipt Item")
	_require_dimension_values(rows, "Purchase Order Item")
	linked, leftover = _receive_against_orders(supplier, company, rows, _referenced_orders(source, supplier, company))
	if leftover:
		order = build_purchase_order(
			supplier,
			company,
			[dict(r) for r in leftover],
			currency=source.get("currency"),
		)
		if order.meta.has_field("order_confirmation_no"):
			sales_orders = sorted({cstr(i.get("against_sales_order")) for i in source["items"] if i.get("against_sales_order")})
			order.order_confirmation_no = ", ".join(sales_orders) or reference
			order.order_confirmation_date = getdate(source.get("posting_date")) if source.get("posting_date") else getdate()
		_submit(order)
		for row, order_row in zip(leftover, order.items, strict=True):
			linked.append(
				{
					**row,
					"fields": {"purchase_order": order.name, "purchase_order_item": order_row.name},
					"warehouse": order_row.warehouse,
				}
			)

	receipt = _build_purchase(
		"Purchase Receipt", supplier, company, linked, None, {"set_posting_time": 0}, source.get("currency")
	)
	receipt.set_warehouse = common_warehouse(receipt)
	if receipt.meta.has_field("supplier_delivery_note"):
		receipt.supplier_delivery_note = reference
	receipt.remarks = _("Received with Delivery Note {0} of {1}").format(reference, source.get("company") or supplier)
	if submit:
		_submit(receipt)
	else:
		receipt.flags.ignore_mandatory = True  # a draft to check before the stock comes in
		receipt.insert()
	return _receipt_result(receipt, source, created=True)


def _referenced_orders(source, supplier: str, company: str) -> list[str]:
	"""Our submitted Purchase Orders the supplier's delivery refers to."""
	names = set()
	if cstr(source.get("po_no")).strip():
		names |= {n.strip() for n in cstr(source["po_no"]).split(",") if n.strip()}
	confirmations = {cstr(i.get("against_sales_order")) for i in source["items"] if i.get("against_sales_order")}
	if confirmations and frappe.get_meta("Purchase Order").has_field("order_confirmation_no"):
		names |= set(
			frappe.get_all(
				"Purchase Order",
				filters={"order_confirmation_no": ["in", list(confirmations)], "supplier": supplier},
				pluck="name",
			)
		)
	if not names:
		return []
	return frappe.get_all(
		"Purchase Order",
		filters={
			"name": ["in", list(names)],
			"supplier": supplier,
			"company": company,
			"docstatus": 1,
			"status": ["not in", ["Closed", "On Hold", "Completed"]],
		},
		pluck="name",
		order_by="transaction_date asc, creation asc",
	)


def _receive_against_orders(supplier: str, company: str, rows: list[dict], orders: list[str]):
	"""Splits the delivered lines over the referenced orders' rows not yet received (drafts
	count, so a second draft never receives the same quantity). Returns (linked rows, the
	rest). With Buying Settings "Maintain Same Rate", only rows at the delivered rate."""
	if not orders:
		return [], rows
	order_rows = frappe.db.sql(
		"""select poi.name, poi.parent, poi.item_code, poi.stock_qty, poi.warehouse, poi.rate, poi.conversion_factor,
			(select ifnull(sum(pri.stock_qty), 0) from `tabPurchase Receipt Item` pri
				join `tabPurchase Receipt` pr on pr.name = pri.parent
				where pr.docstatus < 2 and pri.purchase_order_item = poi.name) as received
		from `tabPurchase Order Item` poi
		where poi.parent in %s order by field(poi.parent, {}), poi.idx""".format(", ".join(["%s"] * len(orders))),
		(tuple(orders), *orders),
		as_dict=True,
	)
	same_rate = cint(frappe.db.get_single_value("Buying Settings", "maintain_same_rate")) and (
		frappe.db.get_single_value("Buying Settings", "maintain_same_rate_action") or "Stop"
	) != "Warn"
	left = {r.name: flt(r.stock_qty) - flt(r.received) for r in order_rows}
	linked, rest = [], []
	for row in rows:
		factor = flt(row.get("conversion_factor")) or 1
		need = flt(row["qty"]) * factor
		stock_rate = flt(row["rate"]) / factor
		for order_row in order_rows:
			if order_row.item_code != row["item_code"] or left[order_row.name] <= 1e-9:
				continue
			if same_rate and abs(flt(order_row.rate) / (flt(order_row.conversion_factor) or 1) - stock_rate) > 0.005:
				continue
			take = min(need, left[order_row.name])
			left[order_row.name] -= take
			need -= take
			linked.append(
				{
					"item_code": row["item_code"],
					"qty": take,
					"rate": stock_rate,
					"dims": row.get("dims") or {},
					"fields": {"purchase_order": order_row.parent, "purchase_order_item": order_row.name},
					"warehouse": order_row.warehouse,
				}
			)
			if need <= 1e-9:
				break
		if need > 1e-9:
			remainder = dict(row)
			if factor != 1 and need < flt(row["qty"]) * factor - 1e-9:
				remainder.update({"qty": need, "rate": stock_rate, "uom": None, "conversion_factor": None})
			rest.append(remainder)
	return linked, rest


def _require_dimension_values(rows: list[dict], item_doctype: str) -> None:
	"""Every line must carry the inventory dimension values (e.g. Production Year) that are
	mandatory on `item_doctype` on this site; else name the lines, before anything is made."""
	meta = frappe.get_meta(item_doctype)
	required = [
		d for d in dimensions.get_dimensions() if (meta.get_field(d.source) and meta.get_field(d.source).reqd)
	]
	missing = [
		f"{index}: {row['item_code']} ({_(d.label)})"
		for index, row in enumerate(rows, 1)
		for d in required
		if not (row.get("dims") or {}).get(d.source)
	]
	if missing:
		frappe.throw(
			_("The supplier's document has lines without a required value: {0}").format("; ".join(missing)),
			title=_("Missing Value"),
		)


def _receipt_result(receipt, source, created: bool) -> dict:
	source_total = flt(source.get("rounded_total")) or flt(source.get("grand_total"))
	total = flt(receipt.get("rounded_total")) or flt(receipt.grand_total)
	orders = sorted({row.purchase_order for row in receipt.items if row.get("purchase_order")})
	return {
		"doctype": "Purchase Receipt",
		"name": receipt.name,
		"purchase_orders": orders,
		"purchase_order": orders[0] if len(orders) == 1 else None,
		"created": created,
		"docstatus": receipt.docstatus,
		"supplier": receipt.supplier,
		"supplier_delivery_note": receipt.get("supplier_delivery_note"),
		"grand_total": total,
		"source_grand_total": source_total,
		"difference": flt(total - source_total, 2) if source_total else None,
	}


def _order_result(order, source, created: bool) -> dict:
	source_total = flt(source.get("rounded_total")) or flt(source.get("grand_total"))
	total = flt(order.get("rounded_total")) or flt(order.grand_total)
	return {
		"doctype": "Purchase Order",
		"name": order.name,
		"created": created,
		"docstatus": order.docstatus,
		"supplier": order.supplier,
		"order_confirmation_no": order.get("order_confirmation_no"),
		"grand_total": total,
		"source_grand_total": source_total,
		"difference": flt(total - source_total, 2) if source_total else None,
	}


def _source_invoice(raw) -> frappe._dict:
	source = _source_document(raw, "Sales Invoice")
	if cint(source.get("is_return")):
		frappe.throw(_("Return (credit note) Sales Invoices are not converted. Make a Debit Note instead."))
	return source


def _source_document(raw, doctype: str | tuple) -> frappe._dict:
	"""The seller's document (JSON, a dict, or a whole /api/resource response) with items.
	`doctype`: the expected doctype, or several (a document without one is the first)."""
	doctypes = (doctype,) if isinstance(doctype, str) else tuple(doctype)
	doctype = doctypes[0]
	if isinstance(raw, str):
		try:
			raw = json.loads(raw)
		except ValueError:
			frappe.throw(_("The {0} must be a JSON document.").format(_(doctype)))
	if isinstance(raw, dict) and isinstance(raw.get("data"), dict) and not raw.get("items"):
		raw = raw["data"]  # the whole /api/resource response
	if not isinstance(raw, dict) or not isinstance(raw.get("items"), list) or not raw["items"]:
		frappe.throw(_("Send the {0} document with its items.").format(_(doctype)))
	if raw.get("doctype") not in (None, *doctypes):
		frappe.throw(
			_("Expected a {0}, got {1}.").format(" / ".join(_(d) for d in doctypes), raw.get("doctype"))
		)
	if cint(raw.get("docstatus")) == 2:
		frappe.throw(_("{0} {1} is cancelled.").format(_(raw.get("doctype") or doctype), raw.get("name")))
	return frappe._dict({"doctype": doctype, **raw})


def _bill_against_open_orders(
	supplier: str, company: str, rows: list[dict], po_no: str | None
) -> tuple[list[dict], bool]:
	"""Splits the incoming lines over this supplier's open Purchase Order rows (the order the
	seller recorded as the customer's order first, then the oldest; rows whose Sales Order
	line has the same dimension values first):

	With Buying Settings "Maintain Same Rate", only order rows at the incoming rate qualify.

	1. received, not yet billed (Purchase Receipt rows): billed against the receipt;
	2. ordered, not yet received or billed: billed against the order, into its warehouse;
	3. the rest: a line of its own, as without an order.

	Returns the rows and whether they are received ones. One invoice either brings the stock
	in or not, so received and not-received lines cannot be mixed."""
	codes = sorted({r["item_code"] for r in rows})
	order_rows = frappe.db.sql(
		"""select poi.name, poi.parent, poi.item_code, poi.stock_qty, poi.warehouse,
			poi.sales_order, poi.sales_order_item, poi.rate, poi.conversion_factor
		from `tabPurchase Order Item` poi join `tabPurchase Order` po on po.name = poi.parent
		where po.supplier = %(supplier)s and po.company = %(company)s and po.docstatus = 1
			and po.status not in ('Closed', 'On Hold', 'Completed', 'Delivered')
			and ifnull(poi.delivered_by_supplier, 0) = 0 and poi.item_code in %(codes)s
		order by (po.name = %(po_no)s) desc, po.transaction_date, po.creation, poi.idx""",
		{"supplier": supplier, "company": company, "codes": tuple(codes), "po_no": po_no or ""},
		as_dict=True,
	)
	if not order_rows:
		return rows, False
	names = tuple(r.name for r in order_rows)
	# billed so far (drafts included, so a second draft never bills the same quantity)
	billed_direct = dict(
		frappe.db.sql(
			"""select pii.po_detail, sum(pii.stock_qty) from `tabPurchase Invoice Item` pii
			join `tabPurchase Invoice` pi on pi.name = pii.parent
			where pi.docstatus < 2 and pii.po_detail in %s and ifnull(pii.pr_detail, '') = ''
			group by pii.po_detail""",
			(names,),
		)
	)
	receipts = frappe.db.sql(
		"""select pri.name, pri.parent, pri.purchase_order_item, pri.stock_qty, pri.warehouse,
			(select ifnull(sum(pii.stock_qty), 0) from `tabPurchase Invoice Item` pii
				join `tabPurchase Invoice` pi on pi.name = pii.parent
				where pi.docstatus < 2 and pii.pr_detail = pri.name) as billed
		from `tabPurchase Receipt Item` pri join `tabPurchase Receipt` pr on pr.name = pri.parent
		where pr.docstatus = 1 and pr.is_return = 0 and pri.purchase_order_item in %s
		order by pr.posting_date, pr.creation, pri.idx""",
		(names,),
		as_dict=True,
	)
	received_qty: dict[str, float] = {}
	for pr_row in receipts:
		received_qty[pr_row.purchase_order_item] = received_qty.get(pr_row.purchase_order_item, 0) + flt(
			pr_row.stock_qty
		)
	dims_of_line = _order_line_dims({r.sales_order_item for r in order_rows if r.sales_order_item})

	# Buying Settings "Maintain Same Rate" (Stop): an order row can only be billed at its rate
	same_rate = cint(frappe.db.get_single_value("Buying Settings", "maintain_same_rate")) and (
		frappe.db.get_single_value("Buying Settings", "maintain_same_rate_action") or "Stop"
	) != "Warn"
	received_left = {r.name: flt(r.stock_qty) - flt(r.billed) for r in receipts}
	ordered_left = {
		r.name: flt(r.stock_qty) - received_qty.get(r.name, 0) - flt(billed_direct.get(r.name)) for r in order_rows
	}
	result, kinds = [], set()
	for row in rows:
		factor = flt(row.get("conversion_factor")) or 1
		need = flt(row["qty"]) * factor  # in stock units
		stock_rate = flt(row["rate"]) / factor
		dims = row.get("dims") or {}
		wanted_dims = {k: v for k, v in dims.items() if v}
		candidates = sorted(
			(
				r
				for r in order_rows
				if r.item_code == row["item_code"]
				and not (same_rate and abs(flt(r.rate) / (flt(r.conversion_factor) or 1) - stock_rate) > 0.005)
			),
			# the order the seller named first, then rows of the same dimension values (stable: oldest first)
			key=lambda r: (r.parent != po_no, dims_of_line.get(r.sales_order_item) != wanted_dims),
		)
		for order_row in candidates:
			for pr_row in (p for p in receipts if p.purchase_order_item == order_row.name):
				take = min(need, received_left[pr_row.name])
				if take > 1e-9:
					received_left[pr_row.name] -= take
					need -= take
					kinds.add("received")
					result.append(_linked_row(row, take, stock_rate, order_row, pr_row))
			take = min(need, ordered_left[order_row.name])
			if take > 1e-9:
				ordered_left[order_row.name] -= take
				need -= take
				kinds.add("ordered")
				result.append(_linked_row(row, take, stock_rate, order_row, None))
		if need > 1e-9:
			kinds.add("unlinked")
			unlinked = dict(row)
			if factor != 1 and need < flt(row["qty"]) * factor - 1e-9:  # part of the line: stock units
				unlinked.update({"qty": need, "rate": stock_rate, "uom": None, "conversion_factor": None})
			result.append(unlinked)
	if "received" in kinds and kinds != {"received"}:
		frappe.throw(
			_(
				"Part of this invoice was already received with a Purchase Receipt and part was not. "
				"Make the Purchase Invoice for the received goods from the Purchase Receipt in ERPNext."
			),
			title=_("Mixed Receipt"),
		)
	return result, kinds == {"received"}


def _linked_row(row: dict, qty: float, stock_rate: float, order_row, receipt_row) -> dict:
	fields = {"purchase_order": order_row.parent, "po_detail": order_row.name}
	if receipt_row:
		fields.update({"purchase_receipt": receipt_row.parent, "pr_detail": receipt_row.name})
	return {
		"item_code": row["item_code"],
		"qty": qty,
		"rate": stock_rate,
		"dims": row.get("dims") or {},
		"fields": fields,
		"warehouse": receipt_row.warehouse if receipt_row else order_row.warehouse,
		"sales_order": order_row.sales_order,
	}


def _order_line_dims(line_names: set) -> dict[str, dict]:
	"""{Sales Order Item: {dimension: value}} for preferring order rows of the same year."""
	dims = [d.source for d in dimensions.order_line_dimensions()]
	if not line_names or not dims:
		return {}
	rows = frappe.get_all(
		"Sales Order Item", filters={"name": ["in", list(line_names)]}, fields=["name", *dims]
	)
	return {r.name: {d: r.get(d) for d in dims if r.get(d)} for r in rows}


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
	orders = sorted(
		set(
			frappe.get_all(
				"Purchase Invoice Item",
				filters={"parent": invoice.name, "purchase_order": ["is", "set"]},
				pluck="purchase_order",
			)
		)
	)
	return {
		"name": invoice.name,
		"purchase_orders": orders,
		"update_stock": cint(invoice.update_stock),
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
	"""Buys the order's "from supplier" lines into the order's warehouse, per supplier: a
	Purchase Order linked to those Sales Order lines, submitted, then

	* default: a Purchase Invoice made from it, Update Stock on;
	* `supplier_delivers`: a Purchase Receipt made from it (stock comes in with it) and a
	  Purchase Invoice made from that receipt, Update Stock off.

	The Purchase Invoice is made only when the supplier's invoice number is known (or not
	required); otherwise the order waits for the supplier's Sales Invoice (API) or a
	Purchase Invoice made in ERPNext. Without a receipt, the lines can be delivered only
	once a stock-updating Purchase Invoice for them is submitted."""
	from erpnext.buying.doctype.purchase_order.purchase_order import (
		make_purchase_invoice,
		make_purchase_receipt,
	)

	from ksa_retail.pos.fulfilment import bill_no_required

	by_supplier: dict[str, list] = {}
	for row in order.items:
		if row.get("ksa_supplier"):
			by_supplier.setdefault(row.ksa_supplier, []).append(row)
	if not by_supplier:
		return []
	frappe.has_permission("Purchase Order", "submit", throw=True)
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
					"fields": {"sales_order": order.name, "sales_order_item": line.name},
				}
			)
		warehouse = lines[0].warehouse or order.set_warehouse
		purchase_order = build_purchase_order(supplier, order.company, rows, warehouse)
		_submit(purchase_order)
		created.append(("Purchase Order", purchase_order.name))
		dims_by_row = {o.name: r["dims"] for o, r in zip(purchase_order.items, rows, strict=True)}

		if supplier_delivers:
			receipt = make_purchase_receipt(purchase_order.name)
			_set_rows_from_order(receipt, dims_by_row, warehouse)
			receipt.ksa_sales_order = order.name
			receipt.posting_date = nowdate()
			receipt.set_posting_time = 0
			if bill_no and receipt.meta.has_field("supplier_delivery_note"):
				receipt.supplier_delivery_note = bill_no
			_submit(receipt)
			created.append(("Purchase Receipt", receipt.name))
			invoice = _invoice_from_receipt(receipt.name, bill_no) if submit else None
		elif not submit:
			invoice = None
		else:
			invoice = make_purchase_invoice(purchase_order.name)
			invoice.update_stock = 1
			invoice.set_posting_time = 0
			invoice.posting_date = nowdate()
			invoice.bill_no = bill_no
			invoice.bill_date = nowdate() if bill_no else None
			_set_rows_from_order(invoice, dims_by_row, warehouse)
		if invoice is None:  # the supplier's invoice comes later (API or ERPNext)
			continue
		invoice.ksa_sales_order = order.name
		_submit(invoice)
		created.append(("Purchase Invoice", invoice.name))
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
