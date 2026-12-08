<script setup lang="ts">
import { formatQuantity } from "../../domain/money";
import { useI18n } from "../../i18n";
import type { QuotationCard } from "../../types";
import MoneyAmount from "../common/MoneyAmount.vue";
import QuotationStatus from "./QuotationStatus.vue";

defineProps<{ quotation: QuotationCard; active: boolean; loading: boolean }>();
defineEmits<{ (event: "open"): void }>();
const { t, m } = useI18n();
</script>

<template>
	<button type="button" class="order-card quotation-card" :class="{ 'is-active': active, 'is-busy': loading }" :aria-pressed="active" @click="$emit('open')">
		<span class="order-card__head">
			<bdi class="order-card__number data">{{ quotation.name }}</bdi>
			<QuotationStatus :status="quotation.status" />
			<bdi class="order-card__date data">{{ quotation.date }}</bdi>
		</span>
		<ul class="order-card__items">
			<li v-for="(item, index) in quotation.items" :key="index">
				<bdi class="order-card__qty data">{{ formatQuantity(item.qty) }}×</bdi>
				<span class="order-card__item-name">{{ item.item_name }}</span>
			</li>
			<li v-if="quotation.item_count > quotation.items.length" class="order-card__more">{{ m.moreItems(quotation.item_count - quotation.items.length) }}</li>
		</ul>
		<span class="order-card__money">
			<span><small>{{ t("total") }}</small><MoneyAmount :value="quotation.total" :currency="false" /></span>
			<span v-if="quotation.valid_till"><small>{{ t("validTill") }}</small><bdi class="data">{{ quotation.valid_till }}</bdi></span>
		</span>
	</button>
</template>
