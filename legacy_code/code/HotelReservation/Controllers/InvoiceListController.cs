using System.Collections.Generic;
using System.Web.Mvc;
using HotelReservation.Domain;

namespace HotelReservation.Controllers
{
    public class InvoiceListController : HotelController
    {
        [HttpGet]
        [Route("invoices")]
        public ActionResult List()
        {
            List<Invoice> invoices = App.Invoices.FindAll();
            List<InvoiceRow> rows = new List<InvoiceRow>();
            int i;
            for (i = 0; i < invoices.Count; i++)
            {
                Invoice invoice = invoices[i];
                InvoiceRow row = new InvoiceRow();
                row.Invoice = invoice;
                row.Remaining = App.Billing.RemainingBalance(invoice);
                rows.Add(row);
            }
            ViewBag.rows = rows;
            return View("~/Views/Invoices/Index.cshtml");
        }
    }

    public class InvoiceRow
    {
        public Invoice Invoice { get; set; }
        public decimal Remaining { get; set; }
    }
}
