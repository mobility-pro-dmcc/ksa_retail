/** Dialog forms built from DocType fields (the Customer quick entry). */
import type { FormField } from "../types";

export interface FormSection {
	label: { en: string; ar: string } | null;
	columns: FormField[][];
}

/** Groups fields the way a Frappe dialog does: Section Breaks start sections, Column Breaks columns. */
export function formLayout(fields: readonly FormField[]): FormSection[] {
	const sections: FormSection[] = [];
	let current: FormSection = { label: null, columns: [[]] };
	const close = () => {
		current.columns = current.columns.filter((column) => column.length);
		if (current.columns.length) sections.push(current);
	};
	for (const field of fields) {
		if (field.fieldtype === "Section Break") {
			close();
			current = { label: field.label.en ? field.label : null, columns: [[]] };
		} else if (field.fieldtype === "Column Break") {
			current.columns.push([]);
		} else {
			current.columns[current.columns.length - 1].push(field);
		}
	}
	close();
	return sections;
}

export function isInput(field: FormField): boolean {
	return field.fieldtype !== "Section Break" && field.fieldtype !== "Column Break";
}

type Values = Record<string, string | number | null | undefined>;

const COMPARISON = /^doc\.(\w+)\s*(===?|!==?)\s*(['"])(.*?)\3$/;
const TRUTHY = /^(!?)doc\.(\w+)$/;

function term(expression: string, values: Values): boolean | null {
	const text = expression.trim().replace(/^\((.*)\)$/, "$1").trim();
	const comparison = COMPARISON.exec(text);
	if (comparison) {
		const equal = String(values[comparison[1]] ?? "") === comparison[4];
		return comparison[2].startsWith("!") ? !equal : equal;
	}
	const truthy = TRUTHY.exec(text);
	if (truthy) {
		const value = values[truthy[2]];
		const set = value !== undefined && value !== null && value !== "" && value !== 0;
		return truthy[1] ? !set : set;
	}
	return null;
}

/**
 * Evaluates the simple `depends_on` forms DocTypes use (`eval:doc.x=='A' || doc.y`, a bare
 * fieldname). Anything more complex shows the field, as hiding it could block a save.
 */
export function isShown(dependsOn: string | null | undefined, values: Values): boolean {
	return evaluate(dependsOn, values, true);
}

/** Mandatory: `reqd`, or a `mandatory_depends_on` that holds (an expression it cannot read: not mandatory). */
export function isRequired(field: FormField, values: Values): boolean {
	return Boolean(field.reqd) || (Boolean(field.mandatory_depends_on) && evaluate(field.mandatory_depends_on, values, false));
}

function evaluate(dependsOn: string | null | undefined, values: Values, unknown: boolean): boolean {
	if (!dependsOn) return unknown;
	const expression = dependsOn.startsWith("eval:") ? dependsOn.slice(5) : `doc.${dependsOn}`;
	let any = false;
	for (const alternative of expression.split("||")) {
		let all = true;
		for (const part of alternative.split("&&")) {
			const result = term(part, values);
			if (result === null) return unknown;
			all &&= result;
		}
		any ||= all;
	}
	return any;
}

export type FormValues = Record<string, string | number>;

/** Starting values: each field's default (checkboxes as 0 / 1). */
export function initialValues(fields: readonly FormField[]): FormValues {
	const values: FormValues = {};
	for (const field of fields.filter(isInput)) values[field.fieldname] = field.fieldtype === "Check" ? Number(field.default ?? 0) : field.default ?? "";
	return values;
}

/** Mandatory check over the fields that are shown; the payload holds only shown fields. */
export function collectValues(fields: readonly FormField[], values: FormValues): { valid: boolean; errors: Record<string, boolean>; payload: FormValues } {
	const errors: Record<string, boolean> = {};
	const payload: FormValues = {};
	let valid = true;
	for (const field of fields.filter(isInput)) {
		const visible = isShown(field.depends_on, values);
		errors[field.fieldname] = visible && isRequired(field, values) && field.fieldtype !== "Check" && !String(values[field.fieldname] ?? "").trim();
		valid &&= !errors[field.fieldname];
		if (visible) payload[field.fieldname] = values[field.fieldname];
	}
	return { valid, errors, payload };
}
