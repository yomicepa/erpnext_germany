# Copyright (c) 2026, ALYF GmbH and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from erpnext.setup.doctype.company.company import Company

from erpnext_germany.custom.company import (
	check_default_party_accounts,
	get_chart_of_accounts,
	get_expected_party_accounts,
)
from erpnext_germany.tests.utils import ERPNextGermanyTestSuite

SKR03 = "SKR03 mit Kontonummern"
SKR04 = "SKR04 mit Kontonummern"


def get_or_create_company(name: str, abbr: str, chart_of_accounts: str | None = None, **kwargs):
	"""Get or create a German test company. Use a unique name and abbreviation per test."""
	if frappe.db.exists("Company", name):
		return frappe.get_doc("Company", name)

	values = {
		"doctype": "Company",
		"company_name": name,
		"abbr": abbr,
		"country": "Germany",
		"default_currency": "EUR",
	}
	if chart_of_accounts:
		values.update(
			{
				"create_chart_of_accounts_based_on": "Standard Template",
				"chart_of_accounts": chart_of_accounts,
			}
		)
	values.update(kwargs)

	return frappe.get_doc(values).insert()


def get_account_number(account: str | None) -> str | None:
	return frappe.db.get_value("Account", account, "account_number") if account else None


class TestCompanyDefaultAccounts(ERPNextGermanyTestSuite):
	def assert_party_defaults(self, company, receivable: str, payable: str):
		company.reload()
		self.assertEqual(get_account_number(company.default_receivable_account), receivable)
		self.assertEqual(get_account_number(company.default_payable_account), payable)

	def test_skr04_defaults(self):
		company = get_or_create_company("_Test SKR04 GmbH", "GDA01", SKR04)
		self.assert_party_defaults(company, "1200", "3300")

	def test_skr03_defaults(self):
		company = get_or_create_company("_Test SKR03 GmbH", "GDA02", SKR03)
		self.assert_party_defaults(company, "1410", "1610")

	def test_user_change_is_kept_and_reported(self):
		company = get_or_create_company("_Test SKR04 Keep GmbH", "GDA03", SKR04)
		self.assert_party_defaults(company, "1200", "3300")

		# a user picks another valid payable account (3500, typed Payable) and saves the company
		other_payables = frappe.db.get_value(
			"Account", {"company": company.name, "account_number": "3500"}, "name"
		)
		company.default_payable_account = other_payables
		company.save()
		company.reload()
		self.assertEqual(company.default_payable_account, other_payables)

		rows = check_default_party_accounts()
		matching = [
			row
			for row in rows
			if row["company"] == company.name and row["field"] == "default_payable_account"
		]
		self.assertEqual(len(matching), 1)
		self.assertEqual(matching[0]["current"], other_payables)
		self.assertEqual(get_account_number(matching[0]["expected"]), "3300")

		# the receivable default is still correct and is not reported
		self.assertFalse(
			[
				row
				for row in rows
				if row["company"] == company.name and row["field"] == "default_receivable_account"
			]
		)

	def test_check_does_not_change_anything(self):
		company = get_or_create_company("_Test SKR03 Check GmbH", "GDA05", SKR03)
		wage_payables = frappe.db.get_value(
			"Account", {"company": company.name, "account_number": "1740"}, "name"
		)
		frappe.db.set_value("Company", company.name, "default_payable_account", wage_payables)

		check_default_party_accounts()

		company.reload()
		self.assertEqual(company.default_payable_account, wage_payables)

	def test_copied_company_gets_defaults_of_source_chart(self):
		source = get_or_create_company("_Test SKR04 Source GmbH", "GDA06", SKR04)
		copy = get_or_create_company(
			"_Test SKR04 Copy GmbH",
			"GDA07",
			create_chart_of_accounts_based_on="Existing Company",
			existing_company=source.name,
		)
		self.assert_party_defaults(copy, "1200", "3300")

	def test_copy_of_copy_is_fixed_and_reported(self):
		source = get_or_create_company("_Test SKR04 Chain Source GmbH", "GDA08", SKR04)
		copy = get_or_create_company(
			"_Test SKR04 Chain Copy GmbH",
			"GDA09",
			create_chart_of_accounts_based_on="Existing Company",
			existing_company=source.name,
		)
		copy_of_copy = get_or_create_company(
			"_Test SKR04 Chain Copy Copy GmbH",
			"GDA10",
			create_chart_of_accounts_based_on="Existing Company",
			existing_company=copy.name,
		)
		self.assertIsNone(copy_of_copy.chart_of_accounts)
		self.assert_party_defaults(copy_of_copy, "1200", "3300")

		other_payables = frappe.db.get_value(
			"Account", {"company": copy_of_copy.name, "account_number": "3500"}, "name"
		)
		copy_of_copy.default_payable_account = other_payables
		copy_of_copy.save()

		rows = [
			row
			for row in check_default_party_accounts()
			if row["company"] == copy_of_copy.name and row["field"] == "default_payable_account"
		]
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0]["chart"], SKR04)

	def test_chart_lookup_stops_on_loops(self):
		first = get_or_create_company("_Test SKR04 Loop A GmbH", "GDA11", SKR04)
		second = get_or_create_company(
			"_Test SKR04 Loop B GmbH",
			"GDA12",
			create_chart_of_accounts_based_on="Existing Company",
			existing_company=first.name,
		)
		# build a loop A -> B -> A by hand
		first.chart_of_accounts = None
		first.create_chart_of_accounts_based_on = "Existing Company"
		first.existing_company = second.name

		self.assertIsNone(get_chart_of_accounts(first))

	def test_missing_expected_account_changes_nothing(self):
		"""Disable 1200 right after ERPNext created the chart, i.e. before our hook runs."""

		def create_default_accounts_and_disable_1200(company_doc):
			create_default_accounts(company_doc)
			frappe.db.set_value(
				"Account", {"company": company_doc.name, "account_number": "1200"}, "disabled", 1
			)
			# make ERPNext's pick deterministic: 3250 "Erhaltene Anzahlungen", as in the lab
			company_doc.db_set(
				"default_receivable_account",
				frappe.db.get_value(
					"Account", {"company": company_doc.name, "account_number": "3250"}, "name"
				),
			)

		create_default_accounts = Company.create_default_accounts
		with patch.object(Company, "create_default_accounts", create_default_accounts_and_disable_1200):
			company = get_or_create_company("_Test SKR04 Disabled GmbH", "GDA13", SKR04)

		company.reload()
		# 1200 is disabled: the hook leaves ERPNext's receivable alone and does not fail ...
		self.assertEqual(get_account_number(company.default_receivable_account), "3250")
		# ... while the payable, whose account exists, is still corrected
		self.assertEqual(get_account_number(company.default_payable_account), "3300")

	def test_company_with_parent_inserted_by_api(self):
		"""Inserted server-side with a parent company but without "Existing Company".

		ERPNext's ``validate_coa_input`` keeps chart "Standard", then ``set_chart_of_accounts`` switches
		the company to "Existing Company" with the parent as source, so the accounts come from SKR04.
		"""
		parent = get_or_create_company("_Test SKR04 Parent GmbH", "GDA14", SKR04, is_group=1)
		child = get_or_create_company(
			"_Test SKR04 Child GmbH",
			"GDA15",
			"Standard",
			parent_company=parent.name,
		)
		self.assert_party_defaults(child, "1200", "3300")

	def test_standard_chart_is_untouched(self):
		"""The hook must leave ERPNext's own pick alone on a chart it doesn't map."""
		picked = {}

		def create_default_accounts_and_remember(company_doc):
			create_default_accounts(company_doc)
			picked.update(
				frappe.db.get_value(
					"Company",
					company_doc.name,
					["default_receivable_account", "default_payable_account"],
					as_dict=True,
				)
			)

		create_default_accounts = Company.create_default_accounts
		with patch.object(Company, "create_default_accounts", create_default_accounts_and_remember):
			company = get_or_create_company("_Test Standard Chart GmbH", "GDA04", "Standard")

		company.reload()
		self.assertTrue(picked)
		self.assertEqual(company.default_receivable_account, picked["default_receivable_account"])
		self.assertEqual(company.default_payable_account, picked["default_payable_account"])
		self.assertEqual(get_expected_party_accounts(company), {})
