"""Purchase Receipts made by the POS "Supplier delivers" option link to their Sales Order."""

from ksa_retail.setup.install import setup_custom_fields


def execute():
	setup_custom_fields()
