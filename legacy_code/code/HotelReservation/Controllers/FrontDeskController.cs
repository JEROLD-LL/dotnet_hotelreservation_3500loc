using System;
using System.Collections.Generic;
using System.Web.Mvc;
using HotelReservation.Domain;
using HotelReservation.Exceptions;

namespace HotelReservation.Controllers
{
    public class FrontDeskController : HotelController
    {
        [HttpGet]
        [Route("availability")]
        public ActionResult AvailabilityForm()
        {
            ViewBag.roomTypes = App.MasterData.ListRoomTypes();
            return View("~/Views/Availability/Index.cshtml");
        }

        [HttpPost]
        [Route("availability")]
        public ActionResult CheckAvailability()
        {
            try
            {
                long roomTypeId = FormLong("room_type_id").Value;
                DateTime checkIn = FormDate("check_in_date");
                DateTime checkOut = FormDate("check_out_date");
                List<Room> rooms = App.Availability.CheckAvailability(roomTypeId, checkIn, checkOut);
                List<RatePlan> plans = App.RatePlans.FindByRoomTypeId(roomTypeId);
                PricingBreakdown quote = null;
                if (plans.Count > 0)
                {
                    quote = App.Pricing.CalculateReservationPrice(roomTypeId, plans[0].RatePlanId, checkIn, checkOut);
                }
                ViewBag.rooms = rooms;
                ViewBag.ratePlans = plans;
                ViewBag.quote = quote;
                ViewBag.room_type_id = roomTypeId;
                ViewBag.check_in_date = checkIn.ToString("yyyy-MM-dd");
                ViewBag.check_out_date = checkOut.ToString("yyyy-MM-dd");
                ViewBag.guests = App.MasterData.ListGuests();
                ViewBag.roomTypes = App.MasterData.ListRoomTypes();
                return View("~/Views/Availability/Index.cshtml");
            }
            catch (ValidationException ex)
            {
                return RedirectWithError("/availability", ex.Message);
            }
        }

        [HttpPost]
        [Route("reservations")]
        public ActionResult CreateReservation()
        {
            try
            {
                Reservation created = App.ReservationsSvc.CreateReservation(
                    FormLong("guest_id").Value,
                    FormLong("room_id").Value,
                    FormLong("rate_plan_id").Value,
                    FormDate("check_in_date"),
                    FormDate("check_out_date"));
                return RedirectWithSuccess("/reservations", "Reservation created PENDING id=" + created.ReservationId);
            }
            catch (System.Exception ex)
            {
                return CatchDesk(ex, "/reservations");
            }
        }

        [HttpGet]
        [Route("reservations")]
        public ActionResult ListReservations()
        {
            ViewBag.reservations = App.Reservations.FindAll();
            return View("~/Views/Reservations/Index.cshtml");
        }

        [HttpGet]
        [Route("reservations/{reservation_id:long}")]
        public ActionResult ShowReservation(long reservation_id)
        {
            Reservation reservation = App.Reservations.FindById(reservation_id);
            if (reservation == null)
            {
                throw new ValidationException("Reservation not found");
            }
            ViewBag.reservation = reservation;
            ViewBag.invoice = App.Invoices.FindByReservationId(reservation_id);
            return View("~/Views/Reservations/Detail.cshtml");
        }

        [HttpPost]
        [Route("reservations/{reservation_id:long}/confirm")]
        public ActionResult Confirm(long reservation_id)
        {
            return RunState(reservation_id, delegate
            {
                App.ReservationsSvc.ConfirmReservation(reservation_id);
            }, "Confirmed");
        }

        [HttpPost]
        [Route("reservations/{reservation_id:long}/cancel")]
        public ActionResult Cancel(long reservation_id)
        {
            return RunState(reservation_id, delegate
            {
                App.ReservationsSvc.CancelReservation(reservation_id);
            }, "Cancelled");
        }

        [HttpPost]
        [Route("reservations/{reservation_id:long}/check-in")]
        public ActionResult CheckIn(long reservation_id)
        {
            return RunState(reservation_id, delegate
            {
                App.CheckIn.ProcessCheckIn(reservation_id);
            }, "Checked in");
        }

        [HttpPost]
        [Route("reservations/{reservation_id:long}/check-out")]
        public ActionResult CheckOut(long reservation_id)
        {
            try
            {
                Invoice invoice = App.CheckIn.ProcessCheckOut(reservation_id);
                return RedirectWithSuccess("/invoices/" + invoice.InvoiceId, "Checked out. invoice_id=" + invoice.InvoiceId);
            }
            catch (InvalidStateException ex)
            {
                return RedirectWithError("/reservations/" + reservation_id, ex.Message);
            }
            catch (ValidationException ex)
            {
                return RedirectWithError("/reservations/" + reservation_id, ex.Message);
            }
        }

        [HttpGet]
        [Route("invoices/{invoice_id:long}")]
        public ActionResult ShowInvoice(long invoice_id)
        {
            Invoice invoice = App.Invoices.FindById(invoice_id);
            if (invoice == null)
            {
                throw new ValidationException("Invoice not found");
            }
            ViewBag.invoice = invoice;
            ViewBag.lines = App.InvoiceLines.FindByInvoiceId(invoice_id);
            ViewBag.payments = App.Payments.FindByInvoiceId(invoice_id);
            ViewBag.remaining = App.Billing.RemainingBalance(invoice);
            return View("~/Views/Invoices/Detail.cshtml");
        }

        [HttpGet]
        [Route("invoices/{invoice_id:long}/print")]
        public ActionResult PrintInvoice(long invoice_id)
        {
            Invoice invoice = App.Invoices.FindById(invoice_id);
            if (invoice == null)
            {
                throw new ValidationException("Invoice not found");
            }
            ViewBag.invoice = invoice;
            ViewBag.lines = App.InvoiceLines.FindByInvoiceId(invoice_id);
            ViewBag.payments = App.Payments.FindByInvoiceId(invoice_id);
            ViewBag.remaining = App.Billing.RemainingBalance(invoice);
            return View("~/Views/Invoices/Print.cshtml");
        }

        [HttpPost]
        [Route("invoices/{invoice_id:long}/payments")]
        public ActionResult Pay(long invoice_id)
        {
            try
            {
                App.Billing.RecordPayment(invoice_id, decimal.Parse(Form("amount")), Form("payment_method"));
                return RedirectWithSuccess("/invoices/" + invoice_id, "Payment recorded SUCCESSFUL");
            }
            catch (System.Exception ex)
            {
                return CatchDesk(ex, "/invoices/" + invoice_id);
            }
        }

        [HttpGet]
        [Route("invoices/{invoice_id:long}/pdf")]
        public ActionResult Pdf(long invoice_id)
        {
            Invoice invoice = App.Invoices.FindById(invoice_id);
            if (invoice == null)
            {
                throw new ValidationException("Invoice not found");
            }
            List<InvoiceLineItem> lines = App.InvoiceLines.FindByInvoiceId(invoice_id);
            List<Payment> payments = App.Payments.FindByInvoiceId(invoice_id);
            byte[] pdf = App.Pdf.Generate(invoice, lines, payments);
            return File(pdf, "application/pdf", "invoice-" + invoice_id + ".pdf");
        }

        private ActionResult RunState(long reservationId, Action work, string ok)
        {
            try
            {
                work();
                return RedirectWithSuccess("/reservations/" + reservationId, ok);
            }
            catch (InvalidStateException ex)
            {
                return RedirectWithError("/reservations/" + reservationId, ex.Message);
            }
            catch (ValidationException ex)
            {
                return RedirectWithError("/reservations/" + reservationId, ex.Message);
            }
        }
    }
}
