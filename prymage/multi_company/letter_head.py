"""Each company's documents carry that company's letterhead (requirement D).

A Letter Head tagged "Owned by Company" wins (add Letter Head to the Shareable
DocTypes to get that field); otherwise the Company's own default letterhead.
"""

import frappe


def get_company_letter_head(company: str) -> str | None:
	if frappe.get_meta("Letter Head").has_field("custom_owner_company"):
		owned = frappe.get_all(
			"Letter Head",
			filters={"custom_owner_company": company, "disabled": 0},
			order_by="is_default desc, modified desc",
			pluck="name",
			limit=1,
		)
		if owned:
			return owned[0]

	return frappe.get_cached_value("Company", company, "default_letter_head")


def set_letter_head(doc, method=None):
	"""On "*" validate. Keeps a letterhead the user picked for this company;
	replaces a blank one, the site-wide default, or another company's.
	"""
	if not (doc.meta.get_field("letter_head") and doc.meta.get_field("company") and doc.get("company")):
		return

	wanted = get_company_letter_head(doc.company)
	current = doc.get("letter_head")
	if not wanted or current == wanted:
		return

	if current:
		site_default = frappe.db.get_value("Letter Head", {"is_default": 1})
		owner = None
		if frappe.get_meta("Letter Head").has_field("custom_owner_company"):
			owner = frappe.db.get_value("Letter Head", current, "custom_owner_company")
		if owner == doc.company or (not owner and current != site_default):
			return

	doc.letter_head = wanted
