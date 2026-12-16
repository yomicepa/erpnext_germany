# Copyright (c) 2026, ALYF GmbH and Contributors
# See license.txt

import frappe

from erpnext_germany.custom.company import check_default_party_accounts
from erpnext_germany.tests.utils import ERPNextGermanyTestSuite


def get_or_create_company(company_name: str, abbr: str, chart_of_accounts: str):
	if not frappe.db.exists("Company", company_name):
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": company_name,
				"abbr": abbr,
				"country": "Germany",
				"default_currency": "EUR",
				"create_chart_of_accounts_based_on": "Standard Template",
				"chart_of_accounts": chart_of_accounts,
			}
		).insert()

	return frappe.get_doc("Company", company_name)


def get_account_number(account: str | None) -> str | None:
	return frappe.db.get_value("Account", account, "account_number") if account else None


class TestCompanyDefaultAccounts(ERPNextGermanyTestSuite):
	def test_skr04_defaults(self):
		company = get_or_create_company("_Test SKR04 GmbH", "_T04", "SKR04 mit Kontonummern")
		self.assertEqual(get_account_number(company.default_receivable_account), "1200")
		self.assertEqual(get_account_number(company.default_payable_account), "3300")

	def test_skr03_defaults(self):
		company = get_or_create_company("_Test SKR03 GmbH", "_T03", "SKR03 mit Kontonummern")
		self.assertEqual(get_account_number(company.default_receivable_account), "1410")
		self.assertEqual(get_account_number(company.default_payable_account), "1610")

	def test_later_change_is_kept_and_reported(self):
		company = get_or_create_company("_Test SKR04 Change GmbH", "_T04C", "SKR04 mit Kontonummern")
		other_receivable = frappe.db.get_value(
			"Account",
			{"company": company.name, "account_number": "3250", "is_group": 0},
		)
		company.default_receivable_account = other_receivable
		company.save()

		company.reload()
		self.assertEqual(company.default_receivable_account, other_receivable)
		self.assertIn(
			(company.name, "default_receivable_account"),
			[(row["company"], row["field"]) for row in check_default_party_accounts()],
		)
