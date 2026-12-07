import assert from "node:assert/strict";
import { test } from "node:test";
import { addStockQuantity, clampQuantity, quantityInCart, toSaleLines, type CartLine } from "../../public/js/ksa_pos/domain/cart";
import { amountDue, cashShortfall, isBelowMinimum, orderMoney, quoteMoney, submitIntent } from "../../public/js/ksa_pos/domain/checkout";
import { collectValues, formLayout, isRequired, isShown } from "../../public/js/ksa_pos/domain/forms";
import { dimensionKey, dimensionLabel } from "../../public/js/ksa_pos/domain/dimensions";
import { documentTimeline, printTarget } from "../../public/js/ksa_pos/domain/documents";
import { formatAmount, round2 } from "../../public/js/ksa_pos/domain/money";
import { fillAmount, missingReference, nextMode, paymentTotal, toPaymentInputs, type PaymentRow } from "../../public/js/ksa_pos/domain/payments";
import { remainingQuantity } from "../../public/js/ksa_pos/domain/stock";
import { initials } from "../../public/js/ksa_pos/domain/text";
import type { CatalogItem, OrderDetail, PaymentMode, Totals } from "../../public/js/ksa_pos/types";

const FIELDS = ["production_year", "tire_size"];

const line = (patch: Partial<CartLine> = {}): CartLine => ({
	key: "a",
	item_code: "MIC",
	item_name: "Michelin",
	dims: { production_year: "2024" },
	qty: 2,
	rate: null,
	price: 465,
	drop_ship: false,
	so_detail: null,
	...patch,
});

const item: CatalogItem = {
	item_code: "MIC",
	item_name: "Michelin",
	brand: "Michelin",
	image: null,
	stock_uom: "Unit",
	is_stock_item: 1,
	item_group: "Products",
	rate: 465,
	specs: [],
	stock: [
		{ dims: { production_year: "2024", tire_size: "" }, on_hand: 15, reserved: 0, available: 15 },
		{ dims: { production_year: "2025", tire_size: null }, on_hand: 34, reserved: 4, available: 30 },
	],
};

const totals = (grand: number): Totals => ({
	subtotal: grand,
	discount: 0,
	net_total: grand,
	taxes: [],
	total_taxes: 0,
	grand_total: grand,
	rounded_total: grand,
	lines: [],
});

const order = (patch: Partial<OrderDetail> = {}): OrderDetail => ({
	name: "SO-1",
	customer: "C",
	customer_name: "C",
	date: "2026-11-19",
	status_label: "To Deliver",
	lines: [],
	totals: totals(900),
	total: 900,
	gross_total: 900,
	returns_value: 0,
	paid: 0,
	outstanding: 900,
	refund_due: 0,
	credit: 0,
	status: { payment: "pending", payment_pct: 0, invoice: "pending", invoice_pct: 0, delivery: "pending", delivery_pct: 0 },
	can_deliver: true,
	can_invoice: false,
	can_return: false,
	drop_ship: false,
	edit_block: null,
	supplier_unbilled: false,
	documents: { "Sales Order": [], "Delivery Note": [], "Sales Invoice": [], "Payment Entry": [], "Purchase Order": [], "Purchase Invoice": [] },
	...patch,
});

test("dimension keys treat empty and missing values alike", () => {
	assert.equal(dimensionKey({ production_year: "2025", tire_size: null }, FIELDS), dimensionKey({ production_year: "2025" }, FIELDS));
	assert.equal(dimensionLabel({ production_year: "2025", tire_size: "205/55R16" }, FIELDS), "2025 · 205/55R16");
});

test("adding the same item and year merges lines; another year is a new line", () => {
	const merged = addStockQuantity([line()], line({ key: "b", qty: 1 }), FIELDS, false);
	assert.equal(merged.length, 1);
	assert.equal(merged[0].qty, 3);
	const separate = addStockQuantity([line()], line({ key: "b", dims: { production_year: "2025" } }), FIELDS, false);
	assert.equal(separate.length, 2);
});

test("supplier lines never merge with stock lines and don't use stock", () => {
	const lines = [line({ drop_ship: true, qty: 5 })];
	assert.equal(quantityInCart(lines, "MIC", { production_year: "2024" }, FIELDS), 0);
	assert.equal(addStockQuantity(lines, line({ key: "b" }), FIELDS, false).length, 2);
});

test("remaining quantity per production year, net of the cart", () => {
	const lines = [line({ qty: 10 })];
	assert.equal(remainingQuantity({ item, itemCode: "MIC", dims: { production_year: "2024" }, fields: FIELDS, lines, editingOrder: null }), 5);
	assert.equal(remainingQuantity({ item, itemCode: "MIC", dims: { production_year: "2025" }, fields: FIELDS, lines, editingOrder: null }), 30);
	assert.equal(
		remainingQuantity({ item, itemCode: "MIC", dims: { production_year: "2024" }, fields: FIELDS, lines, editingOrder: null, exceptLineKey: "a" }),
		15,
	);
	assert.equal(remainingQuantity({ item: undefined, itemCode: "X", dims: {}, fields: FIELDS, lines: [], editingOrder: null }), Infinity);
});

test("an order being edited gets its own reservation back", () => {
	const editing = order({
		lines: [
			{
				so_detail: "r1", item_code: "MIC", item_name: "Michelin", qty: 4, rate: 465, amount: 1860, delivered_qty: 1, billed_qty: 0,
				returned: 0, pending_delivery: 3, pending_billing: 1, returnable: 1, drop_ship: 0, supplier: null, dims: { production_year: "2024" },
			},
		],
	});
	assert.equal(remainingQuantity({ item, itemCode: "MIC", dims: { production_year: "2024" }, fields: FIELDS, lines: [], editingOrder: editing }), 18);
});

test("quantity clamps to 1..maximum", () => {
	assert.equal(clampQuantity(0, 10), 1);
	assert.equal(clampQuantity(12.7, 10), 10);
	assert.equal(clampQuantity(Number.NaN, 10), 1);
});

test("payments: totals, inputs, fill remaining, next mode, references", () => {
	const rows: PaymentRow[] = [
		{ id: "1", mode: "Cash", amount: 1000, reference: "" },
		{ id: "2", mode: "Wire Transfer", amount: 0, reference: "" },
	];
	const modes: PaymentMode[] = [
		{ name: "Cash", type: "Cash", account: "Cash - MA", requires_reference: false, is_default: true },
		{ name: "Wire Transfer", type: "Bank", account: "Bank - MA", requires_reference: true, is_default: false },
	];
	assert.equal(paymentTotal(rows), 1000);
	assert.deepEqual(toPaymentInputs(rows), [{ mode_of_payment: "Cash", amount: 1000, reference_no: null }]);
	assert.equal(fillAmount(rows, "2", 1697.4), 697.4);
	assert.equal(fillAmount(rows, "2", 500), 0);
	assert.equal(nextMode(rows.slice(0, 1), modes), "Wire Transfer");
	assert.equal(missingReference([{ id: "3", mode: "Wire Transfer", amount: 5, reference: " " }], modes)?.id, "3");
	assert.equal(missingReference([{ id: "3", mode: "Wire Transfer", amount: 0, reference: "" }], modes), undefined);
});

test("main button intent follows what the cashier entered", () => {
	assert.equal(submitIntent({ editing: false, viewingOrder: false, hasItems: false, hasPayment: false }), "none");
	assert.equal(submitIntent({ editing: false, viewingOrder: false, hasItems: true, hasPayment: false }), "items");
	assert.equal(submitIntent({ editing: false, viewingOrder: false, hasItems: true, hasPayment: true }), "both");
	assert.equal(submitIntent({ editing: false, viewingOrder: true, hasItems: true, hasPayment: true }), "pay");
	assert.equal(submitIntent({ editing: true, viewingOrder: false, hasItems: true, hasPayment: true }), "save");
});

test("order money: returns reduce the total; overpayment is a refund due", () => {
	const returned = order({ total: 0, gross_total: 943, returns_value: 943, paid: 0, refund_due: 700, outstanding: 0, totals: totals(943) });
	const view = orderMoney(returned, 0);
	assert.equal(view.net, 0);
	assert.equal(view.paidBefore, 700);
	assert.equal(view.balance, 700);
	assert.equal(view.balanceLabel, "refund_due");
	const paying = orderMoney(order({ paid: 500, outstanding: 400 }), 400);
	assert.equal(paying.balance, 0);
	assert.equal(paying.balanceLabel, "remaining");
	assert.equal(amountDue(order({ outstanding: 100 }), null), 100);
});

test("new sale money: paying more than the total becomes customer credit", () => {
	const view = quoteMoney(totals(1697.4), 2000, null);
	assert.equal(view.balanceLabel, "credit");
	assert.equal(round2(view.balance), 302.6);
	assert.equal(amountDue(null, totals(1697.4)), 1697.4);
});

test("documents timeline is ordered by creation across document types", () => {
	const timeline = documentTimeline(
		order({
			documents: {
				"Sales Order": [{ name: "SO-1", creation: "2026-11-19 09:00:00" }],
				"Delivery Note": [{ name: "DN-2", creation: "2026-11-19 10:40:00" }, { name: "DN-1", creation: "2026-11-19 09:30:00" }],
				"Sales Invoice": [{ name: "SI-1", creation: "2026-11-19 10:00:00" }],
				"Payment Entry": [],
				"Purchase Order": [],
				"Purchase Invoice": [],
			},
		}),
	);
	assert.deepEqual(timeline.map((entry) => entry.name), ["SO-1", "DN-1", "SI-1", "DN-2"]);
	assert.deepEqual(documentTimeline(order({ documents: { ...order().documents, "Delivery Note": [{ name: "DN-9" }] } }), "Delivery Note").map((e) => e.name), ["DN-9"]);
});

test("formatting and monograms", () => {
	assert.equal(formatAmount(1697.4), "1,697.40");
	assert.equal(initials("مؤسسة الحربي لقطع الغيار"), "حل");
	assert.equal(initials("Faisal Al-Otaibi"), "FA");
});

test("customer quick entry layout and depends_on", () => {
	const field = (fieldname: string, fieldtype = "Data", label = fieldname) => ({
		fieldname,
		fieldtype,
		label: { en: label, ar: label },
		reqd: 0 as const,
		options: null,
		default: null,
		depends_on: null,
	});
	const sections = formLayout([
		field("customer_name"),
		field("customer_type", "Select"),
		field("", "Section Break", "Primary Contact Details"),
		field("first_name"),
		field("", "Column Break", ""),
		field("mobile_no"),
		field("", "Section Break", "Empty"),
	]);
	assert.equal(sections.length, 2);
	assert.equal(sections[0].label, null);
	assert.deepEqual(sections[0].columns.map((c) => c.map((f) => f.fieldname)), [["customer_name", "customer_type"]]);
	assert.equal(sections[1].label?.en, "Primary Contact Details");
	assert.deepEqual(sections[1].columns.map((c) => c.map((f) => f.fieldname)), [["first_name"], ["mobile_no"]]);

	const company = "eval:doc.customer_type=='Company' || doc.supplier_type=='Company'";
	assert.equal(isShown(company, { customer_type: "Company" }), true);
	assert.equal(isShown(company, { customer_type: "Individual" }), false);
	assert.equal(isShown("eval:doc.a && !doc.b", { a: 1, b: "" }), true);
	assert.equal(isShown("eval:doc.a != 'x'", { a: "x" }), false);
	assert.equal(isShown("is_frozen", { is_frozen: 0 }), false);
	assert.equal(isShown("eval:frappe.user.has_role('X')", {}), true);
	assert.equal(isShown(null, {}), true);
});

test("minimum rate and cash customers", () => {
	assert.equal(isBelowMinimum({ rate: 300, min_rate: 330 }), true);
	assert.equal(isBelowMinimum({ rate: 400, net_rate: 320, min_rate: 330 }), true);
	assert.equal(isBelowMinimum({ rate: 330, min_rate: 330 }), false);
	assert.equal(isBelowMinimum({ rate: 10, min_rate: 0 }), false);
	assert.equal(isBelowMinimum(null), false);

	const cash = { cashOnly: true, newItems: true, total: 1000, paidNow: 600, usableCredit: 100 };
	assert.equal(cashShortfall(cash), 300);
	assert.equal(cashShortfall({ ...cash, paidNow: 900 }), 0);
	assert.equal(cashShortfall({ ...cash, cashOnly: false }), 0);
	assert.equal(cashShortfall({ ...cash, newItems: false }), 0);
});

test("supplier lines keep their supplier when an order is edited", () => {
	const lines = toSaleLines([line({ drop_ship: true, supplier: "SUP-1", so_detail: "r1" }), line({ supplier: "ignored" })]);
	assert.equal(lines[0].supplier, "SUP-1");
	assert.equal(lines[1].supplier, null);
});

test("national address: required for company customers only", () => {
	const field = (fieldname: string, mandatory: string | null = "eval:doc.customer_type=='Company'") => ({
		fieldname,
		fieldtype: "Data",
		label: { en: fieldname, ar: fieldname },
		reqd: 0 as const,
		options: null,
		default: null,
		depends_on: null,
		mandatory_depends_on: mandatory,
	});
	const fields = [field("custom_street"), field("custom_additional_number", null)];
	assert.equal(isRequired(fields[0], { customer_type: "Company" }), true);
	assert.equal(isRequired(fields[0], { customer_type: "Individual" }), false);
	assert.equal(isRequired(field("x", "eval:frappe.boot.something"), {}), false, "unreadable rule: not required");
	assert.equal(collectValues(fields, { customer_type: "Company", custom_street: "", custom_additional_number: "" }).valid, false);
	assert.equal(collectValues(fields, { customer_type: "Individual", custom_street: "", custom_additional_number: "" }).valid, true);
	assert.equal(isShown("eval:frappe.boot.something", {}), true, "unreadable visibility rule: shown");
	const notIndividual = "eval:doc.customer_type!='Individual'";
	assert.equal(isShown(notIndividual, { customer_type: "Individual" }), false, "an individual: address line only");
	assert.equal(isShown(notIndividual, { customer_type: "Company" }), true);
	assert.equal(isShown(notIndividual, {}), true, "suppliers have no customer type: national address shown");
});

test("print: ZATCA PDF for invoices with a ksa_compliance record, else the print view", () => {
	const formats = { "Sales Invoice": "KSA Invoice" };
	const method = "ksa_compliance.ksa_compliance.doctype.sales_invoice_additional_fields.sales_invoice_additional_fields.download_zatca_pdf";
	const zatca = printTarget({ doctype: "Sales Invoice", name: "SI-1", zatca_id: "SIAF-9" }, formats, "ar", method);
	assert.equal(zatca.download, true);
	assert.equal(zatca.url, `/api/method/${method}?id=SIAF-9&print_format=KSA+Invoice&lang=ar`);
	const plain = printTarget({ doctype: "Sales Invoice", name: "SI-2", zatca_id: null }, formats, "en", method);
	assert.equal(plain.download, false);
	assert.ok(plain.url.startsWith("/printview?doctype=Sales+Invoice&name=SI-2&format=KSA+Invoice"));
	assert.equal(printTarget({ doctype: "Sales Invoice", name: "SI-3", zatca_id: "SIAF-1" }, formats, "en", null).download, false, "app not installed");
	assert.equal(printTarget({ doctype: "Delivery Note", name: "DN-1", zatca_id: "X" }, {}, "en", method).download, false);
});
