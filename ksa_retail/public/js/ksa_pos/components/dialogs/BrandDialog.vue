<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { catalogApi } from "../../api/endpoints";
import { collectValues, initialValues } from "../../domain/forms";
import { useI18n } from "../../i18n";
import { useCatalogStore } from "../../stores/catalog";
import { useUiStore } from "../../stores/ui";
import type { FormField } from "../../types";
import AppIcon from "../common/AppIcon.vue";
import QuickEntryFields from "../common/QuickEntryFields.vue";
import ModalDialog from "./ModalDialog.vue";

/** The Brand quick entry (name, abbreviation, origin on this site), from the brand filters. */
const emit = defineEmits<{ (event: "close"): void }>();
const catalog = useCatalogStore();
const ui = useUiStore();
const { t, m } = useI18n();

const fields = ref<FormField[] | null>(null);
const dialog = ref<InstanceType<typeof ModalDialog> | null>(null);
const values = reactive<Record<string, string | number>>({});
const errors = reactive<Record<string, boolean>>({});
const saving = ref(false);

onMounted(async () => {
	try {
		fields.value = await catalogApi.brandForm();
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
		const brand = await catalogApi.createBrand(result.payload);
		ui.notify(m.value.brandCreated(brand.name));
		void catalog.search(); // reloads the brand filters
		emit("close");
	} catch (error) {
		ui.reportError(error);
	} finally {
		saving.value = false;
	}
}
</script>

<template>
	<ModalDialog ref="dialog" :title="t('newBrand')" :hint="t('newBrandHint')" @close="emit('close')">
		<div v-if="!fields" class="skeleton skeleton--form" />
		<form v-else novalidate @submit.prevent="save">
			<QuickEntryFields :fields="fields" :values="values" :errors="errors" autofocus="brand" />
			<button type="submit" hidden />
		</form>
		<template #actions>
			<button type="button" class="button button--primary" :class="{ 'is-busy': saving }" :disabled="!fields || saving" @click="save">
				<AppIcon name="plus" />{{ t("saveBrand") }}
			</button>
		</template>
	</ModalDialog>
</template>
