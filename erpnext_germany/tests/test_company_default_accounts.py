# Copyright (c) 2026, ALYF GmbH and Contributors
# See license.txt

import frappe

from erpnext_germany.custom.company import check_default_party_accounts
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
		company = get_or_create_company("_Test SKR04 GmbH", "_TS4", SKR04)
		self.assert_party_defaults(company, "1200", "3300")

	def test_skr03_defaults(self):
		company = get_or_create_company("_Test SKR03 GmbH", "_TS3", SKR03)
		self.assert_party_defaults(company, "1410", "1610")

	def test_user_change_is_kept_and_reported(self):
		company = get_or_create_company("_Test SKR04 Keep GmbH", "_TSK", SKR04)
		self.assert_party_defaults(company, "1200", "3300")

		# 3250 is "Erhaltene Anzahlungen", typed Receivable
		advance_payments = frappe.db.get_value(
			"Account", {"company": company.name, "account_number": "3250"}, "name"
		)
		company.default_receivable_account = advance_payments
		company.save()
		company.reload()
		self.assertEqual(company.default_receivable_account, advance_payments)

		rows = check_default_party_accounts()
		matching = [
			row
			for row in rows
			if row["company"] == company.name and row["field"] == "default_receivable_account"
		]
		self.assertEqual(len(matching), 1)
		self.assertEqual(matching[0]["current"], advance_payments)
		self.assertEqual(get_account_number(matching[0]["expected"]), "1200")

		# the payable default is still correct and is not reported
		self.assertFalse(
			[
				row
				for row in rows
				if row["company"] == company.name and row["field"] == "default_payable_account"
			]
		)

	def test_check_does_not_change_anything(self):
		company = get_or_create_company("_Test SKR03 Check GmbH", "_TSC", SKR03)
		wage_payables = frappe.db.get_value(
			"Account", {"company": company.name, "account_number": "1740"}, "name"
		)
		frappe.db.set_value("Company", company.name, "default_payable_account", wage_payables)

		check_default_party_accounts()

		company.reload()
		self.assertEqual(company.default_payable_account, wage_payables)

	def test_copied_company_gets_defaults_of_source_chart(self):
		source = get_or_create_company("_Test SKR04 Source GmbH", "_TSS", SKR04)
		copy = get_or_create_company(
			"_Test SKR04 Copy GmbH",
			"_TSX",
			create_chart_of_accounts_based_on="Existing Company",
			existing_company=source.name,
		)
		self.assert_party_defaults(copy, "1200", "3300")
