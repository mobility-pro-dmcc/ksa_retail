/** What the checkout shows and what its main button does. */
import type { OrderDetail, Totals } from "../types";
import { MONEY_EPSILON, round2 } from "./money";

/** quote: the cart becomes a quotation; from_quote: the open quotation becomes a Sales Order */
export type SubmitIntent = "none" | "items" | "both" | "pay" | "save" | "quote" | "from_quote";

export function submitIntent(state: { editing: boolean; viewingOrder: boolean; hasItems: boolean; hasPayment: boolean }): SubmitIntent {
	if (state.editing) return "save";
	const newItems = !state.viewingOrder && state.hasItems;
	if (newItems && state.hasPayment) return "both";
	if (newItems) return "items";
	if (state.hasPayment) return "pay";
	return "none";
}

export type BalanceLabel = "remaining" | "credit" | "refund_due";

export interface MoneyView {
	gross: number;
	returns: number;
	net: number;
	paidBefore: number;
	paidNow: number;
	balance: number;
	balanceLabel: BalanceLabel;
}

function view(gross: number, returns: number, net: number, paidBefore: number, paidNow: number, refundDue: number): MoneyView {
	const balance = round2(net - paidBefore - paidNow);
	let balanceLabel: BalanceLabel = "remaining";
	if (balance < -MONEY_EPSILON) balanceLabel = refundDue > MONEY_EPSILON && paidNow < MONEY_EPSILON ? "refund_due" : "credit";
	return { gross, returns, net, paidBefore, paidNow, balance: Math.abs(balance), balanceLabel };
}

/** New sale (or an order being edited): ERPNext's quote is the authority. */
export function quoteMoney(totals: Totals, paidNow: number, editingOrder: OrderDetail | null): MoneyView {
	const grand = totals.rounded_total || totals.grand_total;
	const paidBefore = editingOrder ? editingOrder.paid + editingOrder.refund_due : 0;
	return view(grand, 0, grand, paidBefore, paidNow, editingOrder?.refund_due ?? 0);
}

/** An existing order: returns reduce the total; overpayment shows as refund due.
 * The server builds these from the invoices, so VAT added on an invoice is included. */
export function orderMoney(order: OrderDetail, paidNow: number): MoneyView {
	return view(order.gross_total, order.returns_value, order.total, order.paid + order.refund_due, paidNow, order.refund_due);
}

/** Amount still to collect, used by "Fill remaining". */
export function amountDue(order: OrderDetail | null, totals: Totals | null): number {
	if (order) return order.outstanding;
	return totals ? totals.rounded_total || totals.grand_total : 0;
}

/** Whether a quoted line sells below its minimum rate (valuation + margin). The server
 * compares the net rate: after the transaction discount, before VAT. */
export function isBelowMinimum(line: { rate: number; net_rate?: number; min_rate?: number } | null | undefined): boolean {
	if (!line || !line.min_rate) return false;
	return (line.net_rate ?? line.rate) < line.min_rate - MONEY_EPSILON;
}

/** What a cash customer (0 credit days) still has to pay before a new order can be saved. */
export function cashShortfall(state: { cashOnly: boolean; newItems: boolean; total: number; paidNow: number; usableCredit: number }): number {
	if (!state.cashOnly || !state.newItems) return 0;
	const short = round2(state.total - state.paidNow - state.usableCredit);
	return short > MONEY_EPSILON ? short : 0;
}
