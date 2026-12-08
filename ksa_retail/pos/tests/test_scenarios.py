"""Business scenarios end to end, through the whitelisted endpoints.

Run with `ksa_retail.pos.tests.runner.run` (everything is rolled back). The scenarios
share one customer and build on each other, so the test methods are ordered.
"""

import json
import typing
import unittest
import uuid

import frappe
from frappe.utils import flt, nowdate

from ksa_retail.pos import context, dimensions, fulfilment, idempotency, inputs, margins, payments, pricing, stock
from ksa_retail.pos.api import catalog, customers, orders, session
from ksa_retail.pos import customers as pos_customers
from ksa_retail.pos.api import sales as sales_api

PREFIX = "KSA-POS-TEST"


class _Request:
	"""Call endpoints like separate web requests: the transaction "commits" after each call.
	Under the test runner a commit only fires the after-commit callbacks (no real commit),
	which is what releases duplicate-protection locks and stores replayable results."""

	def __init__(self, module):
		self._module = module

	def __getattr__(self, name):
		endpoint = getattr(self._module, name)

		def call(*args, **kwargs):
			result = endpoint(*args, **kwargs)
			frappe.db.commit()
			return result

		return call


sales = _Request(sales_api)


def ref() -> str:
	return uuid.uuid4().hex


def doctypes(result) -> list[str]:
	return [d["doctype"] for d in result["documents"]]


def first(result, doctype) -> str:
	return next(d["name"] for d in result["documents"] if d["doctype"] == doctype)


def line_of(order, item_code, year=None):
	return next(
		line
		for line in order["lines"]
		if line["item_code"] == item_code and (year is None or line["dims"].get("production_year") == year)
	)


class TestPosScenarios(unittest.TestCase):
	company = None
	customer = None
	supplier = None
	state: typing.ClassVar[dict] = {}

	# ------------------------------------------------------------------ fixtures
	@classmethod
	def setUpClass(cls):
		if not frappe.flags.ksa_pos_rollback_run:
			raise unittest.SkipTest("Run through ksa_retail.pos.tests.runner.run (it rolls everything back).")
		frappe.set_user("Administrator")
		cls.company = context.get_context().company
		cls.warehouse = context.get_context().warehouse
		company = cls.company
		for year in ("2024", "2025"):
			if not frappe.db.exists("Production Year", year):
				frappe.get_doc({"doctype": "Production Year", "production_year": year}).insert()
		if not frappe.db.get_value("Sales Taxes and Charges Template", {"company": company, "is_default": 1}):
			frappe.get_doc(
				{
					"doctype": "Sales Taxes and Charges Template",
					"title": f"{PREFIX} VAT",
					"company": company,
					"is_default": 1,
					"taxes": [
						{
							"charge_type": "On Net Total",
							"account_head": frappe.db.get_value(
								"Account", {"company": company, "account_type": "Tax", "is_group": 0}
							),
							"rate": 15,
							"description": "VAT 15%",
						}
					],
				}
			).insert()
		bank = frappe.db.get_value(
			"Account", {"company": company, "account_type": "Bank", "is_group": 0}
		) or (
			frappe.get_doc(
				{
					"doctype": "Account",
					"account_name": f"{PREFIX} Bank",
					"company": company,
					"account_type": "Bank",
					"parent_account": frappe.db.get_value(
						"Account", {"company": company, "account_name": "Bank Accounts"}
					),
				}
			)
			.insert()
			.name
		)
		wire = frappe.get_doc("Mode of Payment", "Wire Transfer")
		if not any(a.company == company for a in wire.accounts):
			wire.append("accounts", {"company": company, "default_account": bank})
			wire.save()
		if not frappe.db.exists("Brand", "Michelin"):
			frappe.get_doc({"doctype": "Brand", "brand": "Michelin", "custom_abbreviation": "MIC"}).insert()
		if frappe.get_meta("Brand").has_field("custom_origin"):  # Item's Country of Origin comes from it
			frappe.db.set_value("Brand", "Michelin", "custom_origin", "Saudi Arabia")
		# the test items are referred to by code (the site may name Items by naming series)
		frappe.db.set_single_value("Stock Settings", "item_naming_by", "Item Code")
		frappe.db.set_default("item_naming_by", "Item Code")
		item_meta = frappe.get_meta("Item")
		size = (
			frappe.db.exists("Tire Size", "205/55 R16")
			or frappe.get_doc({"doctype": "Tire Size", "tire_size": "205/55 R16"}).insert().name
		)
		for code, name, rate, is_stock in (
			("T-MIC", "Michelin Primacy 4 205/55 R16", 400, 1),
			("T-VAL", "Valve TR414", 10, 1),
			("T-DROP", "Pirelli Scorpion 265/65 R17", 600, 0),
		):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": code,
					"item_name": name,
					"item_group": "Products"
					if frappe.db.exists("Item Group", "Products")
					else "All Item Groups",
					"stock_uom": "Nos",
					"is_stock_item": is_stock,
					"brand": "Michelin",
					"country_of_origin": "Saudi Arabia",
					**{f: size for f in ("tire_size", "custom_tire_size") if item_meta.has_field(f)},
					"ply_rating": "P04",
					"tire_pattern": "Primacy",
					"has_batch_no": 1 if code == "T-MIC" else 0,
					"create_new_batch": 1,
					"batch_number_series": f"{code}-.####",
				}
			).insert()
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"item_code": code,
					"price_list": context.get_context().price_list,
					"price_list_rate": rate,
				}
			).insert()
		receipt = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt",
				"company": company,
				"items": [
					{
						"item_code": "T-MIC",
						"qty": 10,
						"t_warehouse": cls.warehouse,
						"basic_rate": 250,
						"to_production_year": "2024",
					},
					{
						"item_code": "T-MIC",
						"qty": 20,
						"t_warehouse": cls.warehouse,
						"basic_rate": 260,
						"to_production_year": "2025",
					},
					{
						"item_code": "T-VAL",
						"qty": 100,
						"t_warehouse": cls.warehouse,
						"basic_rate": 3,
						"to_production_year": "2025",
					},
				],
			}
		)
		receipt.insert()
		receipt.submit()
		terms = cls.terms_template("Net 30", 30)
		cls.cash_terms = cls.terms_template("Cash", 0)
		cls.supplier = (
			frappe.get_doc(
				{
					"doctype": "Supplier",
					"supplier_name": f"{PREFIX} Supplier",
					"supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}),
				}
			)
			.insert()
			.name
		)
		context.clear_cache()
		dimensions.clear_cache()
		created = customers.register_customer(
			{
				"customer_name": f"{PREFIX} Buyer",
				"customer_type": "Individual",
				"customer_group": "Individual",
				"territory": "Saudi Arabia",
				"payment_terms": terms,
				"mobile_no": "0551112222",
				"custom_street": "King Fahd Rd",
				"custom_building_number": "1234",
				"custom_area": "Al Olaya",
				"city": "Riyadh",
				"pincode": "12211",
				"country": "Saudi Arabia",
			}
		)
		cls.customer = created["name"]
		cls.state["registered"] = created

	@staticmethod
	def terms_template(name, credit_days):
		return (
			frappe.db.exists("Payment Terms Template", f"{PREFIX} {name}")
			or frappe.get_doc(
				{
					"doctype": "Payment Terms Template",
					"template_name": f"{PREFIX} {name}",
					"terms": [
						{
							"invoice_portion": 100,
							"credit_days": credit_days,
							"due_date_based_on": "Day(s) after invoice date",
						}
					],
				}
			)
			.insert()
			.name
		)

	def setUp(self):
		frappe.set_user("Administrator")

	def assertFails(self, operation, contains=""):
		frappe.db.savepoint("ksa_pos_test")
		with self.assertRaises(Exception) as caught:
			operation()
		frappe.db.rollback(save_point="ksa_pos_test")
		frappe.clear_messages()
		self.assertIn(contains.lower(), str(caught.exception).lower())

	def sale(self, lines, **kwargs):
		return sales.create_sale(
			client_ref=kwargs.pop("client_ref", ref()), customer=self.customer, lines=lines, **kwargs
		)

	def bucket_key(self, year):
		return tuple(year if d.source == "production_year" else "" for d in dimensions.get_dimensions())

	# ------------------------------------------------------------------ setup / search
	def test_00_registration_and_boot(self):
		self.assertTrue(self.state["registered"]["has_address"])
		from ksa_retail.pos.boot import get_boot

		boot = get_boot()
		self.assertEqual(boot["dimensions"][0]["fieldname"], "production_year")
		wire = next(m for m in boot["settings"]["payment_modes"] if m["name"] == "Wire Transfer")
		self.assertTrue(wire["requires_reference"])
		self.assertTrue(context.get_context().tax_template)

	def test_01_search(self):
		mic = next(i for i in catalog.search_items("Michelin")["items"] if i.item_code == "T-MIC")
		self.assertEqual(
			{s["dims"]["production_year"]: s["available"] for s in mic.stock}, {"2024": 10, "2025": 20}
		)
		self.assertTrue(
			any(i.item_code == "T-MIC" for i in catalog.search_items("", brand="Michelin")["items"])
		)
		self.assertTrue(any(c.name == self.customer for c in customers.search_customers("055 111")))
		self.assertTrue(any(c.name == self.customer for c in customers.search_customers(f"{PREFIX} Buy")))
		self.assertTrue(
			any(c.name == self.customer for c in customers.search_customers("Saudi Arabia", limit=50))
		)

	# ------------------------------------------------------------------ 1. normal sale
	def test_10_normal_sale(self):
		lines = [
			{"item_code": "T-MIC", "qty": 4, "dims": {"production_year": "2024"}},
			{"item_code": "T-VAL", "qty": 4, "dims": {"production_year": "2025"}},
		]
		quote = catalog.quote_sale(self.customer, lines, {"type": "pct", "value": 10})
		self.assertAlmostEqual(quote["grand_total"], 1640 * 0.9 * 1.15, delta=0.02)

		client_ref = ref()
		result = self.sale(
			lines,
			client_ref=client_ref,
			discount={"type": "pct", "value": 10},
			payments=[
				{"mode_of_payment": "Cash", "amount": 1000},
				{
					"mode_of_payment": "Wire Transfer",
					"amount": round(quote["rounded_total"] - 1000, 2),
					"reference_no": "TRX-1",
				},
			],
		)
		order = result["order"]
		self.assertEqual(doctypes(result), ["Sales Order", "Payment Entry", "Payment Entry"])
		self.assertAlmostEqual(order["total"], quote["rounded_total"], delta=0.01)
		self.assertEqual(
			(order["status"]["payment"], order["status"]["invoice"], order["status"]["delivery"]),
			("done", "pending", "pending"),
		)
		references = frappe.get_all(
			"Payment Entry Reference",
			filters={"parent": ["in", [d["name"] for d in result["documents"][1:]]]},
			pluck="reference_name",
		)
		self.assertEqual(set(references), {order["name"]})
		self.assertEqual(
			frappe.db.get_value(
				"Sales Order Item", {"parent": order["name"], "item_code": "T-MIC"}, "production_year"
			),
			"2024",
		)

		replay = self.sale(lines, client_ref=client_ref)
		self.assertEqual(replay["order"]["name"], order["name"])
		self.assertEqual(frappe.db.count("Sales Order", {"customer": self.customer}), 1)

		delivered = sales.deliver_order(client_ref=ref(), sales_order=order["name"])
		delivery = delivered["documents"][0]["name"]
		self.assertEqual(
			frappe.db.get_value(
				"Delivery Note Item", {"parent": delivery, "item_code": "T-MIC"}, "production_year"
			),
			"2024",
		)
		for row in frappe.get_all(
			"Delivery Note Item", filters={"parent": delivery, "item_code": "T-MIC"}, fields=["batch_no"]
		):
			received_year = frappe.db.sql(
				"""select sle.production_year from `tabStock Ledger Entry` sle
				join `tabSerial and Batch Entry` e on e.parent = sle.serial_and_batch_bundle
				where e.batch_no = %s and sle.voucher_type = 'Stock Entry' limit 1""",
				row.batch_no,
			)[0][0]
			self.assertEqual(received_year, "2024", "batch must come from the ordered production year")
		ledger = frappe.db.get_value(
			"Stock Ledger Entry",
			{"voucher_no": delivery, "item_code": "T-MIC"},
			["actual_qty", "production_year"],
		)
		self.assertEqual(tuple(ledger), (-4, "2024"))

		invoiced = sales.invoice_order(client_ref=ref(), sales_order=order["name"])
		invoice = frappe.get_doc("Sales Invoice", invoiced["documents"][0]["name"])
		self.assertTrue(
			all(i.delivery_note == delivery and i.sales_order == order["name"] for i in invoice.items)
		)
		self.assertEqual(flt(invoice.outstanding_amount), 0)
		final = invoiced["order"]
		self.assertTrue(all(final["status"][k] == "done" for k in ("payment", "invoice", "delivery")))
		self.assertAlmostEqual(final["paid"], final["total"], delta=0.01)
		self.assertEqual(frappe.db.get_value("Delivery Note", delivery, "per_billed"), 100)
		self.assertTrue(final["edit_block"])
		self.assertFails(
			lambda: sales.update_order(
				client_ref=ref(), sales_order=order["name"], lines=[{"item_code": "T-MIC", "qty": 1}]
			),
			"invoice",
		)
		self.state.update(order1=order["name"], delivery1=delivery, invoice1=invoice.name, quote1=quote)

	# ------------------------------------------------------------------ 2. invoice delivered qty only
	def test_20_invoice_delivered_quantity_only(self):
		lines = [{"item_code": "T-MIC", "qty": 3, "dims": {"production_year": "2025"}}]
		result = self.sale(lines)
		order = result["order"]
		line = order["lines"][0]
		self.assertFalse(order["can_invoice"])
		self.assertEqual(line["pending_billing"], 0)
		self.assertFails(
			lambda: sales.invoice_order(client_ref=ref(), sales_order=order["name"]), "nothing delivered"
		)

		result = sales.deliver_order(
			client_ref=ref(), sales_order=order["name"], quantities={line["so_detail"]: 2}
		)
		delivery = result["documents"][0]["name"]
		self.assertEqual(result["order"]["lines"][0]["pending_billing"], 2)
		self.assertTrue(result["order"]["can_invoice"])
		result = sales.invoice_order(client_ref=ref(), sales_order=order["name"])
		invoice = first(result, "Sales Invoice")
		rows = frappe.get_all(
			"Sales Invoice Item", filters={"parent": invoice}, fields=["qty", "delivery_note"]
		)
		self.assertEqual([(r.qty, r.delivery_note) for r in rows], [(2.0, delivery)])
		self.assertEqual(
			(result["order"]["status"]["invoice"], result["order"]["status"]["delivery"]), ("part", "part")
		)
		self.assertFails(
			lambda: sales.invoice_order(client_ref=ref(), sales_order=order["name"]), "nothing delivered"
		)

		result = sales.register_payment(
			client_ref=ref(),
			customer=self.customer,
			sales_order=order["name"],
			payments=[{"mode_of_payment": "Cash", "amount": 500}],
		)
		self.assertEqual(
			frappe.get_all(
				"Payment Entry Reference",
				filters={"parent": result["documents"][0]["name"]},
				pluck="reference_name",
			),
			[invoice],
		)
		self.assertEqual(result["order"]["status"]["payment"], "part")
		self.assertAlmostEqual(result["order"]["paid"], 500, delta=0.01)
		self.assertEqual(
			sales.deliver_order(client_ref=ref(), sales_order=order["name"])["order"]["status"]["delivery"],
			"done",
		)
		self.assertEqual(
			sales.invoice_order(client_ref=ref(), sales_order=order["name"])["order"]["status"]["invoice"],
			"done",
		)
		self.state.update(order2=order["name"], invoice2=invoice)

	# ------------------------------------------------------------------ 3. payments
	def test_30_payment_without_order(self):
		result = sales.register_payment(
			client_ref=ref(), customer=self.customer, payments=[{"mode_of_payment": "Cash", "amount": 300}]
		)
		entry = frappe.get_doc("Payment Entry", result["documents"][0]["name"])
		self.assertEqual(entry.references[0].reference_name, self.state["invoice2"])
		self.assertAlmostEqual(
			entry.unallocated_amount, max(0, 300 - entry.references[0].allocated_amount), delta=0.01
		)
		self.assertFails(
			lambda: sales.register_payment(
				client_ref=ref(),
				customer=self.customer,
				payments=[{"mode_of_payment": "Wire Transfer", "amount": 50}],
			),
			"reference",
		)
		self.assertFails(
			lambda: sales.register_payment(client_ref=ref(), customer=self.customer, payments=[]),
			"payment amount",
		)

	# ------------------------------------------------------------------ 4. partial delivery + editing
	def test_40_partial_delivery_and_editing(self):
		result = self.sale(
			[
				{"item_code": "T-MIC", "qty": 5, "dims": {"production_year": "2025"}},
				{"item_code": "T-VAL", "qty": 2, "dims": {"production_year": "2025"}},
			],
			payments=[{"mode_of_payment": "Cash", "amount": 200}],
		)
		order_name = result["order"]["name"]
		mic = line_of(result["order"], "T-MIC")
		result = sales.deliver_order(
			client_ref=ref(), sales_order=order_name, quantities={mic["so_detail"]: 2}
		)
		self.assertEqual(result["order"]["status"]["delivery"], "part")
		self.assertEqual(line_of(result["order"], "T-MIC")["delivered_qty"], 2)
		delivery = result["documents"][0]["name"]
		self.assertIsNone(result["order"]["edit_block"])

		result = sales.update_order(
			client_ref=ref(),
			sales_order=order_name,
			lines=[
				{
					"so_detail": mic["so_detail"],
					"item_code": "T-MIC",
					"qty": 1,
					"dims": {"production_year": "2025"},
				},
				{"item_code": "T-MIC", "qty": 2, "dims": {"production_year": "2024"}},
			],
		)
		actions = [(d["doctype"], d["action"]) for d in result["documents"]]
		self.assertIn(("Delivery Note", "cancelled"), actions)
		self.assertIn(("Delivery Note", "created"), actions)
		self.assertEqual(frappe.db.get_value("Delivery Note", delivery, "docstatus"), 2)
		by_key = {(l["item_code"], l["dims"].get("production_year")): l for l in result["order"]["lines"]}
		self.assertEqual(set(by_key), {("T-MIC", "2025"), ("T-MIC", "2024")})
		self.assertEqual(
			(by_key[("T-MIC", "2025")]["qty"], by_key[("T-MIC", "2025")]["delivered_qty"]), (1, 1)
		)
		self.assertAlmostEqual(result["order"]["paid"], 200, delta=0.01)

		result = sales.update_order(
			client_ref=ref(),
			sales_order=order_name,
			lines=[
				{
					"so_detail": by_key[("T-MIC", "2025")]["so_detail"],
					"item_code": "T-MIC",
					"qty": 1,
					"dims": {"production_year": "2025"},
				},
				{
					"so_detail": by_key[("T-MIC", "2024")]["so_detail"],
					"item_code": "T-MIC",
					"qty": 3,
					"rate": 380,
					"dims": {"production_year": "2024"},
				},
			],
		)
		self.assertEqual(result["documents"], [])
		self.assertTrue(any(l["qty"] == 3 and l["rate"] == 380 for l in result["order"]["lines"]))
		self.assertIsNone(orders.get_order(order_name)["edit_block"])
		self.state["order4"] = order_name

	# ------------------------------------------------------------------ 5. stock
	def test_50_insufficient_stock(self):
		self.assertFails(
			lambda: self.sale([{"item_code": "T-MIC", "qty": 9, "dims": {"production_year": "2024"}}]),
			"available",
		)
		self.assertFails(
			lambda: sales.update_order(
				client_ref=ref(),
				sales_order=self.state["order4"],
				lines=[{"item_code": "T-MIC", "qty": 50, "dims": {"production_year": "2025"}}],
			),
			"available",
		)
		self.assertFails(lambda: self.sale([{"item_code": "T-MIC", "qty": 1}]), "production year")

	# ------------------------------------------------------------------ 6. order from supplier
	def test_60_buy_from_supplier(self):
		"""Supplier lines are bought with a Purchase Invoice (Update Stock) into our warehouse
		and delivered from stock with the rest of the order."""
		line = {"item_code": "T-MIC", "qty": 40, "dims": {"production_year": "2025"}, "drop_ship": 1}
		self.assertFails(lambda: self.sale([line]), "supplier")
		self.assertFails(
			lambda: self.sale([line], drop_ship={"supplier": self.supplier, "bill_no": "SUP-1", "rates": {}}),
			"purchase rate",
		)
		self.assertFails(
			lambda: self.sale([line], deliver=1, drop_ship={"supplier": self.supplier, "rates": {"T-MIC": 270}}),
			"invoice number",
		)

		result = self.sale(
			[line, {"item_code": "T-VAL", "qty": 1, "dims": {"production_year": "2025"}}],
			deliver=1,
			drop_ship={"supplier": self.supplier, "bill_no": "SUP-100", "rates": {"T-MIC": 270}},
		)
		self.assertEqual(doctypes(result), ["Sales Order", "Purchase Order", "Purchase Invoice", "Delivery Note"])
		purchase_order = frappe.get_doc("Purchase Order", first(result, "Purchase Order"))
		mic_line = line_of(result["order"], "T-MIC")
		self.assertEqual(
			(purchase_order.docstatus, purchase_order.items[0].sales_order, purchase_order.items[0].sales_order_item),
			(1, result["order"]["name"], mic_line["so_detail"]),
		)
		self.assertEqual(result["order"]["status"]["delivery"], "done")
		purchase = frappe.get_doc("Purchase Invoice", first(result, "Purchase Invoice"))
		self.assertEqual(
			(purchase.docstatus, purchase.update_stock, purchase.bill_no, purchase.ksa_sales_order),
			(1, 1, "SUP-100", result["order"]["name"]),
		)
		self.assertEqual(len(purchase.items), 1)
		row = purchase.items[0]
		self.assertEqual((row.item_code, row.qty, row.rate), ("T-MIC", 40, 270))
		self.assertEqual(row.purchase_order, purchase_order.name, "invoice made from the order")
		self.assertEqual((row.warehouse, row.production_year), (self.warehouse, "2025"))
		self.assertTrue(frappe.db.exists("Stock Ledger Entry", {"voucher_no": purchase.name, "is_cancelled": 0}))
		mic = line_of(result["order"], "T-MIC")
		self.assertEqual((mic["from_supplier"], mic["drop_ship"], mic["supplier"]), (1, 0, self.supplier))
		self.assertEqual(result["order"]["documents"]["Purchase Invoice"][0]["name"], purchase.name)

		# no supplier invoice number yet: only the Purchase Order; it holds no stock on hand
		before = stock.get_stock(["T-MIC"], self.warehouse)["T-MIC"][self.bucket_key("2024")]["available"]
		later = self.sale(
			[{"item_code": "T-MIC", "qty": 50, "dims": {"production_year": "2024"}, "drop_ship": 1}],
			drop_ship={"supplier": self.supplier, "rates": {"T-MIC": 255}},
		)
		self.assertEqual(doctypes(later), ["Sales Order", "Purchase Order"])
		waiting_order = first(later, "Purchase Order")
		after = stock.get_stock(["T-MIC"], self.warehouse)["T-MIC"][self.bucket_key("2024")]["available"]
		self.assertAlmostEqual(before, after, msg="an order not yet received does not hold back stock on hand")
		self.assertFails(
			lambda: sales.deliver_order(client_ref=ref(), sales_order=later["order"]["name"]), waiting_order
		)

		# the supplier's Sales Invoice arrives through the API: billed against that order
		from ksa_retail.purchasing import make_purchase_invoice_from_sales_invoice as convert

		made = convert(
			doc={
				"name": "SUP-SI-101",
				"company": "Supplier Co",
				"posting_date": nowdate(),
				"po_no": waiting_order,
				"items": [{"idx": 1, "item_code": "T-MIC", "qty": 50, "rate": 255, "production_year": "2024"}],
			},
			supplier=self.supplier,
		)
		self.assertEqual((made["purchase_orders"], made["update_stock"]), ([waiting_order], 1))
		invoice = frappe.get_doc("Purchase Invoice", made["name"])
		row = invoice.items[0]
		self.assertEqual((row.purchase_order, row.qty, row.production_year), (waiting_order, 50, "2024"))
		self.assertEqual(row.warehouse, self.warehouse, "the order's warehouse")
		self.assertEqual(invoice.ksa_sales_order, later["order"]["name"])
		self.assertEqual(invoice.set_warehouse, self.warehouse)
		invoice.submit()
		self.assertEqual(frappe.db.get_value("Purchase Order", waiting_order, "per_billed"), 100)
		delivered = sales.deliver_order(client_ref=ref(), sales_order=later["order"]["name"])
		self.assertEqual(delivered["order"]["status"]["delivery"], "done")

	def legacy_drop_ship_order(self, qty) -> str:
		"""Orders made before purchasing replaced drop-shipping still have drop-ship lines."""
		order = pricing.build_sales_order(
			self.customer, [inputs.SaleLine(item_code="T-DROP", qty=qty, dims={"production_year": "2025"})]
		)
		order.items[0].delivered_by_supplier = 1
		order.items[0].supplier = self.supplier
		order.insert()
		order.submit()
		frappe.db.commit()
		return order.name

	def test_61_legacy_drop_ship_orders(self):
		result = sales.deliver_order(
			client_ref=ref(), sales_order=self.legacy_drop_ship_order(4), bill_no="SUP-100"
		)
		result["documents"].insert(0, {"doctype": "Sales Order", "name": result["order"]["name"]})
		self.assertEqual(doctypes(result), ["Sales Order", "Purchase Order", "Purchase Invoice"])
		self.assertEqual(result["order"]["status"]["delivery"], "done")
		purchase_order = first(result, "Purchase Order")
		purchase_invoice = frappe.get_doc("Purchase Invoice", first(result, "Purchase Invoice"))
		self.assertEqual(purchase_invoice.update_stock, 0)
		self.assertFalse(frappe.db.exists("Stock Ledger Entry", {"voucher_no": purchase_invoice.name}))
		self.assertEqual(purchase_invoice.items[0].production_year, "2025")
		self.assertEqual(frappe.db.get_value("Purchase Order", purchase_order, "per_billed"), 100)
		self.assertFalse(result["order"]["supplier_unbilled"])
		self.assertEqual(frappe.db.get_value("Purchase Order", purchase_order, "status"), "Delivered")
		self.assertEqual(result["order"]["documents"]["Purchase Order"][0]["name"], purchase_order)

		purchase_invoice.cancel()
		order_name = result["order"]["name"]
		self.assertTrue(orders.get_order(order_name)["supplier_unbilled"])
		self.assertFails(
			lambda: sales.bill_supplier(client_ref=ref(), sales_order=order_name), "invoice number"
		)
		billed = sales.bill_supplier(client_ref=ref(), sales_order=order_name, bill_no="SUP-778")
		rebilled = frappe.get_doc("Purchase Invoice", billed["documents"][0]["name"])
		self.assertEqual((rebilled.bill_no, rebilled.update_stock), ("SUP-778", 0))
		self.assertFalse(billed["order"]["supplier_unbilled"])

		rebilled.cancel()  # Desk guard: Update Stock forced off on a drop-ship supplier invoice
		from erpnext.buying.doctype.purchase_order.purchase_order import make_purchase_invoice

		desk_invoice = make_purchase_invoice(purchase_order)
		desk_invoice.update_stock = 1
		desk_invoice.bill_no = "SUP-DESK"
		for row in desk_invoice.items:
			row.production_year = "2025"
		fulfilment.set_purchase_taxes(desk_invoice)
		desk_invoice.insert()
		self.assertEqual(desk_invoice.update_stock, 0)

		self.assertEqual(
			sales.invoice_order(client_ref=ref(), sales_order=order_name)["order"]["status"]["invoice"],
			"done",
		)

		later = sales.deliver_order(client_ref=ref(), sales_order=self.legacy_drop_ship_order(1))
		self.assertEqual(doctypes(later), ["Purchase Order"])
		self.assertTrue(later["order"]["supplier_unbilled"])

	def test_62_supplier_delivers_with_purchase_receipt(self):
		"""Supplier delivery: Purchase Order, then a Purchase Receipt made from it brings the
		stock in; delivery does not wait for the supplier's invoice, which is billed against
		the receipt (Update Stock off) when it arrives."""
		line = {"item_code": "T-MIC", "qty": 12, "dims": {"production_year": "2025"}, "drop_ship": 1}
		result = self.sale(
			[line],
			deliver=1,
			drop_ship={"supplier": self.supplier, "rates": {"T-MIC": 262}, "supplier_delivers": 1},
		)
		self.assertEqual(doctypes(result), ["Sales Order", "Purchase Order", "Purchase Receipt", "Delivery Note"])
		purchase_order = first(result, "Purchase Order")
		self.assertEqual(result["order"]["status"]["delivery"], "done")
		receipt = frappe.get_doc("Purchase Receipt", first(result, "Purchase Receipt"))
		self.assertEqual((receipt.docstatus, receipt.ksa_sales_order), (1, result["order"]["name"]))
		self.assertEqual(
			(receipt.items[0].qty, receipt.items[0].rate, receipt.items[0].production_year, receipt.items[0].warehouse),
			(12, 262, "2025", self.warehouse),
		)
		self.assertEqual(receipt.items[0].purchase_order, purchase_order, "receipt made from the order")
		self.assertFalse(
			[d for d in result["documents"] if d["doctype"] == "Purchase Invoice"], "invoice comes later"
		)
		self.assertEqual(
			[d["name"] for d in result["order"]["documents"]["Purchase Receipt"]], [receipt.name]
		)

		# the supplier's Sales Invoice arrives through the API: billed against the receipt
		from ksa_retail.purchasing import make_purchase_invoice_from_sales_invoice as convert

		made = convert(
			doc={
				"name": "SUP-SI-201",
				"company": "Supplier Co",
				"items": [{"idx": 1, "item_code": "T-MIC", "qty": 12, "rate": 262, "production_year": "2025"}],
			},
			supplier=self.supplier,
		)
		self.assertEqual(made["update_stock"], 0, "the receipt already brought the stock in")
		invoice = frappe.get_doc("Purchase Invoice", made["name"])
		self.assertEqual((invoice.items[0].purchase_receipt, invoice.items[0].purchase_order), (receipt.name, purchase_order))
		invoice.submit()
		self.assertFalse(frappe.db.exists("Stock Ledger Entry", {"voucher_no": invoice.name}))

		billed = self.sale(
			[{**line, "qty": 2}],
			drop_ship={"supplier": self.supplier, "bill_no": "SUP-200", "rates": {"T-MIC": 262}, "supplier_delivers": 1},
		)
		self.assertEqual(doctypes(billed), ["Sales Order", "Purchase Order", "Purchase Receipt", "Purchase Invoice"])
		invoice = frappe.get_doc("Purchase Invoice", first(billed, "Purchase Invoice"))
		self.assertEqual((invoice.docstatus, invoice.update_stock, invoice.bill_no), (1, 0, "SUP-200"))

	def test_62b_register_supplier_from_pos(self):
		from ksa_retail.pos.api import catalog as catalog_api

		form = catalog_api.get_supplier_form()
		names = [f["fieldname"] for f in form if f["fieldtype"] not in ("Section Break", "Column Break")]
		for expected in ("supplier_name", "supplier_group", "mobile_no", "custom_street", "city"):
			self.assertIn(expected, names)
		made = catalog_api.register_supplier(
			values=json.dumps(
				{
					"supplier_name": f"{PREFIX} New Supplier",
					"supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}),
					"supplier_type": "Company",
					"mobile_no": "055 000 1111",
					"ignored_field": "x",
				}
			)
		)
		self.assertEqual(made["supplier_name"], f"{PREFIX} New Supplier")
		self.assertTrue(
			frappe.db.exists("Dynamic Link", {"link_doctype": "Supplier", "link_name": made["name"], "parenttype": "Contact"})
		)
		self.assertIn(made["name"], [s["name"] for s in catalog_api.search_suppliers(query=f"{PREFIX} New")])

	def test_63_create_item_from_pos(self):
		from ksa_retail.pos.api import catalog as catalog_api

		frappe.db.set_default("item_naming_by", "Naming Series")  # as on the site: automatic code
		try:
			form = catalog_api.get_item_form()
			names = [f["fieldname"] for f in form]
			self.assertNotIn("item_code", names)
			values = {}
			known = {"brand": "Michelin", "item_group": "Products", "stock_uom": "Nos", "ply_rating": "P04"}
			for field in form:
				name = field["fieldname"]
				if not field["reqd"] or name in values:
					continue
				if name in known:
					values[name] = known[name]
				elif field.get("choices"):
					values[name] = field["choices"][0]
				else:
					values[name] = f"Pattern {ref()[:6]}"
			made = catalog_api.create_item(values=json.dumps(values))
			item = frappe.get_doc("Item", made["item_code"])
			self.assertEqual(item.brand, "Michelin")
			if frappe.get_meta("Item").get_field("item_name").read_only:
				abbreviation = frappe.db.get_value("Brand", "Michelin", "custom_abbreviation") or "Michelin"
				self.assertTrue(item.item_name.startswith(abbreviation + " "), item.item_name)
				self.assertTrue(item.item_name.endswith(values["tire_pattern"]), item.item_name)
			self.assertFails(lambda: catalog_api.create_item(values=json.dumps(values)), "already exists")

			# a brand made from the item dialog
			brand_fields = [f["fieldname"] for f in catalog_api.get_brand_form()]
			self.assertIn("brand", brand_fields)
			brand_values = {"brand": f"{PREFIX} Brand"}
			if "custom_abbreviation" in brand_fields:
				brand_values["custom_abbreviation"] = "KTB"
			if "custom_origin" in brand_fields:
				brand_values["custom_origin"] = "Thailand"
			made_brand = catalog_api.create_brand(values=json.dumps(brand_values))
			self.assertEqual(made_brand["name"], f"{PREFIX} Brand")
			self.assertFails(lambda: catalog_api.create_brand(values=json.dumps(brand_values)), "already exists")
			item_with_brand = catalog_api.create_item(
				values=json.dumps({**values, "brand": made_brand["name"], "tire_pattern": f"Pattern {ref()[:6]}"})
			)
			self.assertEqual(frappe.db.get_value("Item", item_with_brand["item_code"], "brand"), made_brand["name"])
		finally:
			frappe.db.set_default("item_naming_by", "Item Code")

	def test_64_sales_and_payments_report(self):
		from ksa_retail.pos import reports

		before = reports.daily_summary()
		self.assertEqual(before["from_date"], str(frappe.utils.getdate()))
		self.sale(
			[{"item_code": "T-VAL", "qty": 2, "dims": {"production_year": "2025"}}],
			payments=[{"mode_of_payment": "Cash", "amount": 23}],
		)
		after = reports.daily_summary(mine=1)
		self.assertEqual(after["orders"]["count"], reports.daily_summary(mine=1)["orders"]["count"])
		total = reports.daily_summary()
		self.assertEqual(total["orders"]["count"], before["orders"]["count"] + 1)
		self.assertAlmostEqual(total["payments"]["received"], before["payments"]["received"] + 23, delta=0.01)
		cash = next(m for m in total["payments"]["by_mode"] if m["mode_of_payment"] == "Cash")
		self.assertGreaterEqual(cash["net"], 23)
		self.assertFails(lambda: reports.daily_summary("2026-12-05", "2026-12-01"), "from date")

		reports.export_xlsx()
		from io import BytesIO

		from openpyxl import load_workbook

		book = load_workbook(BytesIO(frappe.response["filecontent"]))
		self.assertEqual(len(book.worksheets), 4)
		self.assertTrue(frappe.response["filename"].endswith(".xlsx"))

	# ------------------------------------------------------------------ 7. returns
	def test_70_returns(self):
		order1 = orders.get_order(self.state["order1"])
		mic = line_of(order1, "T-MIC")
		self.assertEqual(mic["returnable"], 4)
		on_hand = stock.get_stock(["T-MIC"], self.warehouse)["T-MIC"][self.bucket_key("2024")]["on_hand"]
		credit = round(400 * 0.9 * 1.15, 2)
		result = sales.return_items(
			client_ref=ref(),
			sales_order=self.state["order1"],
			quantities={mic["so_detail"]: 1},
			refunds=[{"mode_of_payment": "Cash", "amount": credit}],
		)
		self.assertEqual(doctypes(result), ["Delivery Note", "Sales Invoice", "Payment Entry"])
		return_delivery, credit_note, _refund = [d["name"] for d in result["documents"]]
		self.assertEqual(
			stock.get_stock(["T-MIC"], self.warehouse)["T-MIC"][self.bucket_key("2024")]["on_hand"],
			on_hand + 1,
		)
		returned = frappe.db.get_value(
			"Delivery Note", return_delivery, ["is_return", "return_against"], as_dict=True
		)
		self.assertEqual((returned.is_return, returned.return_against), (1, self.state["delivery1"]))
		note = frappe.db.get_value(
			"Sales Invoice", credit_note, ["is_return", "return_against", "outstanding_amount"], as_dict=True
		)
		self.assertEqual((note.is_return, note.return_against), (1, self.state["invoice1"]))
		self.assertAlmostEqual(note.outstanding_amount, 0, delta=0.01)
		rows = frappe.get_all(
			"Sales Invoice Item", filters={"parent": credit_note}, fields=["delivery_note", "sales_order"]
		)
		self.assertTrue(
			rows
			and all(
				r.delivery_note == return_delivery and r.sales_order == self.state["order1"] for r in rows
			)
		)
		order = result["order"]
		self.assertAlmostEqual(order["total"], self.state["quote1"]["rounded_total"] - credit, delta=0.02)
		self.assertEqual(order["status"]["payment"], "done")
		self.assertEqual(line_of(order, "T-MIC")["returnable"], 3)
		self.assertFails(
			lambda: sales.return_items(
				client_ref=ref(), sales_order=self.state["order1"], quantities={mic["so_detail"]: 9}
			),
			"at most",
		)

		order2 = orders.get_order(self.state["order2"])
		outstanding = order2["outstanding"]
		result = sales.return_items(
			client_ref=ref(),
			sales_order=self.state["order2"],
			quantities={order2["lines"][0]["so_detail"]: 1},
		)
		self.assertEqual(doctypes(result), ["Delivery Note", "Sales Invoice"])
		return_delivery = first(result, "Delivery Note")
		credit_rows = frappe.get_all(
			"Sales Invoice Item", filters={"parent": first(result, "Sales Invoice")}, pluck="delivery_note"
		)
		self.assertTrue(all(r == return_delivery for r in credit_rows))
		self.assertEqual(frappe.db.get_value("Delivery Note", return_delivery, "per_billed"), 100)
		self.assertAlmostEqual(result["order"]["outstanding"], outstanding - 460, delta=0.02)

		order4 = orders.get_order(self.state["order4"])
		delivered_line = next(l for l in order4["lines"] if l["delivered_qty"] > 0)
		result = sales.return_items(
			client_ref=ref(), sales_order=self.state["order4"], quantities={delivered_line["so_detail"]: 1}
		)
		self.assertEqual(doctypes(result), ["Delivery Note"])

	# ------------------------------------------------------------------ 8. advances and credit
	def test_80_advances_and_credit(self):
		from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice

		result = self.sale(
			[{"item_code": "T-MIC", "qty": 1, "dims": {"production_year": "2025"}}],
			payments=[{"mode_of_payment": "Cash", "amount": 200}],
		)
		order_name, advance = result["order"]["name"], first(result, "Payment Entry")
		frappe.message_log = []
		desk_invoice = make_sales_invoice(order_name)
		# stock leaves with the Delivery Note, as with POS invoices (Desk's own batch picking
		# ignores Production Year)
		desk_invoice.update_stock = 0
		desk_invoice.allocate_advances_automatically = 0
		desk_invoice.insert()
		self.assertEqual([a.reference_name for a in desk_invoice.advances], [advance])
		self.assertFalse(any("pulled as advance" in str(m) for m in frappe.message_log))
		desk_invoice.submit()
		self.assertAlmostEqual(
			desk_invoice.outstanding_amount,
			(desk_invoice.rounded_total or desk_invoice.grand_total) - 200,
			delta=0.02,
		)

		open_invoices = payments.customer_open_invoices(self.customer, self.company)
		self.assertGreaterEqual(len(open_invoices), 2)
		result = sales.register_payment(
			client_ref=ref(), customer=self.customer, payments=[{"mode_of_payment": "Cash", "amount": 50}]
		)
		entry = frappe.get_doc("Payment Entry", result["documents"][0]["name"])
		self.assertEqual([r.reference_name for r in entry.references], [open_invoices[0].name])
		self.assertEqual(entry.unallocated_amount, 0)

		old_advance = self._free_receipt(120)
		before = sum(t.open_amount for t in payments.customer_open_invoices(self.customer, self.company))
		links = customers.apply_customer_credit(self.customer)["links"]
		old_advance.reload()
		self.assertTrue(links)
		self.assertLess(old_advance.unallocated_amount, 0.01)
		after = sum(t.open_amount for t in payments.customer_open_invoices(self.customer, self.company))
		self.assertGreaterEqual(before - after, 119.99)
		self.assertEqual(frappe.db.get_value("Payment Entry", advance, "unallocated_amount"), 0)

		second_advance = self._free_receipt(75)
		result = self.sale(
			[{"item_code": "T-MIC", "qty": 1, "dims": {"production_year": "2025"}}],
			payments=[{"mode_of_payment": "Cash", "amount": 100}],
			deliver=1,
		)
		result = sales.invoice_order(client_ref=ref(), sales_order=result["order"]["name"])
		invoice = frappe.get_doc("Sales Invoice", first(result, "Sales Invoice"))
		second_advance.reload()
		self.assertLess(second_advance.unallocated_amount, 0.01, "free money goes to the oldest open invoice")
		self.assertEqual([round(a.allocated_amount) for a in invoice.advances], [100])

	def _free_receipt(self, amount):
		entry = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"payment_type": "Receive",
				"company": self.company,
				"party_type": "Customer",
				"party": self.customer,
				"mode_of_payment": "Cash",
				"paid_from": frappe.db.get_value("Company", self.company, "default_receivable_account"),
				"paid_to": context.payment_mode("Cash")["account"],
				"paid_amount": amount,
				"received_amount": amount,
				"reference_no": "X",
				"reference_date": nowdate(),
			}
		)
		entry.insert()
		entry.submit()
		return entry

	# ------------------------------------------------------------------ 9. money read model
	def test_90_paid_amounts_and_returns_in_totals(self):
		result = self.sale(
			[{"item_code": "T-MIC", "qty": 1, "dims": {"production_year": "2025"}}],
			payments=[{"mode_of_payment": "Cash", "amount": 100}],
		)
		order_name = result["order"]["name"]
		sales.deliver_order(client_ref=ref(), sales_order=order_name)
		result = sales.invoice_order(client_ref=ref(), sales_order=order_name)
		invoice = first(result, "Sales Invoice")
		self.assertAlmostEqual(
			result["order"]["paid"],
			100,
			delta=0.01,
			msg="advance pulled into the invoice is not counted twice",
		)
		result = sales.register_payment(
			client_ref=ref(),
			customer=self.customer,
			sales_order=order_name,
			payments=[{"mode_of_payment": "Cash", "amount": 100}],
		)
		self.assertEqual(
			frappe.get_all(
				"Payment Entry Reference",
				filters={"parent": result["documents"][0]["name"]},
				pluck="reference_name",
			),
			[invoice],
		)
		self.assertAlmostEqual(result["order"]["paid"], 200, delta=0.01)

		result = self.sale([{"item_code": "T-MIC", "qty": 2, "dims": {"production_year": "2025"}}])
		order_name, line = result["order"]["name"], result["order"]["lines"][0]
		sales.deliver_order(
			client_ref=ref(),
			sales_order=order_name,
			payments=[{"mode_of_payment": "Cash", "amount": result["order"]["total"]}],
		)
		result = sales.return_items(
			client_ref=ref(), sales_order=order_name, quantities={line["so_detail"]: 1}
		)
		self.assertAlmostEqual(
			result["order"]["total"], 460, delta=0.02, msg="goods returned before invoicing leave the total"
		)
		self.assertEqual(result["order"]["status"]["delivery"], "done")
		result = sales.invoice_order(client_ref=ref(), sales_order=order_name)
		self.assertTrue(
			all(result["order"]["status"][k] == "done" for k in ("payment", "invoice", "delivery"))
		)
		self.assertNotIn(
			order_name, [o["name"] for o in orders.list_orders(self.customer, only_incomplete=1)]
		)

		for target in payments.customer_open_invoices(self.customer, self.company):
			sales.register_payment(
				client_ref=ref(),
				customer=self.customer,
				payments=[{"mode_of_payment": "Cash", "amount": target.open_amount}],
			)
		result = self.sale([{"item_code": "T-MIC", "qty": 1, "dims": {"production_year": "2025"}}], deliver=1)
		order_name, line = result["order"]["name"], result["order"]["lines"][0]
		sales.invoice_order(
			client_ref=ref(), sales_order=order_name, payments=[{"mode_of_payment": "Cash", "amount": 460}]
		)
		credit_before = customers.get_customer(self.customer)["advance"]
		result = sales.return_items(
			client_ref=ref(), sales_order=order_name, quantities={line["so_detail"]: 1}
		)
		order = result["order"]
		self.assertAlmostEqual(order["total"], 0, delta=0.01)
		self.assertAlmostEqual(order["refund_due"], 460, delta=0.02)
		self.assertAlmostEqual(order["returns_value"], 460, delta=0.02)
		self.assertGreaterEqual(result["customer"]["advance"] - credit_before, 459.99)

		self.sale([{"item_code": "T-MIC", "qty": 1, "dims": {"production_year": "2025"}}])
		open_orders = payments.customer_open_orders(self.customer, self.company)
		result = sales.register_payment(
			client_ref=ref(), customer=self.customer, payments=[{"mode_of_payment": "Cash", "amount": 50}]
		)
		entry = frappe.get_doc("Payment Entry", result["documents"][0]["name"])
		self.assertEqual(
			(entry.references[0].reference_doctype, entry.references[0].reference_name),
			("Sales Order", open_orders[0].name),
		)
		self.assertLess(entry.unallocated_amount, 0.01)

	# ------------------------------------------------------------------ order list
	def test_94b_sales_order_from_another_site_to_purchase_order(self):
		from frappe.utils import add_days

		from ksa_retail.purchasing import make_purchase_invoice_from_sales_invoice as convert_invoice
		from ksa_retail.purchasing import make_purchase_order_from_sales_order as convert_order

		due = add_days(nowdate(), 5)
		source = {
			"doctype": "Sales Order",
			"name": "SUP-SO-1",
			"company": "Supplier Co",
			"transaction_date": nowdate(),
			"delivery_date": due,
			"grand_total": round((6 * 250 + 10 * 3) * 1.15, 2),
			"items": [
				{"idx": 1, "item_code": "T-MIC", "qty": 6, "rate": 250, "delivery_date": due},
				{"idx": 2, "item_code": "T-VAL", "qty": 10, "rate": 3},
			],
		}
		made = convert_order(doc=json.dumps({"data": source}), supplier=self.supplier)
		self.assertEqual((made["created"], made["docstatus"], made["order_confirmation_no"]), (True, 0, "SUP-SO-1"))
		self.assertAlmostEqual(made["difference"], 0, delta=0.01)
		order = frappe.get_doc("Purchase Order", made["name"])
		self.assertEqual(
			[(r.item_code, r.qty, r.rate, str(r.schedule_date)) for r in order.items],
			[("T-MIC", 6, 250, str(due)), ("T-VAL", 10, 3, str(due))],
		)
		self.assertEqual(convert_order(doc=source, supplier=self.supplier)["name"], made["name"])
		self.assertFails(lambda: convert_order(doc={**source, "doctype": "Quotation"}, supplier=self.supplier), "expected")

		submitted = convert_order(doc={**source, "name": "SUP-SO-2"}, supplier=self.supplier, submit=1)
		self.assertEqual(submitted["docstatus"], 1)

		# the supplier's Sales Invoice carries our order as the customer's purchase order
		billed = convert_invoice(
			doc={
				"name": "SUP-SI-SO-2",
				"company": "Supplier Co",
				"po_no": submitted["name"],
				"items": [{"idx": 1, "item_code": "T-MIC", "qty": 6, "rate": 250, "production_year": "2025"}],
			},
			supplier=self.supplier,
		)
		self.assertEqual((billed["purchase_orders"], billed["update_stock"]), ([submitted["name"]], 1))

	def test_94b2_delivery_note_from_another_site_to_purchase_receipt(self):
		from ksa_retail.purchasing import make_purchase_order_from_sales_order as convert

		ordered = convert(
			doc={
				"doctype": "Sales Order",
				"name": "SUP-SO-DN",
				"company": "Supplier Co",
				"items": [{"idx": 1, "item_code": "T-MIC", "qty": 6, "rate": 250}],
			},
			supplier=self.supplier,
			submit=1,
		)
		delivery = {
			"doctype": "Delivery Note",
			"name": "SUP-DN-1",
			"company": "Supplier Co",
			"posting_date": nowdate(),
			"items": [
				{"idx": 1, "item_code": "T-MIC", "qty": 4, "rate": 250, "production_year": "2025",
				 "against_sales_order": "SUP-SO-DN"},
			],
		}  # fmt: skip
		received = convert(doc=delivery, supplier=self.supplier)
		self.assertEqual(
			(received["doctype"], received["docstatus"], received["purchase_orders"]),
			("Purchase Receipt", 0, [ordered["name"]]),
			"a draft received from the order made from their Sales Order",
		)
		receipt = frappe.get_doc("Purchase Receipt", received["name"])
		row = receipt.items[0]
		self.assertEqual((row.qty, row.rate, row.production_year), (4, 250, "2025"))
		self.assertEqual((row.purchase_order, receipt.supplier_delivery_note), (ordered["name"], "SUP-DN-1"))
		self.assertTrue(row.warehouse)
		again = convert(doc=delivery, supplier=self.supplier)
		self.assertEqual((again["created"], again["name"]), (False, received["name"]))

		# the remaining 2 of the order plus a line it never had, submitted: stock comes in
		received = convert(
			doc={
				**delivery,
				"name": "SUP-DN-2",
				"items": [
					{"idx": 1, "item_code": "T-MIC", "qty": 2, "rate": 250, "production_year": "2025",
					 "against_sales_order": "SUP-SO-DN"},
					{"idx": 2, "item_code": "T-VAL", "qty": 5, "rate": 3, "production_year": "2025"},
				],
			},
			supplier=self.supplier,
			submit=1,
		)  # fmt: skip
		self.assertEqual(received["docstatus"], 1)
		self.assertEqual(len(received["purchase_orders"]), 2, "a new, submitted order for the extra line")
		new_order = next(o for o in received["purchase_orders"] if o != ordered["name"])
		self.assertEqual(frappe.db.get_value("Purchase Order", new_order, "docstatus"), 1)
		self.assertTrue(frappe.db.exists("Stock Ledger Entry", {"voucher_no": received["name"], "is_cancelled": 0}))
		self.assertFails(lambda: convert(doc={**delivery, "name": "SUP-DN-R", "is_return": 1}, supplier=self.supplier), "return")

	def test_94c_zatca_national_address(self):
		from ksa_retail.pos.api import catalog as catalog_api
		from ksa_retail.pos.api import customers as customers_api

		form = customers_api.get_registration_form()
		by_name = {f["fieldname"]: f for f in form}
		for fieldname in ("custom_street", "custom_building_number", "custom_area", "custom_additional_number", "pincode"):
			self.assertIn(fieldname, by_name)
		self.assertEqual(by_name["address_line1"]["mandatory_depends_on"], "eval:doc.customer_type=='Individual'")
		self.assertEqual(by_name["custom_street"]["depends_on"], "eval:doc.customer_type!='Individual'")
		self.assertEqual(by_name["custom_building_number"]["mandatory_depends_on"], "eval:doc.customer_type=='Company'")

		company = {
			"customer_name": f"{PREFIX} Co Buyer",
			"customer_type": "Company",
			"customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}),
			"territory": "Saudi Arabia",
			"payment_terms": self.cash_terms,
			"tax_id": "300000000000003",
			"country": "Saudi Arabia",
		}
		# the module directly: the endpoint switches to the cashier's POS language
		frappe.local.lang = "en"
		register = pos_customers.register
		self.assertFails(lambda: register(company), "national address")
		address = {
			"custom_street": "Prince Sultan St",
			"custom_building_number": "8539",
			"custom_additional_number": "3561",
			"custom_area": "Al Nuzha",
			"city": "Jeddah",
			"pincode": "23545",
		}
		self.assertFails(lambda: register({**company, **address, "custom_building_number": "85"}), "4 digits")
		self.assertFails(lambda: register({**company, **address, "pincode": "235"}), "5 digits")

		made = register({**company, **address})
		self.assertTrue(made["has_address"])
		row = frappe.db.get_value(
			"Address",
			frappe.db.get_value("Customer", made["name"], "customer_primary_address"),
			["address_line1", "address_line2", "city", "pincode", *address.keys()],
			as_dict=True,
		)
		self.assertEqual((row.address_line1, row.address_line2), ("8539 Prince Sultan St", "Al Nuzha - الرقم الإضافي: 3561"))
		self.assertEqual({k: row[k] for k in address}, address)

		# Desk quick entry inserts the customer with the same values
		desk = frappe.get_doc(
			{"doctype": "Customer", **company, "customer_name": f"{PREFIX} Desk Buyer", **address, "pincode": "23546"}
		).insert()
		desk_address = frappe.get_doc("Address", desk.customer_primary_address)
		self.assertEqual((desk_address.custom_area, desk_address.pincode), ("Al Nuzha", "23546"))

		# an individual: one address line; the city is the territory
		individual = {
			**company,
			"customer_type": "Individual",
			"customer_name": f"{PREFIX} Walk-in",
			"territory": "Riyadh" if frappe.db.exists("Territory", "Riyadh") else "Saudi Arabia",
		}
		individual.pop("country")
		self.assertFails(lambda: register(individual), "address")
		walk_in = register({**individual, "address_line1": "Al Malqa, near the park"})
		self.assertTrue(walk_in["has_address"])
		walk_in_address = frappe.db.get_value(
			"Address",
			frappe.db.get_value("Customer", walk_in["name"], "customer_primary_address"),
			["address_line1", "city", "country", "custom_street"],
			as_dict=True,
		)
		self.assertEqual(
			(walk_in_address.address_line1, walk_in_address.city, walk_in_address.custom_street),
			("Al Malqa, near the park", individual["territory"], None),
		)
		self.assertTrue(walk_in_address.country)

		supplier = catalog_api.register_supplier(
			values=json.dumps(
				{
					"supplier_name": f"{PREFIX} Addressed Supplier",
					"supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}),
					"supplier_type": "Company",
					**address,
				}
			)
		)
		supplier_address = frappe.db.get_value(
			"Dynamic Link", {"link_doctype": "Supplier", "link_name": supplier["name"], "parenttype": "Address"}, "parent"
		)
		self.assertEqual(frappe.db.get_value("Address", supplier_address, "custom_building_number"), "8539")

	def test_95_order_list_and_filter(self):
		every = orders.list_orders(self.customer)
		incomplete = [o["name"] for o in orders.list_orders(self.customer, only_incomplete=1)]
		self.assertGreaterEqual(len(every), 4)
		self.assertNotIn(self.state["order1"], incomplete)
		self.assertIn(self.state["order4"], incomplete)

	# ------------------------------------------------------------------ duplicate protection
	def test_96_duplicate_protection(self):
		client_ref = ref()
		calls = []

		def failing():
			calls.append(1)
			raise frappe.ValidationError("boom")

		with self.assertRaises(frappe.ValidationError):
			idempotency.run_once(client_ref, failing)
		self.assertEqual(
			idempotency.run_once(client_ref, lambda: {"ok": True}),
			{"ok": True},
			"a failed action can be retried",
		)

		lines = [{"item_code": "T-VAL", "qty": 1, "dims": {"production_year": "2025"}}]
		client_ref = ref()
		first_result = self.sale(lines, client_ref=client_ref)
		frappe.cache.delete(idempotency._keys(client_ref)[0])  # e.g. Redis flushed
		count = frappe.db.count("Sales Order", {"customer": self.customer})
		again = self.sale(lines, client_ref=client_ref)
		self.assertEqual(again["order"]["name"], first_result["order"]["name"])
		self.assertEqual(frappe.db.count("Sales Order", {"customer": self.customer}), count)

	# ------------------------------------------------------------------ permissions
	def test_97_permissions_and_preferences(self):
		self.assertFails(lambda: session.set_preference("lang", "fr"), "invalid")
		self.assertFails(lambda: session.set_preference("color", "x"), "unknown")
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": "ksa-pos-viewer@example.com",
				"first_name": "Viewer",
				"send_welcome_email": 0,
				"roles": [{"role": "Stock User"}],
			}
		).insert(ignore_permissions=True)
		frappe.set_user(user.name)
		from ksa_retail.pos.permissions import has_app_permission

		self.assertFalse(has_app_permission())
		for call in (
			lambda: self.sale([{"item_code": "T-VAL", "qty": 1, "dims": {"production_year": "2025"}}]),
			lambda: customers.search_customers("a"),
			lambda: catalog.quote_sale(self.customer, [{"item_code": "T-VAL", "qty": 1}]),
			lambda: orders.list_orders(self.customer),
		):
			self.assertFails(call, "not permitted")

	# ------------------------------------------------------------------ warehouse choice
	def test_98_warehouse_choice(self):
		permitted = context.permitted_warehouses(self.company)
		self.assertIn(self.warehouse, permitted, "unrestricted users see every warehouse of the company")
		other = next(name for name in permitted if name != self.warehouse)

		session.set_preference("warehouse", other)
		context.clear_cache()
		self.assertEqual(context.get_context().warehouse, other)
		mic = next(i for i in catalog.search_items("T-MIC")["items"] if i.item_code == "T-MIC")
		self.assertEqual(mic.stock, [], "stock is shown for the selected warehouse")
		self.assertFails(
			lambda: self.sale([{"item_code": "T-MIC", "qty": 1, "dims": {"production_year": "2025"}}]),
			"available",
		)

		session.set_preference("warehouse", self.warehouse)
		context.clear_cache()
		self.assertEqual(context.get_context().warehouse, self.warehouse)

		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": "ksa-pos-branch@example.com",
				"first_name": "Branch",
				"send_welcome_email": 0,
				"roles": [{"role": "Sales User"}, {"role": "Stock User"}],
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": user.name,
				"allow": "Warehouse",
				"for_value": self.warehouse,
				"is_default": 1,
			}
		).insert(ignore_permissions=True)
		frappe.set_user(user.name)
		context.clear_cache()
		self.assertEqual(context.permitted_warehouses(self.company), [self.warehouse])
		self.assertEqual(context.get_context().warehouse, self.warehouse)
		self.assertFails(lambda: session.set_preference("warehouse", other), "not permitted")
		frappe.set_user("Administrator")
		context.clear_cache()

	# ------------------------------------------------------------------ order made before VAT existed
	def test_99_order_without_vat_invoiced_with_vat(self):
		template = context.get_context().tax_template
		frappe.db.set_value("Sales Taxes and Charges Template", template, "is_default", 0)
		context.clear_cache()
		self.assertIsNone(context.get_context().tax_template)
		result = self.sale([{"item_code": "T-MIC", "qty": 2, "dims": {"production_year": "2025"}}], deliver=1)
		order_name, line = result["order"]["name"], result["order"]["lines"][0]
		self.assertAlmostEqual(result["order"]["total"], 800, delta=0.01, msg="no VAT on the order")

		frappe.db.set_value("Sales Taxes and Charges Template", template, "is_default", 1)
		context.clear_cache()
		sales.return_items(client_ref=ref(), sales_order=order_name, quantities={line["so_detail"]: 1})
		result = sales.invoice_order(
			client_ref=ref(), sales_order=order_name, payments=[{"mode_of_payment": "Cash", "amount": 460}]
		)
		invoice = frappe.get_doc("Sales Invoice", first(result, "Sales Invoice"))
		order = result["order"]
		self.assertAlmostEqual(invoice.grand_total, 460, delta=0.01, msg="VAT added on the invoice")
		self.assertAlmostEqual(order["total"], 460, delta=0.01, msg="order total follows what was invoiced")
		self.assertAlmostEqual(order["refund_due"], 0, delta=0.01, msg="no false refund")
		self.assertTrue(all(order["status"][k] == "done" for k in ("payment", "invoice", "delivery")))

		from erpnext.accounts.utils import get_balance_on

		card = customers.get_customer(self.customer)
		self.assertAlmostEqual(
			card["balance"],
			get_balance_on(party_type="Customer", party=self.customer, company=self.company),
			delta=0.01,
		)

	# ------------------------------------------------------------------ 9x. rules added 2026-11-25
	def test_91_cash_customer_pays_whole_order(self):
		cash_customer = customers.register_customer(
			{
				"customer_name": f"{PREFIX} Cash Buyer",
				"customer_type": "Individual",
				"customer_group": "Individual",
				"territory": "Saudi Arabia",
				"payment_terms": self.cash_terms,
				"address_line1": "Al Malqa",
			}
		)
		self.assertTrue(cash_customer["cash_only"])
		self.assertFalse(customers.get_customer(self.customer)["cash_only"])
		lines = [{"item_code": "T-VAL", "qty": 2, "dims": {"production_year": "2025"}}]
		total = catalog.quote_sale(customer=cash_customer["name"], lines=lines)["rounded_total"]

		def sale(payments):
			return sales.create_sale(
				client_ref=ref(), customer=cash_customer["name"], lines=lines, payments=payments
			)

		self.assertFails(lambda: sale([]), "paid now")
		self.assertFails(lambda: sale([{"mode_of_payment": "Cash", "amount": total - 1}]), "paid now")
		result = sale([{"mode_of_payment": "Cash", "amount": total}])
		self.assertEqual(result["order"]["status"]["payment"], "done")

		# free credit counts towards the next order
		sales.register_payment(
			client_ref=ref(),
			customer=cash_customer["name"],
			payments=[{"mode_of_payment": "Cash", "amount": total}],
		)
		self.assertIn("Sales Order", doctypes(sale([])))

	def test_92_minimum_margin_over_valuation(self):
		frappe.db.set_value("Brand", "Michelin", "ksa_min_margin", 20)
		try:
			minimum = margins.minimum_rates(["T-MIC"], self.warehouse)["T-MIC"]
			self.assertGreater(minimum["valuation_rate"], 0)
			self.assertAlmostEqual(minimum["min_rate"], round(minimum["valuation_rate"] + 20, 2), delta=0.01)
			self.assertEqual(minimum["margin"], 20)
			card = next(i for i in catalog.search_items("T-MIC")["items"] if i["item_code"] == "T-MIC")
			self.assertAlmostEqual(card["min_rate"], minimum["min_rate"], delta=0.01)

			below = minimum["min_rate"] - 5
			line = {"item_code": "T-MIC", "qty": 1, "dims": {"production_year": "2025"}}
			quote = catalog.quote_sale(customer=self.customer, lines=[{**line, "rate": below}])
			self.assertAlmostEqual(quote["lines"][0]["min_rate"], minimum["min_rate"], delta=0.01)
			self.assertFails(lambda: self.sale([{**line, "rate": below}]), "minimum")
			self.assertFails(
				lambda: self.sale(
					[{**line, "rate": minimum["min_rate"] + 1}], discount={"type": "pct", "value": 10}
				),
				"minimum",
			)
			result = self.sale([{**line, "rate": minimum["min_rate"] + 1}])
			so_line = result["order"]["lines"][0]
			self.assertFails(
				lambda: sales.update_order(
					client_ref=ref(),
					sales_order=result["order"]["name"],
					lines=[{**line, "so_detail": so_line["so_detail"], "rate": below}],
				),
				"minimum",
			)

			frappe.db.set_value("Brand", "Michelin", "ksa_min_margin", 50)
			self.assertAlmostEqual(
				margins.minimum_rates(["T-MIC"], self.warehouse)["T-MIC"]["min_rate"],
				round(minimum["valuation_rate"] + 50, 2),
				delta=0.01,
			)
		finally:
			frappe.db.set_value("Brand", "Michelin", "ksa_min_margin", 0)

	def test_93_edit_order_with_supplier_line(self):
		result = self.sale(
			[
				{"item_code": "T-MIC", "qty": 60, "dims": {"production_year": "2025"}, "drop_ship": 1},
				{"item_code": "T-VAL", "qty": 1, "dims": {"production_year": "2025"}},
			],
			drop_ship={"supplier": self.supplier, "rates": {"T-MIC": 265}},
		)
		order = result["order"]
		supplier_line = next(l for l in order["lines"] if l["from_supplier"])
		self.assertEqual(supplier_line["supplier"], self.supplier)
		self.assertIsNone(order["edit_block"])

		edited_lines = [
			{
				"so_detail": supplier_line["so_detail"],
				"item_code": "T-MIC",
				"qty": 70,
				"dims": {"production_year": "2025"},
				"drop_ship": 1,
			},
			{"item_code": "T-VAL", "qty": 3, "dims": {"production_year": "2025"}},
		]
		# the live quote while editing has no supplier dialog: it must not ask for one
		self.assertTrue(catalog.quote_sale(customer=self.customer, lines=edited_lines)["grand_total"] > 0)

		result = sales.update_order(client_ref=ref(), sales_order=order["name"], lines=edited_lines)
		rows = {l["item_code"]: l for l in result["order"]["lines"]}
		self.assertEqual((rows["T-MIC"]["qty"], rows["T-MIC"]["from_supplier"]), (70, 1))
		self.assertEqual(rows["T-MIC"]["supplier"], self.supplier)
		self.assertEqual(rows["T-VAL"]["qty"], 3)

		self.assertFails(
			lambda: sales.update_order(
				client_ref=ref(),
				sales_order=order["name"],
				lines=[
					*edited_lines,
					{"item_code": "T-DROP", "qty": 2, "dims": {"production_year": "2025"}, "drop_ship": 1},
				],
			),
			"new sale",
		)

	def test_94_sales_invoice_from_another_site_to_purchase_invoice(self):
		from ksa_retail.purchasing import make_purchase_invoice_from_sales_invoice as convert

		result = self.sale(
			[
				{"item_code": "T-MIC", "qty": 2, "rate": 420, "dims": {"production_year": "2024"}},
				{"item_code": "T-VAL", "qty": 4, "dims": {"production_year": "2025"}},
			],
			deliver=1,
		)
		result = sales.invoice_order(client_ref=ref(), sales_order=result["order"]["name"])
		source = frappe.get_doc("Sales Invoice", first(result, "Sales Invoice")).as_dict(
			convert_dates_to_str=True
		)
		seller = f"{PREFIX} Seller Co"
		frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": seller,
				"supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}),
			}
		).insert()
		source["company"] = seller  # as issued by the other site's company
		seller_supplier = frappe.db.get_value("Supplier", {"supplier_name": seller})
		# the seller calls T-MIC "PIR-205": mapped in T-MIC's Supplier Items; T-VAL keeps its code
		mic = frappe.get_doc("Item", "T-MIC")
		mic.append("supplier_items", {"supplier": seller_supplier, "supplier_part_no": "PIR-205"})
		mic.save()
		for row in source["items"]:
			if row["item_code"] == "T-MIC":
				row["item_code"] = "PIR-205"
		payload = json.dumps({"data": source}, default=str)

		made = convert(doc=payload)
		self.assertTrue(made["created"])
		self.assertEqual(made["purchase_orders"], [], "no open order of this supplier: a plain invoice")
		self.assertAlmostEqual(made["difference"], 0, delta=0.01, msg="same VAT rate on both sides")
		invoice = frappe.get_doc("Purchase Invoice", made["name"])
		self.assertEqual(
			(invoice.docstatus, invoice.update_stock, invoice.supplier, invoice.bill_no),
			(0, 1, frappe.db.get_value("Supplier", {"supplier_name": seller}), source["name"]),
		)
		self.assertFalse(invoice.set_warehouse)
		got = [(r.item_code, r.qty, r.rate, r.production_year, r.warehouse) for r in invoice.items]
		want = [
			("T-MIC" if r["item_code"] == "PIR-205" else r["item_code"], r["qty"], r["rate"], r["production_year"], None)
			for r in source["items"]
		]
		self.assertEqual(got, want)

		again = convert(doc=payload)
		self.assertEqual((again["created"], again["name"]), (False, made["name"]))

		# the warehouse is picked before submitting, then stock comes in per production year
		invoice.set_warehouse = self.warehouse
		for row in invoice.items:
			row.warehouse = self.warehouse
		invoice.save()
		invoice.submit()
		self.assertEqual(
			frappe.db.get_value(
				"Stock Ledger Entry",
				{"voucher_no": invoice.name, "item_code": "T-MIC", "is_cancelled": 0},
				"production_year",
			),
			"2024",
		)

		self.assertFails(
			lambda: convert(doc={**source, "name": "X-1", "items": [{**source["items"][0], "item_code": "NOPE"}]}),
			"supplier part no",
		)
		valve = frappe.get_doc("Item", "T-VAL")
		valve.append("supplier_items", {"supplier": seller_supplier, "supplier_part_no": "PIR-205"})
		valve.save()
		self.assertFails(lambda: convert(doc={**source, "name": "X-4"}), "more than one item")
		self.assertFails(lambda: convert(doc={**source, "name": "X-2", "is_return": 1}), "return")
		self.assertFails(lambda: convert(doc={**source, "name": "X-3", "company": "Nobody Ltd"}), "no supplier")
