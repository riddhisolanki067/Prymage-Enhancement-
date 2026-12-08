"""Withholding tax on the amount excluding VAT (requirement C).

The requirement's own worked example ("Invoice Total: GHS 12,000.00 ...
Net Payment to Supplier: GHS 11,250.00") withholds on the invoice's NET
amount, not its VAT-inclusive total. A Payment Entry settling that invoice
already carries the invoice's own VAT breakdown - nothing needs to be typed
in manually to use it.

One checkbox, **Payment Includes VAT**, decides whether VAT is taken out of
the base. Amounts are the unallocated amount plus every reference's allocated
amount, skipping a reference that already withheld on itself (``apply_tds``
ticked there), so nothing is withheld twice.

* **Unticked (default)** - the base is the amount as paid.
* **Ticked** - the amount includes VAT, so VAT is reversed out first. A
  referenced invoice or order that carries its own tax gives the exact net
  share. Where there is no such breakdown (advance, opening balance, journal
  entry) the **VAT Rate** on the payment is used: base = amount / (1 + rate).

Stock ``PaymentTaxWithholding._update_taxable_amounts`` is not called: it
counts an amount allocated against an Invoice as zero.
"""

import frappe
from frappe.utils import flt

from erpnext.accounts.doctype.tax_withholding_entry.tax_withholding_entry import (
	PaymentTaxWithholding,
)


class PrymagePaymentTaxWithholding(PaymentTaxWithholding):
	def _update_taxable_amounts(self):
		category = next(iter(self.category_details.values()), None)
		if not category:
			return

		include_vat = bool(self.doc.get("custom_payment_includes_vat"))
		by_rate = 1 / (1 + flt(self.doc.get("custom_wht_vat_rate")) / 100) if include_vat else 1.0

		base = flt(self.doc.unallocated_amount) * by_rate
		for row in self.doc.references:
			if _reference_already_withheld(row.reference_doctype, row.reference_name):
				continue
			fraction = 1.0
			if include_vat:
				fraction = _net_of_tax_fraction(row.reference_doctype, row.reference_name) or by_rate
			base += flt(row.allocated_amount) * fraction

		base = flt(base, self.precision)
		exchange_rate = self.get_conversion_rate() or 1

		category["taxable_amount"] = flt(base * exchange_rate, self.precision)
		# Shown read-only on the form so the figure can be checked.
		self.doc.custom_wht_base_amount = flt(base, self.doc.precision("paid_amount"))


def _reference_already_withheld(reference_doctype: str, reference_name: str) -> bool:
	"""Did this reference's own document already withhold tax on itself?

	Only an Invoice can - an Order is never accounting-posted and never has an
	``apply_tds`` of its own, so it is never excluded here.
	"""
	if not frappe.get_meta(reference_doctype).has_field("apply_tds"):
		return False

	return bool(frappe.db.get_value(reference_doctype, reference_name, "apply_tds"))


def _net_of_tax_fraction(reference_doctype: str, reference_name: str) -> float | None:
	"""Net share of the document's grand total, or None if it shows no tax."""
	meta = frappe.get_meta(reference_doctype)
	if not (meta.has_field("net_total") and meta.has_field("grand_total")):
		return None

	net_total, grand_total = frappe.db.get_value(
		reference_doctype, reference_name, ["net_total", "grand_total"]
	)
	if flt(net_total) <= 0 or flt(grand_total) <= flt(net_total):
		return None

	return flt(net_total) / flt(grand_total)


class PrymagePaymentEntryExtension:
	"""Re-runs the withholding calculation with VAT excluded from the base.

	Registered through ``extend_doctype_class``, so this is a mixin placed in
	front of whatever Payment Entry controller is in force - hrms overrides it
	on this bench - and ``super().validate()`` continues down that chain.

	``PaymentEntry.validate()`` calls ``PaymentTaxWithholding(self).on_validate()``
	inline, so there is no hook to swap the controller and overriding
	``validate()`` wholesale would mean copying 25 lines of ERPNext that change
	between versions. Instead the standard pass runs first and ours replaces it.

	That is safe because the controller is idempotent:
	``on_validate()`` -> ``_is_tax_withholding_applicable()`` zeroes the existing
	withholding tax rows, ``calculate()`` rebuilds ``tax_withholding_entries``
	from scratch and ``update_tax_rows()`` -> ``apply_taxes()`` recomputes the
	totals. The second pass replaces the first rather than adding to it.
	"""

	def validate(self):
		super().validate()

		if not self.apply_tds or not self.tax_withholding_category:
			self.custom_wht_base_amount = 0
			return

		PrymagePaymentTaxWithholding(self).on_validate()
