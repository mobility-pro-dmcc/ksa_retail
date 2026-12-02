<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { customerApi } from "../../api/endpoints";
import { collectValues, initialValues } from "../../domain/forms";
import { useI18n } from "../../i18n";
import { useCustomerStore } from "../../stores/customer";
import { useSessionStore } from "../../stores/session";
import { useUiStore } from "../../stores/ui";
import type { FormField } from "../../types";
import AppIcon from "../common/AppIcon.vue";
import QuickEntryFields from "../common/QuickEntryFields.vue";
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
const fullFormUrl = computed(() => `${session.boot.desk_url.replace(/\/$/, "")}/customer/new`);

onMounted(async () => {
	try {
		fields.value = await customerApi.registrationForm();
		Object.assign(values, initialValues(fields.value));
		void dialog.value?.focusFirst();
	} catch (error) {
		ui.reportError(error);
		emit("close");
	}
});

async function save() {
	if (!fields.value || saving.value) return;
	const result = collectValues(fields.value, values);
	Object.assign(errors, result.errors);
	if (!result.valid) return;
	saving.value = true;
	try {
		await customer.register(result.payload);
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
		<form v-else novalidate @submit.prevent="save">
			<QuickEntryFields :fields="fields" :values="values" :errors="errors" autofocus="customer_name" />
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
