"""Correct default receivable / payable accounts for companies on the German standard charts.

ERPNext (``Company._set_default_account``) picks *any* non-group account of the right type as the
default. The German charts (SKR03 / SKR04) have several of them (e.g. "Erhaltene Anzahlungen" are
typed Receivable), so a new company can end up with a wrong default. This module corrects those
defaults when a company is created. It never touches existing companies on its own.
"""

import frappe

# chart of accounts -> company field -> account number
EXPECTED_ACCOUNT_NUMBERS: dict[str, dict[str, str]] = {
	"SKR04 mit Kontonummern": {
		# 1200 Forderungen aus Lieferungen und Leistungen
		"default_receivable_account": "1200",
		# 3300 Verb. aus Lieferungen und Leistungen
		"default_payable_account": "3300",
	},
	"SKR03 mit Kontonummern": {
		# 1410 Forderungen aus Lieferungen und Leistungen ohne Kontokorrent
		"default_receivable_account": "1410",
		# 1610 Verbindlichkeiten aus Lieferungen und Leistungen ohne Kontokorrent
		"default_payable_account": "1610",
	},
}

# company field -> account type
ACCOUNT_TYPES: dict[str, str] = {
	"default_receivable_account": "Receivable",
	"default_payable_account": "Payable",
}


def on_update(doc, event: str | None = None) -> None:
	"""Company ``on_update`` hook: fix the party defaults, only while the company is being created.

	ERPNext creates the chart of accounts and picks the defaults inside ``Company.on_update``.
	``doc_events`` handlers run after the controller's method, so the accounts exist by now.
	``doc.flags.in_insert`` is set during ``on_update`` of an insert, and only then.
	"""
	if not doc.flags.in_insert:
		return

	if frappe.local.flags.ignore_chart_of_accounts:
		# ERPNext creates no chart in this case, there is nothing to correct.
		return

	for fieldname, account in get_expected_party_accounts(doc).items():
		if account and doc.get(fieldname) != account:
			# no doc.save(): that would re-trigger the hooks
			doc.db_set(fieldname, account)


def get_chart_of_accounts(doc) -> str | None:
	"""Return the chart that decides the defaults.

	A company built from an existing company gets the accounts of that source, whatever its own
	``chart_of_accounts`` says (ERPNext's ``validate_coa_input`` can leave "Standard" there when the
	company is inserted with a ``parent_company`` but without "Existing Company"; ``set_chart_of_accounts``
	then switches it to the parent). So follow ``existing_company`` first, up the chain, until a company
	that was built from a chart is found. Loops (and a missing chain end) end the search with ``None``.
	"""
	visited = {doc.get("name")}

	while doc:
		source = doc.get("existing_company")
		if doc.get("create_chart_of_accounts_based_on") != "Existing Company" or not source:
			return doc.get("chart_of_accounts") or None

		if source in visited:
			return None
		visited.add(source)

		doc = frappe.db.get_value(
			"Company",
			source,
			["name", "chart_of_accounts", "create_chart_of_accounts_based_on", "existing_company"],
			as_dict=True,
		)

	return None


def get_expected_party_accounts(doc) -> dict[str, str | None]:
	"""Return company field -> expected Account name for the company's chart.

	The value is ``None`` if the account doesn't exist (customised chart), is a group or is disabled.
	The result is empty if the chart is not one of the mapped German charts.
	"""
	numbers = EXPECTED_ACCOUNT_NUMBERS.get(get_chart_of_accounts(doc))
	if not numbers:
		return {}

	return {
		fieldname: frappe.db.get_value(
			"Account",
			{
				"company": doc.get("name"),
				"account_number": account_number,
				"account_type": ACCOUNT_TYPES[fieldname],
				"is_group": 0,
				"disabled": 0,
			},
		)
		for fieldname, account_number in numbers.items()
	}


def check_default_party_accounts() -> list[dict]:
	"""Read-only check of all SKR03 / SKR04 companies. Changes nothing.

	Prints and returns one row per company and field whose default differs from the expected account.
	``bookings`` is the number of non-cancelled GL Entries with a party on the current account. Changing
	the default does not move them, they would need a correcting journal entry.

	Usage:
		bench --site <site> execute erpnext_germany.custom.company.check_default_party_accounts
	"""
	rows = []
	companies = frappe.get_all(
		"Company",
		fields=[
			"name",
			"chart_of_accounts",
			"create_chart_of_accounts_based_on",
			"existing_company",
			"default_receivable_account",
			"default_payable_account",
		],
		order_by="name",
	)

	for company in companies:
		chart = get_chart_of_accounts(company)
		for fieldname, expected in get_expected_party_accounts(company).items():
			current = company.get(fieldname)
			if not expected or current == expected:
				continue

			rows.append(
				{
					"company": company.name,
					"chart": chart,
					"field": fieldname,
					"current": current,
					"expected": expected,
					"bookings": (
						frappe.db.count(
							"GL Entry",
							{"account": current, "party": ("is", "set"), "is_cancelled": 0},
						)
						if current
						else 0
					),
				}
			)

	if not rows:
		print("OK: all SKR03 / SKR04 companies have the expected default receivable / payable accounts.")
		return rows

	for row in rows:
		print(
			f"{row['company']} | {row['chart']} | {row['field']} | current: {row['current']} | "
			f"expected: {row['expected']} | party bookings on current account: {row['bookings']}"
		)

	return rows


def fix_default_party_accounts(company: str) -> dict[str, str]:
	"""Set the expected default receivable / payable accounts on ONE company.

	Must never be called automatically (not from a patch, hook, scheduler or install). Run it by hand:
		bench --site <site> execute erpnext_germany.custom.company.fix_default_party_accounts \
			--kwargs "{'company': 'My GmbH'}"

	``bench execute`` commits after the call, so this function doesn't commit itself.

	This does not move existing bookings (GL Entries stay on their accounts) and does not change the
	Party Account rows on customers, suppliers or their groups.

	Returns the changes made (company field -> new account).
	"""
	doc = frappe.get_doc("Company", company)
	changes = {
		fieldname: account
		for fieldname, account in get_expected_party_accounts(doc).items()
		if account and doc.get(fieldname) != account
	}

	for fieldname, account in changes.items():
		doc.db_set(fieldname, account)

	return changes
