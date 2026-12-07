/** Print a linked document: the ZATCA PDF downloads in place, the print view opens a tab. */
import { printTarget, type TimelineEntry } from "../domain/documents";
import { useSessionStore } from "../stores/session";

export function usePrinting(): (entry: TimelineEntry) => void {
	const session = useSessionStore();
	return (entry) => {
		const target = printTarget(entry, session.boot.print_formats, session.lang, session.boot.zatca_pdf_method ?? null);
		if (target.download) window.location.assign(target.url);
		else window.open(target.url, "_blank", "noopener");
	};
}
