/** Contracts shared with the server (ksa_retail.pos.api.*). */

export type Lang = "en" | "ar";
export type Theme = "light" | "dark" | null;
export type StageState = "done" | "part" | "pending";
export type DimensionValues = Record<string, string | null | undefined>;

export interface PaymentMode {
	name: string;
	type: string | null;
	account: string;
	requires_reference: boolean;
	is_default: boolean;
}

export interface DimensionInfo {
	fieldname: string;
	label: string;
	label_ar: string;
	doctype: string;
	required: boolean;
}

export type PermissionDoctype =
	| "Customer"
	| "Sales Order"
	| "Delivery Note"
	| "Sales Invoice"
	| "Payment Entry"
	| "Purchase Order"
	| "Purchase Receipt"
	| "Purchase Invoice"
	| "Quotation"
	| "Supplier"
	| "Item"
	| "Brand"
	| "Lead";

export type LinkedDoctype = Exclude<PermissionDoctype, "Customer" | "Supplier" | "Item" | "Brand" | "Lead">;

export interface Boot {
	settings: {
		company: string;
		currency: string;
		warehouse: string | null;
		/** warehouses this user may sell from (their permissions) */
		warehouses: string[];
		price_list: string | null;
		payment_modes: PaymentMode[];
	};
	logo: string | null;
	dimensions: DimensionInfo[];
	user: { name: string; full_name: string | null; image: string | null; initials: string };
	prefs: { mode_of_payment: string | null; lang: string | null; theme: string | null };
	desk_url: string;
	bill_no_required: boolean;
	/** ksa_compliance's ZATCA PDF method, when the app is installed */
	zatca_pdf_method: string | null;
	print_formats: Record<LinkedDoctype, string>;
	perms: Record<PermissionDoctype, { create: boolean; submit: boolean }>;
	today: string;
	/** default validity of a new quotation */
	quotation_valid_days: number;
	/** KSA POS Settings */
	pos_settings: { automatic: boolean; quotations: boolean; clear_customer_after_invoice: boolean; download_invoice_pdf: boolean; below_minimum_role: string | null };
	can_edit_pos_settings: boolean;
	/** KSA POS Settings role: the minimum rate warns but does not stop this user */
	can_sell_below_minimum: boolean;
	csrf_token: string;
}

export interface CustomerHit {
	name: string;
	customer_name: string;
	mobile_no: string | null;
	territory: string | null;
	customer_group: string | null;
	image: string | null;
}

export interface CustomerSummary extends CustomerHit {
	has_address: boolean;
	/** positive: the customer owes us */
	balance: number;
	open_invoices: number;
	/** unused money: free payments + credit notes not yet refunded or applied */
	advance: number;
	/** payment terms due on the invoice date: a new order must be paid in full */
	cash_only: boolean;
	/** credit left for a new order once open invoices are settled from it */
	usable_credit: number;
}

export interface FormField {
	fieldname: string;
	fieldtype: string;
	label: { en: string; ar: string };
	reqd: 0 | 1;
	options: string | null;
	default: string | null;
	depends_on: string | null;
	/** required only when this expression holds (e.g. company customers) */
	mandatory_depends_on?: string | null;
	choices?: string[];
}

export interface StockBucket {
	dims: DimensionValues;
	on_hand: number;
	reserved: number;
	available: number;
}

export interface CatalogItem {
	item_code: string;
	item_name: string;
	brand: string | null;
	image: string | null;
	stock_uom: string;
	is_stock_item: 0 | 1;
	item_group: string;
	rate: number;
	/** valuation rate + minimum margin, per stock UOM; 0 when the item has no valuation yet */
	min_rate: number;
	/** the Brand's minimum margin: an amount per stock unit */
	min_margin: number;
	/** per stock UOM (0: no valuation yet) */
	valuation_rate: number;
	/** the Brand's margin is a percentage of the valuation rate (null: a fixed amount) */
	min_margin_percent: number | null;
	specs: { label: string; value: string }[];
	stock: StockBucket[];
}

export interface ItemSearchResult {
	items: CatalogItem[];
	brands: string[] | null;
}

export interface OrderStatus {
	payment: StageState;
	payment_pct: number;
	invoice: StageState;
	invoice_pct: number;
	delivery: StageState;
	delivery_pct: number;
}

export interface OrderCard {
	name: string;
	date: string;
	status_label: string;
	total: number;
	paid: number;
	outstanding: number;
	refund_due: number;
	status: OrderStatus;
	drop_ship: boolean;
	item_count: number;
	items: { item_code: string; item_name: string; qty: number; dims: string[] }[];
	/** invoice / delivery note numbers (returns left out) */
	invoices: string[];
	deliveries: string[];
}

export interface OrderLine {
	so_detail: string;
	item_code: string;
	item_name: string;
	qty: number;
	rate: number;
	amount: number;
	delivered_qty: number;
	billed_qty: number;
	returned: number;
	pending_delivery: number;
	pending_billing: number;
	returnable: number;
	/** legacy: delivered by the supplier straight to the customer (drop-ship) */
	drop_ship: 0 | 1;
	/** bought from the supplier with a Purchase Invoice, delivered from our stock */
	from_supplier: 0 | 1;
	supplier: string | null;
	dims: DimensionValues;
}

export interface Totals {
	subtotal: number;
	discount: number;
	net_total: number;
	taxes: { description: string; amount: number }[];
	total_taxes: number;
	grand_total: number;
	rounded_total: number;
	lines: { item_code: string; rate: number; net_rate?: number; amount: number; price_list_rate: number; min_rate?: number }[];
}

export interface LinkedDocument {
	name: string;
	creation?: string;
	posting_date?: string;
	is_return?: 0 | 1;
	status?: string;
	bill_no?: string;
	/** Sales Invoice with a ksa_compliance record: printed as its ZATCA PDF */
	zatca_id?: string | null;
}

export interface OrderDetail {
	name: string;
	customer: string;
	customer_name: string;
	date: string;
	status_label: string;
	lines: OrderLine[];
	totals: Totals;
	total: number;
	gross_total: number;
	returns_value: number;
	paid: number;
	outstanding: number;
	refund_due: number;
	credit: number;
	status: OrderStatus;
	can_deliver: boolean;
	can_invoice: boolean;
	can_return: boolean;
	drop_ship: boolean;
	edit_block: string | null;
	supplier_unbilled: boolean;
	documents: Record<LinkedDoctype, LinkedDocument[]>;
}

export interface CreditLink {
	payment: string;
	payment_type: string;
	invoice: string;
	amount: number;
}

export interface TransactionResult {
	documents: { doctype: string; name: string; action: "created" | "cancelled" | "draft" }[];
	order: OrderDetail | null;
	customer: CustomerSummary;
	credit_links: CreditLink[];
}

/** Request shapes */
export interface SaleLineInput {
	item_code: string;
	qty: number;
	rate: number | null;
	dims: DimensionValues;
	drop_ship: boolean;
	so_detail?: string | null;
	supplier?: string | null;
}

export interface PaymentInput {
	mode_of_payment: string;
	amount: number;
	reference_no: string | null;
}

export interface DiscountInput {
	type: "pct" | "amount";
	value: number;
}

export type LineQuantities = Record<string, number>;

/** "Order from supplier": who sells us the goods, their invoice no. and purchase rates per item */
export interface SupplierPurchase {
	supplier: string;
	bill_no: string | null;
	rates: Record<string, number>;
	/** the supplier delivers into our warehouse: Purchase Receipt + Purchase Invoice without stock */
	supplier_delivers: boolean;
}

/** Sales and payments of a period (ksa_retail.pos.api.reports) */
export interface ReportPayment {
	name: string;
	date: string;
	customer: string;
	customer_name: string;
	payment_type: "Receive" | "Pay";
	mode_of_payment: string | null;
	amount: number;
	reference_no: string | null;
}

export interface SalesReport {
	from_date: string;
	to_date: string;
	company: string;
	currency: string;
	orders: { count: number; net_total: number; grand_total: number };
	invoices: { count: number; net_total: number; taxes: number; grand_total: number; outstanding: number };
	returns: { count: number; net_total: number; taxes: number; grand_total: number };
	net_sales: number;
	payments: {
		received: number;
		refunded: number;
		net: number;
		by_mode: { mode_of_payment: string; received: number; refunded: number; net: number }[];
	};
	rows: {
		orders: { name: string; date: string; customer_name: string; grand_total: number; status: string }[];
		invoices: { name: string; date: string; customer_name: string; is_return: 0 | 1; net_total: number; taxes: number; grand_total: number; outstanding_amount: number }[];
		payments: ReportPayment[];
	};
	truncated: boolean;
}

/** Leads and quotations (ksa_retail.pos.api.leads / quotations) */
export interface LeadSummary {
	name: string;
	lead_name: string | null;
	company_name: string | null;
	mobile_no: string | null;
	email_id: string | null;
	territory: string | null;
	status: string;
	/** the customer this lead became, if any */
	customer?: string | null;
}

export type PartyType = "Customer" | "Lead";

export interface QuotationCard {
	name: string;
	date: string;
	valid_till: string | null;
	status: string;
	total: number;
	item_count: number;
	items: { item_code: string; item_name: string; qty: number }[];
}

export interface QuotationDetail {
	name: string;
	party_type: PartyType;
	party: string;
	party_name: string;
	/** the customer the order goes to (for a lead: the customer it became) */
	customer: string | null;
	date: string;
	valid_till: string | null;
	status: string;
	docstatus: number;
	lines: { item_code: string; item_name: string; qty: number; rate: number; amount: number; dims: DimensionValues }[];
	totals: Totals;
	total: number;
	sales_orders: string[];
	can_order: boolean;
	can_lose: boolean;
}

/** A Sales Order / Sales Invoice / Delivery Note / Quotation found by its number */
export interface DocumentHit {
	doctype: "Sales Order" | "Sales Invoice" | "Delivery Note" | "Quotation";
	name: string;
	date: string;
	status: string | null;
	is_return: 0 | 1;
	party_type: PartyType;
	party: string;
	party_name: string;
	/** the order to open (an invoice / delivery note: its Sales Order) */
	sales_order: string | null;
	quotation: string | null;
}

/** ksa_compliance: where a Sales Invoice is with ZATCA */
export interface ZatcaStatus {
	state: "accepted" | "rejected" | "pending" | "none";
	status: string | null;
	zatca_id: string | null;
}
