<script setup lang="ts">
import { computed } from "vue";
import { formLayout, isRequired, isShown, type FormValues } from "../../domain/forms";
import { useI18n } from "../../i18n";
import { useSessionStore } from "../../stores/session";
import type { FormField } from "../../types";

/** An ERPNext quick-entry form (Customer, Supplier): sections and columns as in Desk.
 * `values` and `errors` are the parent's reactive objects, edited in place. */
const props = defineProps<{ fields: FormField[]; values: FormValues; errors: Record<string, boolean>; autofocus?: string }>();
const session = useSessionStore();
const { t } = useI18n();

const sections = computed(() => formLayout(props.fields));
const label = (text: { en: string; ar: string }) => text[session.lang] || text.en;
const shown = (field: FormField) => isShown(field.depends_on, props.values);
const required = (field: FormField) => isRequired(field, props.values);
const inputType = (field: FormField) => (field.options === "Phone" ? "tel" : field.options === "Email" ? "email" : "text");
const DIGIT_FIELDS = new Set(["pincode", "custom_building_number", "custom_additional_number"]);
const isDigits = (field: FormField) => DIGIT_FIELDS.has(field.fieldname);
const isLtr = (field: FormField) => field.options === "Phone" || field.options === "Email" || isDigits(field);
</script>

<template>
	<div class="quick-entry">
		<fieldset v-for="(section, sectionIndex) in sections" :key="sectionIndex" class="quick-entry__section">
			<legend v-if="section.label" class="quick-entry__title">{{ label(section.label) }}</legend>
			<div class="quick-entry__columns" :class="{ 'is-single': section.columns.length === 1 }">
				<div v-for="(column, columnIndex) in section.columns" :key="columnIndex" class="quick-entry__column">
					<template v-for="field in column" :key="field.fieldname">
						<template v-if="shown(field)">
							<label v-if="field.fieldtype === 'Check'" class="checkbox-field">
								<input v-model="values[field.fieldname]" type="checkbox" :true-value="1" :false-value="0" />
								<span>{{ label(field.label) }}</span>
							</label>
							<label v-else class="field" :class="{ 'has-error': errors[field.fieldname] }">
								<span class="field__label">{{ label(field.label) }}<span v-if="required(field)" class="field__required" aria-hidden="true">*</span></span>
								<select v-if="field.choices" v-model="values[field.fieldname]" class="input" :required="required(field)">
									<option v-if="!field.reqd" value="" />
									<option v-for="choice in field.choices" :key="choice" :value="choice">{{ choice }}</option>
								</select>
								<input
									v-else
									v-model="values[field.fieldname]"
									class="input"
									:type="inputType(field)"
									:dir="isLtr(field) ? 'ltr' : undefined"
									:required="required(field)"
									:inputmode="isDigits(field) ? 'numeric' : undefined"
									:data-autofocus="field.fieldname === autofocus ? '' : undefined"
								/>
								<span v-if="errors[field.fieldname]" class="field__error">{{ t("required") }}</span>
							</label>
						</template>
					</template>
				</div>
			</div>
		</fieldset>
	</div>
</template>
