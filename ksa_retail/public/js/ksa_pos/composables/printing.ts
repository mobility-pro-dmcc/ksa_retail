/** Print a linked document: the ZATCA PDF downloads in place, the print view opens a tab. */
import { pdfUrl, printTarget, type TimelineEntry } from "../domain/documents";
import { useSessionStore } from "../stores/session";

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
