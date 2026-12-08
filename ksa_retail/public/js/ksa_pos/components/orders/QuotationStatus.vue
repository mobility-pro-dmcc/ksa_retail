<script setup lang="ts">
import { computed } from "vue";
import { quotationStatus } from "../../domain/quotations";
import { useI18n } from "../../i18n";

const props = defineProps<{ status: string }>();
const { m } = useI18n();
const view = computed(() => quotationStatus(props.status));
const label = computed(() => (m.value as unknown as Record<string, string>)[view.value.key] ?? props.status);
</script>

<template>
	<span class="badge quotation-status" :class="`quotation-status--${view.tone}`">{{ label }}</span>
</template>
