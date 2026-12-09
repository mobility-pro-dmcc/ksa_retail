import type { LinkedDoctype, LinkedDocument, OrderDetail } from "../types";

export interface TimelineEntry extends LinkedDocument {
	doctype: LinkedDoctype;
}

export const LINKED_DOCTYPES: readonly LinkedDoctype[] = [
	"Quotation",
	"Sales Order",
	"Delivery Note",
	"Sales Invoice",
	"Payment Entry",
	"Purchase Order",
	"Purchase Receipt",
	"Purchase Invoice",
];

/** Every document of an order, oldest first. */
export function documentTimeline(order: OrderDetail, only?: LinkedDoctype): TimelineEntry[] {
	return LINKED_DOCTYPES.filter((doctype) => !only || doctype === only)
		.flatMap((doctype) => (order.documents[doctype] ?? []).map((doc) => ({ ...doc, doctype })))
		.sort((a, b) => String(a.creation ?? "").localeCompare(String(b.creation ?? "")));
}

export function deskUrl(base: string, doctype: string, name: string): string {
	return `${base}/${doctype.toLowerCase().replace(/ /g, "-")}/${encodeURIComponent(name)}`;
}

export function printUrl(doctype: string, name: string, format: string, lang: string): string {
	const query = new URLSearchParams({ doctype, name, format, trigger_print: "1", _lang: lang });
	return `/printview?${query.toString()}`;
}

export function creationLabel(entry: LinkedDocument): string {
	return entry.creation ? String(entry.creation).slice(0, 16).replace("T", " ") : entry.posting_date ?? "";
}

/** Where Print goes: a Sales Invoice with a ZATCA record downloads its ZATCA PDF
 * (ksa_compliance), anything else opens the normal print view. */
export function printTarget(
	entry: { doctype: string; name: string; zatca_id?: string | null },
	formats: Partial<Record<string, string>>,
	lang: string,
	zatcaMethod: string | null,
): { url: string; download: boolean } {
	const format = formats[entry.doctype] || "Standard";
	if (zatcaMethod && entry.zatca_id && entry.doctype === "Sales Invoice") {
		const query = new URLSearchParams({ id: entry.zatca_id, print_format: format, lang });
		return { url: `/api/method/${zatcaMethod}?${query.toString()}`, download: true };
	}
	return { url: printUrl(entry.doctype, entry.name, format, lang), download: false };
}

/** A PDF file of the document: the ZATCA PDF (ksa_compliance) for a Sales Invoice with a
 * ZATCA record, otherwise Frappe's PDF of the print format. */
export function pdfUrl(
	entry: { doctype: string; name: string; zatca_id?: string | null },
	formats: Partial<Record<string, string>>,
	lang: string,
	zatcaMethod: string | null,
): string {
	const target = printTarget(entry, formats, lang, zatcaMethod);
	if (target.download) return target.url;
	const query = new URLSearchParams({ doctype: entry.doctype, name: entry.name, format: formats[entry.doctype] || "Standard", language: lang });
	return `/api/method/frappe.utils.print_format.download_pdf?${query.toString()}`;
}
