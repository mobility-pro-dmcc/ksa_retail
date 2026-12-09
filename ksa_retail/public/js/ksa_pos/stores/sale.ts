/**
 * The sale being built in the checkout: cart, discount, payments, live quote, order
 * editing, and every write action. All write actions share one result handler, and
 * each carries a client reference so the server can drop duplicates (the reference
 * rotates only after a success, so a retry after a failure is deduplicated too).
 */
import { defineStore } from "pinia";
import { computed, ref } from "vue";
import { catalogApi, quotationApi, salesApi } from "../api/endpoints";
import { createLatest, debounce } from "../composables/latest";
import { downloadPdfs } from "../composables/printing";
import { addStockQuantity, clampQuantity, toSaleLines, type CartLine } from "../domain/cart";
import { amountDue, cashShortfall, isBelowMinimum, orderMoney, quoteMoney, submitIntent, type MoneyView, type SubmitIntent } from "../domain/checkout";
import { formatAmount, formatQuantity } from "../domain/money";
import { fillAmount, hasPayment, missingReference, nextMode, paymentTotal, toPaymentInputs, type PaymentRow } from "../domain/payments";
import { remainingQuantity } from "../domain/stock";
import { uid } from "../domain/text";
import { messages } from "../i18n/messages";
import type { CatalogItem, DimensionValues, DiscountInput, LineQuantities, OrderDetail, PaymentInput, SupplierPurchase, Totals, TransactionResult } from "../types";
import { useCatalogStore } from "./catalog";
import { useCustomerStore } from "./customer";
import { useOrdersStore } from "./orders";
import { useQuotationsStore } from "./quotations";
import { useSessionStore } from "./session";
import { useUiStore } from "./ui";

const QUOTE_DELAY_MS = 300;

export type Busy = null | "submit" | "deliver" | "invoice" | "dialog";

export interface DiscountState {
	kind: "pct" | "amount";
	value: number;
}

export const useSaleStore = defineStore("sale", () => {
	const session = useSessionStore();
	const lines = ref<CartLine[]>([]);
	const discount = ref<DiscountState>({ kind: "pct", value: 0 });
	const payments = ref<PaymentRow[]>([]);
	const quote = ref<Totals | null>(null);
	const quoting = ref(false);
	/** name of the order being edited, if any */
	const editing = ref<string | null>(null);
	const clientRef = ref(uid());
	const busy = ref<Busy>(null);
	const quoteRequest = createLatest();
	/** what the cart becomes for a customer: a sale or a quotation (a lead: always a quotation) */
	const kind = ref<"sale" | "quotation">("sale");
	/** valid till of a new quotation ("" = the default number of days) */
	const validTill = ref("");

	const orders = useOrdersStore();
	const quotations = useQuotationsStore();
	const text = computed(() => messages[session.lang]);
	const viewingOrder = computed(() => Boolean(orders.active) && !editing.value);
	const viewingQuotation = computed(() => Boolean(quotations.active) && !orders.active && !editing.value);
	/** the cart makes a quotation */
	const quoting_mode = computed(
		() =>
			session.boot.pos_settings.quotations &&
			!viewingQuotation.value &&
			!viewingOrder.value &&
			!editing.value &&
			(Boolean(useCustomerStore().lead) || kind.value === "quotation"),
	);
	const editingOrder = computed<OrderDetail | null>(() => (editing.value ? orders.active : null));
	const paidNow = computed(() => (editing.value || quoting_mode.value ? 0 : paymentTotal(payments.value)));
	const intent = computed<SubmitIntent>(() => {
		if (viewingQuotation.value) return quotations.active?.can_order ? "from_quote" : "none";
		if (quoting_mode.value) return lines.value.length ? "quote" : "none";
		return submitIntent({ editing: Boolean(editing.value), viewingOrder: viewingOrder.value, hasItems: lines.value.length > 0, hasPayment: hasPayment(payments.value) });
	});
	const money = computed<MoneyView | null>(() => {
		if (viewingOrder.value && orders.active) return orderMoney(orders.active, paidNow.value);
		if (viewingQuotation.value && quotations.active) return quoteMoney(quotations.active.totals, paidNow.value, null);
		return quote.value ? quoteMoney(quote.value, paidNow.value, editingOrder.value) : null;
	});
	const hasSupplierLines = computed(() => lines.value.some((line) => line.drop_ship));
	/** lines the server will refuse: net rate below valuation + margin */
	const belowMinimum = computed(() => (quote.value ? quote.value.lines.filter((line) => isBelowMinimum(line)).map((line) => line.item_code) : []));
	/** a cash customer's new order must be paid in full (this payment + their free credit) */
	const cashShort = computed(() => {
		const customer = useCustomerStore().selected;
		const newItems = intent.value === "items" || intent.value === "both" || intent.value === "from_quote";
		const totals = intent.value === "from_quote" ? quotations.active?.totals ?? null : quote.value;
		if (!customer || !totals) return 0;
		return cashShortfall({
			cashOnly: Boolean(customer.cash_only),
			newItems,
			total: totals.rounded_total || totals.grand_total,
			paidNow: paidNow.value,
			usableCredit: customer.usable_credit ?? 0,
		});
	});

	// ------------------------------------------------------------------ payments
	function resetPayments(): void {
		const mode = session.defaultMode;
		payments.value = mode ? [{ id: uid(), mode, amount: 0, reference: "" }] : [];
	}

	function addPaymentRow(): void {
		const mode = nextMode(payments.value, session.paymentModes);
		if (mode) payments.value = [...payments.value, { id: uid(), mode, amount: 0, reference: "" }];
	}

	function updatePayment(id: string, patch: Partial<Omit<PaymentRow, "id">>): void {
		payments.value = payments.value.map((row) => (row.id === id ? { ...row, ...patch } : row));
	}

	function removePaymentRow(id: string): void {
		payments.value = payments.value.filter((row) => row.id !== id);
	}

	function fillRemaining(): void {
		const last = payments.value[payments.value.length - 1];
		if (!last) return;
		const due = amountDue(viewingOrder.value ? orders.active : null, quote.value);
		updatePayment(last.id, { amount: fillAmount(payments.value, last.id, due) });
	}

	// ------------------------------------------------------------------ cart
	function remaining(item: CatalogItem | undefined, itemCode: string, dims: DimensionValues, exceptLineKey?: string): number {
		return remainingQuantity({
			item,
			itemCode,
			dims,
			fields: session.dimensionFields,
			lines: lines.value,
			editingOrder: editingOrder.value,
			exceptLineKey,
		});
	}

	/** Adding products while an order is open (not being edited) starts a new sale. */
	/** `keepQuotation`: the open quotation stays (its lead just became the customer). */
	function leaveOrder(keepQuotation = false): void {
		if (viewingOrder.value) {
			orders.close();
			resetPayments();
		}
		if (viewingQuotation.value && !keepQuotation) {
			quotations.close();
			resetPayments();
		}
	}

	function setKind(next: "sale" | "quotation"): void {
		kind.value = next;
		requestQuote();
	}

	function addStock(item: CatalogItem, dims: DimensionValues, requested: number): void {
		// a sale and an open quotation both hold stock: never more than is available
		const left = remaining(item, item.item_code, dims);
		const qty = Math.min(Math.floor(requested), left);
		if (requested > left) useUiStore().notify(text.value.maxAvailable(formatQuantity(Math.max(left, 0))), "error");
		if (qty < 1) return;
		leaveOrder();
		const line: CartLine = {
			key: uid(),
			item_code: item.item_code,
			item_name: item.item_name,
			dims: { ...dims },
			qty,
			rate: null,
			price: item.rate,
			drop_ship: false,
			so_detail: null,
		};
		lines.value = addStockQuantity(lines.value, line, session.dimensionFields, Boolean(editing.value));
		requestQuote();
	}

	async function addFromSupplier(item: CatalogItem): Promise<void> {
		leaveOrder();
		const catalog = useCatalogStore();
		const dims: DimensionValues = {};
		for (const field of session.dimensionFields) dims[field] = (await catalog.valuesFor(field))[0] ?? "";
		lines.value = [
			...lines.value,
			{ key: uid(), item_code: item.item_code, item_name: item.item_name, dims, qty: 1, rate: null, price: item.rate, drop_ship: true, so_detail: null },
		];
		requestQuote();
	}

	function setQuantity(key: string, requested: number): void {
		const line = lines.value.find((l) => l.key === key);
		if (!line) return;
		const maximum = line.drop_ship
			? Number.POSITIVE_INFINITY
			: remaining(useCatalogStore().item(line.item_code), line.item_code, line.dims, key);
		if (requested > maximum) useUiStore().notify(text.value.maxAvailable(formatQuantity(maximum)), "error");
		const qty = clampQuantity(requested, maximum);
		lines.value = lines.value.map((l) => (l.key === key ? { ...l, qty } : l));
		requestQuote();
	}

	function setRate(key: string, rate: number | null): void {
		lines.value = lines.value.map((l) => (l.key === key ? { ...l, rate: rate === null ? null : Math.max(0, rate) } : l));
		requestQuote();
	}

	function setLineDimension(key: string, field: string, value: string): void {
		lines.value = lines.value.map((l) => (l.key === key ? { ...l, dims: { ...l.dims, [field]: value } } : l));
	}

	function removeLine(key: string): void {
		lines.value = lines.value.filter((l) => l.key !== key);
		requestQuote();
	}

	function setDiscount(next: Partial<DiscountState>): void {
		discount.value = { ...discount.value, ...next };
		requestQuote();
	}

	// ------------------------------------------------------------------ quote
	function discountInput(): DiscountInput | null {
		if (editing.value || !(discount.value.value > 0)) return null;
		return { type: discount.value.kind, value: discount.value.value };
	}

	async function refreshQuote(): Promise<void> {
		if (!lines.value.length || viewingOrder.value || viewingQuotation.value) {
			quoteRequest.cancel();
			quote.value = null;
			quoting.value = false;
			return;
		}
		quoting.value = true;
		try {
			const customer = useCustomerStore().selected?.name ?? null;
			const outcome = await quoteRequest.run((signal) => catalogApi.quote(customer, toSaleLines(lines.value), discountInput(), { signal }));
			if (outcome.superseded) return;
			quote.value = outcome.value;
		} catch (error) {
			quote.value = null;
			useUiStore().reportError(error);
		}
		quoting.value = false;
	}
	const quoteSoon = debounce(() => void refreshQuote(), QUOTE_DELAY_MS);

	function requestQuote(): void {
		quoting.value = lines.value.length > 0;
		quoteSoon();
	}

	// ------------------------------------------------------------------ editing
	function startEdit(order: OrderDetail): void {
		editing.value = order.name;
		lines.value = order.lines.map((line) => ({
			key: uid(),
			item_code: line.item_code,
			item_name: line.item_name,
			dims: { ...line.dims },
			qty: line.qty,
			rate: line.rate,
			price: line.rate,
			drop_ship: Boolean(line.drop_ship || line.from_supplier),
			so_detail: line.so_detail,
			supplier: line.supplier,
		}));
		useUiStore().tab = "products";
		void useCatalogStore().prefetch();
		requestQuote();
	}

	function cancelEdit(): void {
		const name = editing.value;
		reset();
		if (name) void orders.open(name);
	}

	function reset(): void {
		quoteSoon.cancel();
		quoteRequest.cancel();
		lines.value = [];
		discount.value = { kind: "pct", value: 0 };
		quote.value = null;
		quoting.value = false;
		editing.value = null;
		validTill.value = "";
		clientRef.value = uid();
		resetPayments();
	}

	// ------------------------------------------------------------------ write actions
	function paymentInputs(): PaymentInput[] | null {
		const missing = missingReference(payments.value, session.paymentModes);
		if (missing) {
			useUiStore().notify(text.value.referenceRequired(missing.mode), "error");
			return null;
		}
		return editing.value ? [] : toPaymentInputs(payments.value);
	}

	async function run(kind: Exclude<Busy, null>, action: () => Promise<TransactionResult>): Promise<boolean> {
		if (busy.value) return false;
		busy.value = kind;
		try {
			applyResult(await action());
			return true;
		} catch (error) {
			useUiStore().reportError(error);
			return false;
		} finally {
			busy.value = null;
		}
	}

	function applyResult(result: TransactionResult): void {
		const ui = useUiStore();
		useCustomerStore().setSummary(result.customer);
		const staysOnProducts = ui.tab === "products" && !result.order;
		reset();
		orders.setActive(result.order);
		ui.tab = staysOnProducts ? "products" : "orders";
		void orders.load();
		if (useCatalogStore().items) void useCatalogStore().search();

		const details = result.documents.map((doc) =>
			doc.action === "cancelled" ? `${doc.name} · ${text.value.cancelled}` : doc.action === "draft" ? `${doc.name} · ${text.value.draftToFinish}` : doc.name,
		);
		const linked = result.credit_links.reduce((total, link) => total + link.amount, 0);
		if (linked > 0.005) details.push(text.value.creditLinked(formatAmount(linked)));
		ui.notify(text.value.done, "success", details);

		// KSA POS Settings: the new invoices' PDFs (ZATCA when available) download at once
		const newInvoices = result.documents.filter((doc) => doc.doctype === "Sales Invoice" && doc.action === "created");
		if (newInvoices.length && session.boot.pos_settings.download_invoice_pdf) {
			const known = result.order?.documents["Sales Invoice"] ?? [];
			downloadPdfs(newInvoices.map((doc) => ({ doctype: "Sales Invoice", name: doc.name, zatca_id: known.find((i) => i.name === doc.name)?.zatca_id ?? null })));
		}
		// KSA POS Settings: once an invoice is made, the next sale starts without a customer
		const invoiced = newInvoices.length > 0;
		if (invoiced && session.boot.pos_settings.clear_customer_after_invoice) {
			useCustomerStore().clear();
			ui.tab = "products";
		}
	}

	function customerName(): string | null {
		const customer = useCustomerStore().selected;
		if (!customer) useUiStore().notify(text.value.chooseCustomerTitle, "error");
		return customer?.name ?? null;
	}

	/** Main button. Supplier-delivered lines first need the supplier (dialog). */
	async function submit(): Promise<void> {
		if (intent.value === "none") return;
		if (intent.value === "quote") {
			if (!blockedByRules()) await createQuotation();
			return;
		}
		if (intent.value === "from_quote") {
			await orderFromQuotation();
			return;
		}
		if ((intent.value === "items" || intent.value === "both") && hasSupplierLines.value) {
			useUiStore().openDialog({ kind: "supplier", deliver: false });
			return;
		}
		if ((intent.value === "items" || intent.value === "both" || intent.value === "save") && blockedByRules()) return;
		if (intent.value === "save") {
			const order = editing.value;
			if (!order) return;
			await run("submit", () => salesApi.updateOrder({ client_ref: clientRef.value, sales_order: order, lines: toSaleLines(lines.value) }));
			return;
		}
		if (intent.value === "pay") {
			const customer = customerName();
			const paid = paymentInputs();
			if (!customer || !paid) return;
			await run("submit", () => salesApi.pay({ client_ref: clientRef.value, customer, sales_order: orders.active?.name ?? null, payments: paid }));
			return;
		}
		await createSale(false, null);
	}

	/** A submitted quotation from the cart, for the selected lead or customer. */
	async function createQuotation(): Promise<boolean> {
		const party = quotations.party();
		if (!party || busy.value) return false;
		const ui = useUiStore();
		busy.value = "submit";
		try {
			const created = await quotationApi.create({
				client_ref: clientRef.value,
				party_type: party.type,
				party: party.name,
				lines: toSaleLines(lines.value),
				discount: discountInput(),
				valid_till: validTill.value || null,
			});
			reset();
			quotations.setActive(created);
			ui.tab = "quotations";
			void quotations.load();
			ui.notify(text.value.quotationSaved, "success", [created.name]);
			return true;
		} catch (error) {
			ui.reportError(error);
			return false;
		} finally {
			busy.value = null;
		}
	}

	/** Sales Order from the open quotation. A lead's quotation needs its customer: the
	 * customer form opens and sends `newCustomer`, created with the order in one go (an
	 * error saves neither). */
	async function orderFromQuotation(newCustomer?: Record<string, string | number>): Promise<boolean> {
		const quotation = quotations.active;
		if (!quotation) return false;
		if (!quotation.customer && !newCustomer) {
			useUiStore().openDialog({ kind: "register", lead: quotation.party, orderQuotation: true });
			return false;
		}
		if (blockedByRules()) return false;
		const paid = paymentInputs();
		if (!paid) return false;
		const customerStore = useCustomerStore();
		return run("submit", async () => {
			const result = await quotationApi.makeSalesOrder({
				client_ref: clientRef.value,
				quotation: quotation.name,
				payments: paid,
				customer: quotation.customer ? null : newCustomer ?? null,
			});
			if (customerStore.lead || customerStore.selected?.name !== result.customer.name) {
				await customerStore.select(result.customer.name, result.customer);
			}
			quotations.close();
			return result;
		});
	}

	/** Stops early with the reason the server would give (it checks both again). */
	function blockedByRules(): boolean {
		if (belowMinimum.value.length) {
			useUiStore().notify(text.value.belowMinimumTitle, "error", belowMinimum.value);
			return true;
		}
		if (cashShort.value > 0) {
			useUiStore().notify(text.value.cashOnlyShort(formatAmount(cashShort.value)), "error");
			return true;
		}
		return false;
	}

	async function createSale(deliver: boolean, dropShip: SupplierPurchase | null): Promise<boolean> {
		if (blockedByRules()) return false;
		const customer = customerName();
		const paid = paymentInputs();
		if (!customer || !paid) return false;
		return run(deliver ? "deliver" : "submit", () =>
			salesApi.createSale({
				client_ref: clientRef.value,
				customer,
				lines: toSaleLines(lines.value),
				discount: discountInput(),
				payments: paid,
				deliver: deliver ? 1 : 0,
				drop_ship: dropShip,
			}),
		);
	}

	/** Deliver on a new sale: supplier lines are bought first (supplier dialog). */
	function deliverNewSale(): void {
		if (hasSupplierLines.value) {
			useUiStore().openDialog({ kind: "supplier", deliver: true });
			return;
		}
		void createSale(true, null);
	}

	async function deliverOrder(quantities: LineQuantities | null, billNo: string | null): Promise<boolean> {
		const order = orders.active;
		const paid = paymentInputs();
		if (!order || !paid) return false;
		return run("deliver", () =>
			salesApi.deliver({ client_ref: clientRef.value, sales_order: order.name, quantities, bill_no: billNo, payments: paid }),
		);
	}

	async function invoiceOrder(quantities: LineQuantities | null): Promise<boolean> {
		const order = orders.active;
		const paid = paymentInputs();
		if (!order || !paid) return false;
		return run("invoice", () => salesApi.invoice({ client_ref: clientRef.value, sales_order: order.name, quantities, payments: paid }));
	}

	async function returnItems(quantities: LineQuantities, refunds: PaymentInput[]): Promise<boolean> {
		const order = orders.active;
		if (!order) return false;
		return run("dialog", () => salesApi.returnItems({ client_ref: clientRef.value, sales_order: order.name, quantities, refunds }));
	}

	async function billSupplier(billNo: string | null): Promise<boolean> {
		const order = orders.active;
		if (!order) return false;
		return run("dialog", () => salesApi.billSupplier({ client_ref: clientRef.value, sales_order: order.name, bill_no: billNo }));
	}

	return {
		lines,
		discount,
		payments,
		quote,
		quoting,
		editing,
		clientRef,
		busy,
		viewingOrder,
		editingOrder,
		paidNow,
		intent,
		money,
		hasSupplierLines,
		kind,
		validTill,
		viewingQuotation,
		quotingMode: quoting_mode,
		setKind,
		createQuotation,
		orderFromQuotation,
		belowMinimum,
		cashShort,
		resetPayments,
		addPaymentRow,
		updatePayment,
		removePaymentRow,
		fillRemaining,
		remaining,
		leaveOrder,
		addStock,
		addFromSupplier,
		setQuantity,
		setRate,
		setLineDimension,
		removeLine,
		setDiscount,
		requestQuote,
		startEdit,
		cancelEdit,
		reset,
		submit,
		createSale,
		deliverNewSale,
		deliverOrder,
		invoiceOrder,
		returnItems,
		billSupplier,
	};
});
