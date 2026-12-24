using System;
using System.Web.Mvc;
using HotelReservation.Domain;
using HotelReservation.Exceptions;
using HotelReservation.Services;

namespace HotelReservation.Controllers
{
    public abstract class HotelController : Controller
    {
        private HotelApp app;

        protected HotelController()
        {
            this.app = new HotelApp();
        }

        protected HotelController(HotelApp app)
        {
            this.app = app;
        }

        protected HotelApp App
        {
            get { return this.app; }
        }

        protected User CurrentStaff
        {
            get { return Session == null ? null : Session[AuthService.SESSION_USER] as User; }
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing && this.app != null)
            {
                this.app.Dispose();
            }
            base.Dispose(disposing);
        }

        protected ActionResult RedirectWithError(string url, string message)
        {
            TempData["error"] = message;
            return Redirect(url);
        }

        protected ActionResult RedirectWithSuccess(string url, string message)
        {
            TempData["success"] = message;
            return Redirect(url);
        }

        protected string Form(string name)
        {
            return Request[name];
        }

        protected long? FormLong(string name)
        {
            string text = Request[name];
            if (string.IsNullOrEmpty(text))
            {
                return null;
            }
            long value;
            if (long.TryParse(text, out value))
            {
                return value;
            }
            return null;
        }

        protected DateTime FormDate(string name)
        {
            return DateTime.Parse(Request[name]).Date;
        }

        protected ActionResult CatchDesk(System.Exception ex, string fallbackUrl)
        {
            if (ex is InvalidStateException || ex is ValidationException)
            {
                return RedirectWithError(fallbackUrl, ex.Message);
            }
            throw ex;
        }
    }
}
