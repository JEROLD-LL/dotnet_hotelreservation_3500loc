using System;
using System.Collections.Generic;
using System.Net;
using System.Web.Mvc;
using HotelReservation.Domain;
using HotelReservation.Exceptions;
using Newtonsoft.Json;
using Newtonsoft.Json.Converters;
using Newtonsoft.Json.Serialization;

namespace HotelReservation.Controllers
{
    public class HotelApiController : HotelController
    {
        private static readonly JsonSerializerSettings JsonSettings = CreateSettings();

        [HttpGet]
        [Route("api/availability")]
        public ActionResult Availability()
        {
            try
            {
                List<Room> rooms = App.Availability.CheckAvailability(
                    FormLong("room_type_id").Value,
                    FormDate("check_in_date"),
                    FormDate("check_out_date"));
                return JsonNet(rooms);
            }
            catch (ValidationException ex)
            {
                return ApiError(HttpStatusCode.BadRequest, "ValidationException", ex.Message);
            }
        }

        [HttpGet]
        [Route("api/price")]
        public ActionResult Price()
        {
            try
            {
                PricingBreakdown breakdown = App.Pricing.CalculateReservationPrice(
                    FormLong("room_type_id").Value,
                    FormLong("rate_plan_id").Value,
                    FormDate("check_in_date"),
                    FormDate("check_out_date"));
                return JsonNet(breakdown);
            }
            catch (ValidationException ex)
            {
                return ApiError(HttpStatusCode.BadRequest, "ValidationException", ex.Message);
            }
        }

        [HttpPost]
        [Route("api/reservations")]
        public ActionResult Create()
        {
            try
            {
                Reservation created = App.ReservationsSvc.CreateReservation(
                    FormLong("guest_id").Value,
                    FormLong("room_id").Value,
                    FormLong("rate_plan_id").Value,
                    FormDate("check_in_date"),
                    FormDate("check_out_date"));
                return JsonNet(created);
            }
            catch (ValidationException ex)
            {
                return ApiError(HttpStatusCode.BadRequest, "ValidationException", ex.Message);
            }
            catch (InvalidStateException ex)
            {
                return ApiError(HttpStatusCode.Conflict, "InvalidStateException", ex.Message);
            }
        }

        [HttpPost]
        [Route("api/reservations/{reservation_id:long}/confirm")]
        public ActionResult Confirm(long reservation_id)
        {
            return ApiState(delegate { return App.ReservationsSvc.ConfirmReservation(reservation_id); });
        }

        [HttpPost]
        [Route("api/reservations/{reservation_id:long}/cancel")]
        public ActionResult Cancel(long reservation_id)
        {
            return ApiState(delegate { return App.ReservationsSvc.CancelReservation(reservation_id); });
        }

        [HttpPost]
        [Route("api/reservations/{reservation_id:long}/check-in")]
        public ActionResult CheckIn(long reservation_id)
        {
            return ApiState(delegate { return App.CheckIn.ProcessCheckIn(reservation_id); });
        }

        [HttpPost]
        [Route("api/reservations/{reservation_id:long}/check-out")]
        public ActionResult CheckOut(long reservation_id)
        {
            try
            {
                return JsonNet(App.CheckIn.ProcessCheckOut(reservation_id));
            }
            catch (ValidationException ex)
            {
                return ApiError(HttpStatusCode.BadRequest, "ValidationException", ex.Message);
            }
            catch (InvalidStateException ex)
            {
                return ApiError(HttpStatusCode.Conflict, "InvalidStateException", ex.Message);
            }
        }

        [HttpPost]
        [Route("api/invoices/{invoice_id:long}/payments")]
        public ActionResult Pay(long invoice_id)
        {
            try
            {
                Payment payment = App.Billing.RecordPayment(
                    invoice_id, decimal.Parse(Form("amount")), Form("payment_method"));
                return JsonNet(payment);
            }
            catch (ValidationException ex)
            {
                return ApiError(HttpStatusCode.BadRequest, "ValidationException", ex.Message);
            }
            catch (InvalidStateException ex)
            {
                return ApiError(HttpStatusCode.Conflict, "InvalidStateException", ex.Message);
            }
        }

        private ActionResult ApiState(Func<Reservation> work)
        {
            try
            {
                return JsonNet(work());
            }
            catch (ValidationException ex)
            {
                return ApiError(HttpStatusCode.BadRequest, "ValidationException", ex.Message);
            }
            catch (InvalidStateException ex)
            {
                return ApiError(HttpStatusCode.Conflict, "InvalidStateException", ex.Message);
            }
        }

        private ActionResult JsonNet(object value)
        {
            string json = JsonConvert.SerializeObject(value, JsonSettings);
            return Content(json, "application/json");
        }

        private ActionResult ApiError(HttpStatusCode status, string error, string message)
        {
            Response.StatusCode = (int)status;
            Dictionary<string, string> body = new Dictionary<string, string>();
            body.Add("error", error);
            body.Add("message", message);
            return JsonNet(body);
        }

        private static JsonSerializerSettings CreateSettings()
        {
            JsonSerializerSettings settings = new JsonSerializerSettings();
            settings.ContractResolver = new CamelCasePropertyNamesContractResolver();
            settings.ReferenceLoopHandling = ReferenceLoopHandling.Ignore;
            settings.Converters.Add(new StringEnumConverter());
            settings.DateFormatString = "yyyy-MM-dd";
            return settings;
        }
    }
}
