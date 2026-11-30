"""Order lines bought from a supplier (Sales Order Item) and the Purchase Invoice buying them."""

from ksa_retail.setup.install import setup_custom_fields


def execute():
	setup_custom_fields()
