/** Typed access to every POS endpoint. Nothing else in the app knows method paths. */
import { call, uploadFile, type CallOptions } from "./http";
import type {
	CatalogItem,
	CreditLink,
	CustomerHit,
	CustomerSummary,
	DocumentHit,
	ZatcaStatus,
	DiscountInput,
	FormField,
	LeadSummary,
	PartyType,
	QuotationCard,
	QuotationDetail,
	ItemSearchResult,
	LineQuantities,
	OrderCard,
	OrderDetail,
	PaymentInput,
	SaleLineInput,
	SalesReport,
	SupplierPurchase,
	Totals,
	TransactionResult,
} from "../types";

const ROOT = "ksa_retail.pos.api";

export const sessionApi = {
	setPreference: (key: "lang" | "theme" | "mode_of_payment" | "warehouse", value: string) =>
		call<boolean>(`${ROOT}.session.set_preference`, { key, value }),
};

export const customerApi = {
	search: (query: string, options?: CallOptions) =>
		call<CustomerHit[]>(`${ROOT}.customers.search_customers`, { query }, options),
	get: (customer: string, options?: CallOptions) =>
		call<CustomerSummary>(`${ROOT}.customers.get_customer`, { customer }, options),
	registrationForm: () => call<FormField[]>(`${ROOT}.customers.get_registration_form`),
	register: (values: Record<string, string | number>) =>
		call<CustomerSummary>(`${ROOT}.customers.register_customer`, { values }),
	applyCredit: (customer: string) =>
		call<{ links: CreditLink[]; customer: CustomerSummary }>(`${ROOT}.customers.apply_customer_credit`, { customer }),
};

export const catalogApi = {
	search: (params: { query: string; brand: string | null; start: number; page_length: number; in_stock?: 0 | 1 }, options?: CallOptions) =>
		call<ItemSearchResult>(`${ROOT}.catalog.search_items`, params, options),
	dimensionValues: (fieldname: string) => call<string[]>(`${ROOT}.catalog.get_dimension_values`, { fieldname }),
	suppliers: (query: string, options?: CallOptions) =>
		call<{ name: string; supplier_name: string }[]>(`${ROOT}.catalog.search_suppliers`, { query }, options),
	itemForm: () => call<FormField[]>(`${ROOT}.catalog.get_item_form`),
	brandForm: () => call<FormField[]>(`${ROOT}.catalog.get_brand_form`),
	createBrand: (values: Record<string, string | number>) => call<{ name: string }>(`${ROOT}.catalog.create_brand`, { values }),
	supplierForm: () => call<FormField[]>(`${ROOT}.catalog.get_supplier_form`),
	registerSupplier: (values: Record<string, string | number>) =>
		call<{ name: string; supplier_name: string }>(`${ROOT}.catalog.register_supplier`, { values }),
	createItem: (values: Record<string, string | number>) =>
		call<{ item_code: string; item_name: string }>(`${ROOT}.catalog.create_item`, { values }),
	purchaseRates: (itemCodes: string[], supplier: string | null, options?: CallOptions) =>
		call<Record<string, number>>(`${ROOT}.catalog.purchase_rates`, { item_codes: itemCodes, supplier }, options),
	quote: (customer: string | null, lines: SaleLineInput[], discount: DiscountInput | null, options?: CallOptions) =>
		call<Totals | null>(`${ROOT}.catalog.quote_sale`, { customer, lines, discount }, options),
};

export const orderApi = {
	list: (params: { customer: string; only_incomplete: 0 | 1; start: number; page_length: number }, options?: CallOptions) =>
		call<OrderCard[]>(`${ROOT}.orders.list_orders`, params, options),
	get: (salesOrder: string, options?: CallOptions) =>
		call<OrderDetail>(`${ROOT}.orders.get_order`, { sales_order: salesOrder }, options),
};

export const salesApi = {
	createSale: (args: {
		client_ref: string;
		customer: string;
		lines: SaleLineInput[];
		discount: DiscountInput | null;
		payments: PaymentInput[];
		deliver: 0 | 1;
		drop_ship: SupplierPurchase | null;
	}) => call<TransactionResult>(`${ROOT}.sales.create_sale`, args),
	deliver: (args: {
		client_ref: string;
		sales_order: string;
		quantities: LineQuantities | null;
		bill_no: string | null;
		payments: PaymentInput[];
	}) => call<TransactionResult>(`${ROOT}.sales.deliver_order`, args),
	invoice: (args: { client_ref: string; sales_order: string; quantities: LineQuantities | null; payments: PaymentInput[] }) =>
		call<TransactionResult>(`${ROOT}.sales.invoice_order`, args),
	pay: (args: { client_ref: string; customer: string; sales_order: string | null; payments: PaymentInput[] }) =>
		call<TransactionResult>(`${ROOT}.sales.register_payment`, args),
	updateOrder: (args: { client_ref: string; sales_order: string; lines: SaleLineInput[] }) =>
		call<TransactionResult>(`${ROOT}.sales.update_order`, args),
	returnItems: (args: { client_ref: string; sales_order: string; quantities: LineQuantities; refunds: PaymentInput[] }) =>
		call<TransactionResult>(`${ROOT}.sales.return_items`, args),
	billSupplier: (args: { client_ref: string; sales_order: string; bill_no: string | null }) =>
		call<TransactionResult>(`${ROOT}.sales.bill_supplier`, args),
};

export type { CatalogItem };

export const reportsApi = {
	salesAndPayments: (args: { from_date: string; to_date: string; mine: 0 | 1 }, options?: CallOptions) =>
		call<SalesReport>(`${ROOT}.reports.sales_and_payments`, args, options),
	/** a GET download: the browser sends the session cookie */
	exportUrl: (args: { from_date: string; to_date: string; mine: 0 | 1 }) =>
		`/api/method/${ROOT}.reports.export_sales_and_payments?${new URLSearchParams({
			from_date: args.from_date,
			to_date: args.to_date,
			mine: String(args.mine),
		}).toString()}`,
};

export const filesApi = {
	/** a private file attached to the document */
	attach: (file: File, doctype: string, docname: string) => uploadFile(file, { doctype, docname, is_private: "1" }),
};

export const leadApi = {
	search: (query: string, options?: CallOptions) => call<LeadSummary[]>(`${ROOT}.leads.search_leads`, { query }, options),
	get: (lead: string, options?: CallOptions) => call<LeadSummary>(`${ROOT}.leads.get_lead`, { lead }, options),
	registrationForm: () => call<FormField[]>(`${ROOT}.leads.get_lead_form`),
	register: (values: Record<string, string | number>) => call<LeadSummary>(`${ROOT}.leads.register_lead`, { values }),
	customerValues: (lead: string) => call<Record<string, string>>(`${ROOT}.leads.customer_values`, { lead }),
};

export const quotationApi = {
	create: (args: {
		client_ref: string;
		party_type: PartyType;
		party: string;
		lines: SaleLineInput[];
		discount: DiscountInput | null;
		valid_till: string | null;
	}) => call<QuotationDetail>(`${ROOT}.quotations.create_quotation`, args),
	list: (partyType: PartyType, party: string, options?: CallOptions) =>
		call<QuotationCard[]>(`${ROOT}.quotations.list_quotations`, { party_type: partyType, party }, options),
	get: (quotation: string, options?: CallOptions) => call<QuotationDetail>(`${ROOT}.quotations.get_quotation`, { quotation }, options),
	lostReasons: () => call<string[]>(`${ROOT}.quotations.lost_reasons`),
	markLost: (args: { client_ref: string; quotation: string; reason: string | null }) =>
		call<QuotationDetail>(`${ROOT}.quotations.mark_lost`, args),
	/** `customer`: a lead's new customer, created together with the order (an error saves neither) */
	makeSalesOrder: (args: { client_ref: string; quotation: string; payments: PaymentInput[]; customer?: Record<string, string | number> | null }) =>
		call<TransactionResult>(`${ROOT}.quotations.make_sales_order`, args),
};

export const documentApi = {
	search: (query: string, options?: CallOptions) => call<DocumentHit[]>(`${ROOT}.documents.search_documents`, { query }, options),
	zatcaStatuses: (invoices: string[]) => call<Record<string, ZatcaStatus>>(`${ROOT}.documents.zatca_statuses`, { invoices: JSON.stringify(invoices) }),
};
