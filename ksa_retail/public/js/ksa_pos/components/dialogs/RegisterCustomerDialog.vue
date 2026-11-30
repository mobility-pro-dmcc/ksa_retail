<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { customerApi } from "../../api/endpoints";
import { formLayout, isInput, isShown } from "../../domain/forms";
import { useI18n } from "../../i18n";
import { useCustomerStore } from "../../stores/customer";
import { useSessionStore } from "../../stores/session";
import { useUiStore } from "../../stores/ui";
import type { FormField } from "../../types";
import AppIcon from "../common/AppIcon.vue";
import ModalDialog from "./ModalDialog.vue";

/** The Customer quick entry of ERPNext, rebuilt for the POS: same fields, order and sections. */
const emit = defineEmits<{ (event: "close"): void }>();
const session = useSessionStore();
const customer = useCustomerStore();
const ui = useUiStore();
const { t } = useI18n();

const fields = ref<FormField[] | null>(null);
const dialog = ref<InstanceType<typeof ModalDialog> | null>(null);
const values = reactive<Record<string, string | number>>({});
const errors = reactive<Record<string, boolean>>({});
const saving = ref(false);

const sections = computed(() => (fields.value ? formLayout(fields.value) : []));
const fullFormUrl = computed(() => `${session.boot.desk_url.replace(/\/$/, "")}/customer/new`);

onMounted(async () => {
	try {
		fields.value = await customerApi.registrationForm();
		for (const field of fields.value.filter(isInput)) {
			values[field.fieldname] = field.fieldtype === "Check" ? Number(field.default ?? 0) : field.default ?? "";
		}
		void dialog.value?.focusFirst();
	} catch (error) {
		ui.reportError(error);
		emit("close");
	}
});

const label = (text: { en: string; ar: string }) => text[session.lang] || text.en;
const shown = (field: FormField) => isShown(field.depends_on, values);
const inputType = (field: FormField) => (field.options === "Phone" ? "tel" : field.options === "Email" ? "email" : "text");
const isLtr = (field: FormField) => field.options === "Phone" || field.options === "Email" || field.fieldname === "pincode";

async function save() {
	if (!fields.value || saving.value) return;
	let valid = true;
	const payload: Record<string, string | number> = {};
	for (const field of fields.value.filter(isInput)) {
		const visible = shown(field);
		errors[field.fieldname] = visible && Boolean(field.reqd) && field.fieldtype !== "Check" && !String(values[field.fieldname] ?? "").trim();
		valid &&= !errors[field.fieldname];
		if (visible) payload[field.fieldname] = values[field.fieldname];
	}
	if (!valid) return;
	saving.value = true;
	try {
		await customer.register(payload);
		emit("close");
	} catch (error) {
		ui.reportError(error);
	} finally {
		saving.value = false;
	}
}
</script>

<template>
	<ModalDialog ref="dialog" :title="t('registerTitle')" :hint="t('registerHint')" wide @close="emit('close')">
		<div v-if="!fields" class="skeleton skeleton--form" />
		<form v-else class="quick-entry" novalidate @submit.prevent="save">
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
									<span class="field__label">{{ label(field.label) }}<span v-if="field.reqd" class="field__required" aria-hidden="true">*</span></span>
									<select v-if="field.choices" v-model="values[field.fieldname]" class="input" :required="Boolean(field.reqd)">
										<option v-if="!field.reqd" value="" />
										<option v-for="choice in field.choices" :key="choice" :value="choice">{{ choice }}</option>
									</select>
									<input
										v-else
										v-model="values[field.fieldname]"
										class="input"
										:type="inputType(field)"
										:dir="isLtr(field) ? 'ltr' : undefined"
										:required="Boolean(field.reqd)"
										:data-autofocus="field.fieldname === 'customer_name' ? '' : undefined"
									/>
									<span v-if="errors[field.fieldname]" class="field__error">{{ t("required") }}</span>
								</label>
							</template>
						</template>
					</div>
				</div>
			</fieldset>
			<button type="submit" hidden />
		</form>
		<template #actions>
			<a class="link-button quick-entry__full" :href="fullFormUrl" target="_blank" rel="noopener"><AppIcon name="desk" :size="15" />{{ t("editFullForm") }}</a>
			<button type="button" class="button button--primary" :class="{ 'is-busy': saving }" :disabled="!fields || saving" @click="save">
				<AppIcon name="userPlus" />{{ t("saveAndSelect") }}
			</button>
		</template>
	</ModalDialog>
</template>
