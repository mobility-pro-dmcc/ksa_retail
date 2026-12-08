/** Quotation status → its label key and tone. */
export type QuotationTone = "open" | "done" | "lost" | "muted";

const STATUS: Record<string, { key: string; tone: QuotationTone }> = {
	Open: { key: "qsOpen", tone: "open" },
	Replied: { key: "qsReplied", tone: "open" },
	"Partially Ordered": { key: "qsPartiallyOrdered", tone: "open" },
	Ordered: { key: "qsOrdered", tone: "done" },
	Lost: { key: "qsLost", tone: "lost" },
	Expired: { key: "qsExpired", tone: "muted" },
	Draft: { key: "qsDraft", tone: "muted" },
	Cancelled: { key: "qsCancelled", tone: "muted" },
};

export function quotationStatus(status: string): { key: string; tone: QuotationTone } {
	return STATUS[status] ?? { key: "qsOpen", tone: "open" };
}

/** An ISO date `days` after `iso` (the quotation's default valid-till date). */
export function addDays(iso: string, days: number): string {
	const date = new Date(`${iso}T00:00:00Z`);
	date.setUTCDate(date.getUTCDate() + days);
	return date.toISOString().slice(0, 10);
}
