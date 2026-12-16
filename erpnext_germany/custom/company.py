"""Default receivable / payable accounts for companies on a German chart of accounts.

ERPNext's ``Company._set_default_account`` picks *any* non-group account of type
Receivable / Payable. In "SKR04 mit Kontonummern" the *Erhaltene Anzahlungen*
(32xx) are typed Receivable as well, and in "SKR03 mit Kontonummern" the wage
liabilities (1740) are typed Payable, so a new company may end up booking
customers on 3250 or suppliers on 1740. We set the trade receivable / payable
("Lieferungen und Leistungen") accounts instead.
"""

import frappe

PARTY_ACCOUNT_TYPES = {
	"default_receivable_account": "Receivable",
	"default_payable_account": "Payable",
}

# chart name -> {company field: account number}
DEFAULT_PARTY_ACCOUNT_NUMBERS = {
	"SKR03 mit Kontonummern": {
		"default_receivable_account": "1410",  # Forderungen aus L+L ohne Kontokorrent
		"default_payable_account": "1610",  # Verbindlichkeiten aus L+L ohne Kontokorrent
	},
	"SKR04 mit Kontonummern": {
		"default_receivable_account": "1200",  # Forderungen aus L+L
		"default_payable_account": "3300",  # Verb. aus L+L
	},
}


def on_update(doc, event: str | None = None) -> None:
	"""Correct the defaults ERPNext picked right after the chart was created.

	Runs only while the company is being inserted, so a default the user
	changes later is left alone.
	"""
	if not doc.flags.in_insert or frappe.local.flags.ignore_chart_of_accounts:
		return

	for fieldname, account in get_expected_party_accounts(doc).items():
		if account and doc.get(fieldname) != account:
			doc.db_set(fieldname, account)


def get_chart_of_accounts(doc) -> str | None:
	if doc.get("create_chart_of_accounts_based_on") == "Existing Company" and doc.get("existing_company"):
		return frappe.db.get_value("Company", doc.existing_company, "chart_of_accounts")

	return doc.get("chart_of_accounts")


def get_expected_party_accounts(doc) -> dict[str, str | None]:
	"""Return {company field: account name} for a company on SKR03/SKR04, else {}.

	An account is None if the company has no matching ledger (e.g. a customised chart).
	"""
	numbers = DEFAULT_PARTY_ACCOUNT_NUMBERS.get(get_chart_of_accounts(doc))
	if not numbers:
		return {}

	return {
		fieldname: frappe.db.get_value(
			"Account",
			{
				"company": doc.name,
				"account_number": account_number,
				"account_type": PARTY_ACCOUNT_TYPES[fieldname],
				"is_group": 0,
				"disabled": 0,
			},
		)
		for fieldname, account_number in numbers.items()
	}


def check_default_party_accounts() -> list[dict]:
	"""Read-only check: list SKR03/SKR04 companies whose defaults differ from L+L.

	Changes nothing. Run on a site with:

	    bench --site <site> execute erpnext_germany.custom.company.check_default_party_accounts

	For each mismatch it reports the current and expected account and how many
	GL entries with a party are booked on the current account (those would
	need a correcting journal entry; changing the default does not move them).
	"""
	result = []
	for name in frappe.get_all("Company", pluck="name"):
		company = frappe.get_doc("Company", name)
		for fieldname, expected in get_expected_party_accounts(company).items():
			current = company.get(fieldname)
			if current == expected:
				continue

			row = {
				"company": name,
				"chart_of_accounts": get_chart_of_accounts(company),
				"field": fieldname,
				"current": current,
				"expected": expected,
				"party_gl_entries_on_current": frappe.db.count(
					"GL Entry",
					{
						"company": name,
						"account": current,
						"party": ("is", "set"),
						"is_cancelled": 0,
					},
				)
				if current
				else 0,
			}
			result.append(row)
			print(row)

	if not result:
		print("All SKR03/SKR04 companies use the L+L accounts as defaults.")

	return result


def fix_default_party_accounts(company: str) -> None:
	"""Set the L+L defaults on one company. Changes data: run only after review.

	    bench --site <site> execute erpnext_germany.custom.company.fix_default_party_accounts \
	        --kwargs "{'company': 'My GmbH'}"

	Existing bookings are not moved, and Party Account rows on customers,
	suppliers and groups are not changed.
	"""
	doc = frappe.get_doc("Company", company)
	for fieldname, account in get_expected_party_accounts(doc).items():
		if account and doc.get(fieldname) != account:
			doc.db_set(fieldname, account)
	frappe.db.commit()
