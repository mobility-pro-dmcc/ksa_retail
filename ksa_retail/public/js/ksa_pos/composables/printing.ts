/** Print a linked document: the ZATCA PDF downloads in place, the print view opens a tab. */
import { pdfUrl, printTarget, type TimelineEntry } from "../domain/documents";
import { documentApi } from "../api/endpoints";
import { messages } from "../i18n/messages";
import { useSessionStore } from "../stores/session";
import { useUiStore } from "../stores/ui";
import type { ZatcaStatus } from "../types";

export function usePrinting(): (entry: TimelineEntry) => void {
	const session = useSessionStore();
	return (entry) => {
		const target = printTarget(entry, session.boot.print_formats, session.lang, session.boot.zatca_pdf_method ?? null);
		if (target.download) window.location.assign(target.url);
		else window.open(target.url, "_blank", "noopener");
	};
}

/** Downloads documents' PDFs without leaving the page (one link click each). */
export function downloadPdfs(entries: { doctype: string; name: string; zatca_id?: string | null }[]): void {
	const session = useSessionStore();
	for (const entry of entries) {
		const link = document.createElement("a");
		link.href = pdfUrl(entry, session.boot.print_formats, session.lang, session.boot.zatca_pdf_method ?? null);
		link.download = `${entry.name}.pdf`;
		link.rel = "noopener";
		document.body.appendChild(link);
		link.click();
		link.remove();
	}
}

const ZATCA_POLL_MS = 3000;
const ZATCA_WAIT_MS = 120000;

/**
 * New invoices' PDFs, each once ZATCA accepted it (ksa_compliance installed; otherwise at
 * once). A rejected invoice, or one still not answered after two minutes, is not printed:
 * the cashier is told and can print it from the order later.
 */
export async function downloadInvoicesWhenAccepted(invoices: string[]): Promise<void> {
	const session = useSessionStore();
	const ui = useUiStore();
	const text = () => messages[session.lang];
	if (!invoices.length) return;
	if (!session.boot.zatca_pdf_method) {
		downloadPdfs(invoices.map((name) => ({ doctype: "Sales Invoice", name })));
		return;
	}
	let waiting = [...invoices];
	const deadline = Date.now() + ZATCA_WAIT_MS;
	ui.notify(text().zatcaWaiting, "success", waiting);
	while (waiting.length) {
		let statuses: Record<string, ZatcaStatus>;
		try {
			statuses = await documentApi.zatcaStatuses(waiting);
		} catch (error) {
			ui.reportError(error);
			return;
		}
		const ready = waiting.filter((name) => ["accepted", "none"].includes(statuses[name]?.state));
		if (ready.length) {
			downloadPdfs(ready.map((name) => ({ doctype: "Sales Invoice", name, zatca_id: statuses[name]?.zatca_id ?? null })));
		}
		for (const name of waiting.filter((name) => statuses[name]?.state === "rejected")) {
			ui.notify(text().zatcaRejected(name), "error", [statuses[name]?.status ?? ""].filter(Boolean));
		}
		waiting = waiting.filter((name) => statuses[name]?.state === "pending");
		if (!waiting.length) return;
		if (Date.now() >= deadline) {
			ui.notify(text().zatcaNotYet, "error", waiting);
			return;
		}
		await new Promise((resolve) => window.setTimeout(resolve, ZATCA_POLL_MS));
	}
}
