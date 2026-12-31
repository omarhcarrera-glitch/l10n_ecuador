# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.
#
# Copyright 2026 Somatech.dev
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).

"""
ATS (Anexo Transaccional Simplificado) wizard - SRI monthly return.

Structure generated (per SRS_MODULE_09_L10N_EC_REPORTS.md section 3.1):
  compras (+air, retenciones IVA, pagoExterior, formasDePago),
  ventas, ventasEstablecimiento, anulados, exportaciones, retenciones.

Validation REQ-ATS-001 runs before generation; errors are shown in the
wizard and generation can be forced explicitly.
"""

import base64
import os

from lxml import etree


from odoo import models, fields, api, _
from odoo.exceptions import UserError

from .. import report_lib as lib


class L10nEcAtsWizard(models.TransientModel):
    _name = "l10n_ec.ats.wizard"
    _inherit = ["l10n.ec.report.common"]
    _description = "Anexo Transaccional Simplificado (ATS) Wizard"

    date_month = fields.Selection(
        [
            ("01", "Enero"), ("02", "Febrero"), ("03", "Marzo"),
            ("04", "Abril"), ("05", "Mayo"), ("06", "Junio"),
            ("07", "Julio"), ("08", "Agosto"), ("09", "Septiembre"),
            ("10", "Octubre"), ("11", "Noviembre"), ("12", "Diciembre"),
        ],
        string="Mes",
        required=True,
        default=lambda self: fields.Date.context_today(self).strftime("%m"),
    )
    date_year = fields.Char(
        string="Año",
        required=True,
        default=lambda self: fields.Date.context_today(self).strftime("%Y"),
    )
    company_id = fields.Many2one(
        "res.company",
        string="Compañía",
        required=True,
        default=lambda self: self.env.company,
    )

    validation_errors = fields.Text("Validaciones (REQ-ATS-001)", readonly=True)
    validation_passed = fields.Boolean(default=False, readonly=True)
    validated_month = fields.Char(readonly=True)
    validated_year = fields.Char(readonly=True)
    validated_company_id = fields.Many2one("res.company", readonly=True)
    xml_data = fields.Binary("ATS XML", readonly=True)
    xml_filename = fields.Char(string="Nombre del archivo", readonly=True)

    @api.onchange("date_month", "date_year", "company_id")
    def _onchange_validation_inputs(self):
        self.validation_passed = False
        self.validation_errors = False
        self.validated_month = False
        self.validated_year = False
        self.validated_company_id = False
        self.xml_data = False
        self.xml_filename = False

    def _period(self):
        """Return the first and last day of the selected month."""
        from datetime import timedelta

        self.ensure_one()
        try:
            date_start, next_month = lib.month_bounds(
                self.date_year, self.date_month
            )
        except (TypeError, ValueError):
            raise UserError(_("El año o mes seleccionado no es válido."))

        return date_start, next_month - timedelta(days=1)

    def _num_estab(self, company):
        """Get the SRI establishment code from the company's sales journal."""
        journal = self.env["account.journal"].search(
            [
                ("company_id", "=", company.id),
                ("type", "=", "sale"),
                ("l10n_ec_entity", "!=", False),
            ],
            order="sequence, id",
            limit=1,
        )
        if not journal:
            raise UserError(
                _("No existe un diario de ventas con establecimiento SRI configurado para la compañía %s.")
                % company.display_name
            )
        return journal.l10n_ec_entity

    def _ats_payload(self):
        """Full ATS structure via report_lib (pure python, tested)."""
        self.ensure_one()
        date_start, date_end = self._period()
        company = self.company_id

        ventas_rows = [
            lib.invoice_report_row(r)
            for r in self._sales_rows(date_start, date_end, company)
        ]
        compras_rows = [
            lib.invoice_report_row(r)
            for r in self._purchase_rows(date_start, date_end, company)
        ]
        retentions = self._retention_flat_rows(date_start, date_end, company)
        retentions_by_invoice = {}
        for retention in retentions:
            invoice_id = retention.get("invoice_id")
            if invoice_id:
                retentions_by_invoice.setdefault(invoice_id, []).append(retention)
        for row in compras_rows:
            row["retentions"] = retentions_by_invoice.get(row.get("id"), [])
        export_rows = [r for r in ventas_rows if r["is_export"]]
        cancelled = self._cancelled_rows(date_start, date_end, company)

        header = {
            "year": self.date_year,
            "month": self.date_month,
            "entity": self._num_estab(company),
            "company_name": company.name or "",
            "vat": company.vat or "",
        }
        return lib.ats_build(
            header, ventas_rows, compras_rows, cancelled, retentions,
            export_rows,
        )

    def action_validate(self):
        """Run REQ-ATS-001 validations without generating."""
        self.ensure_one()
        payload = self._ats_payload()
        errors = payload["errors"]
        if errors:
            self.validation_errors = _("Se encontraron %s errores en el ATS:") % len(errors) + "\n\n" + "\n".join("%s. %s" % (i, msg) for i, msg in enumerate(errors, 1))
        else:
            self.validation_errors = _("VALIDACIÓN CORRECTA: no se encontraron errores.")
        self.validation_passed = not bool(payload["errors"])
        self.validated_month = self.date_month
        self.validated_year = self.date_year
        self.validated_company_id = self.company_id
        self.xml_data = False
        self.xml_filename = False
        return self._reopen()

    def action_generate_ats(self):
        self.ensure_one()

        if not self.validation_passed or (
            self.validated_month != self.date_month
            or self.validated_year != self.date_year
            or self.validated_company_id != self.company_id
        ):
            raise UserError(_("Run a successful validation before generating the ATS XML."))

        payload = self._ats_payload()
        errors = payload["errors"]

        if errors:
            self.validation_errors = (
                _("Se encontraron %s errores en el ATS:") % len(errors)
                + "\n\n"
                + "\n".join(
                    "%s. %s" % (i, msg)
                    for i, msg in enumerate(errors, 1)
                )
            )
            self.validation_passed = False
            self.xml_data = False
            self.xml_filename = False
            return self._reopen()

        xml_bytes = self._render_xml(payload)
        self.xml_data = base64.b64encode(xml_bytes)
        self.xml_filename = "ATS-%s-%s.xml" % (
            self.date_year,
            self.date_month,
        )
        return self._reopen()

    def _render_xml(self, payload):
        values = {
            "wizard": self,
            "company": self.company_id,
            "header": payload["header"],
            "compras": payload["compras"],
            "ventas": payload["ventas"],
            "ventas_establecimiento": payload["ventas_establecimiento"],
            "anulados": payload["anulados"],
            "exportaciones": payload["exportaciones"],
            "retenciones": payload["retenciones"],
            "total_ventas": payload["total_ventas"],
            "format_float": lambda value, precision=2: (
                "%." + str(int(precision)) + "f"
            ) % float(value or 0.0),
        }
        xml_body = self.env["ir.qweb"]._render(
            "l10n_ec_reports.l10n_ec_ats_xml", values
        )
        xml_bytes = xml_body if isinstance(xml_body, bytes) else xml_body.encode("utf-8")
        parser = etree.XMLParser(remove_blank_text=True)
        root = etree.fromstring(xml_bytes, parser)
        if root.tag != "iva":
            raise UserError(_("El XML del ATS generado tiene un elemento raíz no válido."))

        xsd_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)), "data", "ats_sri.xsd"
        )
        if not xsd_path:
            raise UserError(_("No se encontró el archivo de esquema XSD del ATS."))

        try:
            schema_doc = etree.parse(xsd_path)
            schema = etree.XMLSchema(schema_doc)
            schema.assertValid(root)
        except etree.DocumentInvalid:
            details = "\n".join(
                str(error) for error in schema.error_log
            )
            raise UserError(
                _("The generated ATS XML does not comply with ats_sri.xsd:\n%s")
                % details
            )
        except (OSError, etree.LxmlError) as exc:
            raise UserError(
                _("Could not validate ATS XML against ats_sri.xsd: %s")
                % str(exc)
            )

        return etree.tostring(
            root,
            encoding="UTF-8",
            xml_declaration=True,
            pretty_print=True,
        )

    def _reopen(self):
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "view_mode": "form",
            "res_id": self.id,
            "target": "new",
        }

    # ------------------------------------------------------------------
    # Form shortcuts (delegate to the real forms wizard)
    # ------------------------------------------------------------------
    def _print_form(self, form_code):
        self.ensure_one()
        date_start, date_end = self._period()
        wizard = self.env["l10n_ec.form.wizard"].create(
            {
                "form": form_code,
                "date_from": date_start,
                "date_to": date_end,
                "company_id": self.company_id.id,
            }
        )
        return wizard.action_print()

    def action_print_form103(self):
        return self._print_form("103")

    def action_print_form104(self):
        return self._print_form("104")


def company_vat(company):
    return company.vat or "NA"
