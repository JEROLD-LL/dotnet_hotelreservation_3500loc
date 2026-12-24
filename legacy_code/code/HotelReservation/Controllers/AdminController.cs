using System;
using System.Web.Mvc;
using HotelReservation.Domain;
using HotelReservation.Exceptions;

namespace HotelReservation.Controllers
{
    public class AdminController : HotelController
    {
        [HttpGet]
        [Route("admin/room-types")]
        public ActionResult RoomTypes()
        {
            ViewBag.items = App.MasterData.ListRoomTypes();
            return View("RoomTypes");
        }

        [HttpPost]
        [Route("admin/room-types")]
        public ActionResult SaveRoomType()
        {
            try
            {
                long? id = FormLong("room_type_id");
                RoomType entity = id.HasValue ? App.RoomTypes.FindById(id.Value) : new RoomType();
                if (entity == null)
                {
                    entity = new RoomType();
                }
                entity.Name = Form("name");
                entity.Description = Form("description");
                entity.Capacity = int.Parse(Form("capacity"));
                entity.BaseRate = decimal.Parse(Form("base_rate"));
                App.MasterData.SaveRoomType(entity);
                return RedirectWithSuccess("/admin/room-types", "RoomType saved");
            }
            catch (ValidationException ex)
            {
                return RedirectWithError("/admin/room-types", ex.Message);
            }
        }

        [HttpGet]
        [Route("admin/rooms")]
        public ActionResult Rooms()
        {
            ViewBag.items = App.MasterData.ListRooms();
            ViewBag.roomTypes = App.MasterData.ListRoomTypes();
            ViewBag.statuses = Enum.GetNames(typeof(RoomStatus));
            return View("Rooms");
        }

        [HttpPost]
        [Route("admin/rooms")]
        public ActionResult SaveRoom()
        {
            try
            {
                long? id = FormLong("room_id");
                Room entity = id.HasValue ? App.Rooms.FindById(id.Value) : new Room();
                if (entity == null)
                {
                    entity = new Room();
                }
                long roomTypeId = FormLong("room_type_id").Value;
                RoomType type = App.RoomTypes.FindById(roomTypeId);
                if (type == null)
                {
                    throw new ValidationException("RoomType not found");
                }
                entity.RoomType = type;
                entity.RoomTypeId = type.RoomTypeId;
                entity.RoomNumber = Form("room_number");
                entity.Floor = int.Parse(Form("floor"));
                entity.RoomStatus = StatusCodec.ParseRoom(Form("room_status"));
                App.MasterData.SaveRoom(entity);
                return RedirectWithSuccess("/admin/rooms", "Room saved");
            }
            catch (System.Exception ex)
            {
                return CatchDesk(ex, "/admin/rooms");
            }
        }

        [HttpGet]
        [Route("admin/rate-plans")]
        public ActionResult RatePlans()
        {
            ViewBag.items = App.MasterData.ListRatePlans();
            ViewBag.roomTypes = App.MasterData.ListRoomTypes();
            return View("RatePlans");
        }

        [HttpPost]
        [Route("admin/rate-plans")]
        public ActionResult SaveRatePlan()
        {
            try
            {
                long? id = FormLong("rate_plan_id");
                RatePlan entity = id.HasValue ? App.RatePlans.FindById(id.Value) : new RatePlan();
                if (entity == null)
                {
                    entity = new RatePlan();
                }
                RoomType type = App.RoomTypes.FindById(FormLong("room_type_id").Value);
                if (type == null)
                {
                    throw new ValidationException("RoomType not found");
                }
                entity.RoomType = type;
                entity.RoomTypeId = type.RoomTypeId;
                entity.Name = Form("name");
                entity.Description = Form("description");
                entity.DiscountPercentage = decimal.Parse(Form("discount_percentage"));
                App.MasterData.SaveRatePlan(entity);
                return RedirectWithSuccess("/admin/rate-plans", "RatePlan saved");
            }
            catch (System.Exception ex)
            {
                return CatchDesk(ex, "/admin/rate-plans");
            }
        }

        [HttpGet]
        [Route("admin/seasonal-rates")]
        public ActionResult Seasonal()
        {
            ViewBag.items = App.MasterData.ListSeasonalRates();
            ViewBag.roomTypes = App.MasterData.ListRoomTypes();
            return View("SeasonalRates");
        }

        [HttpPost]
        [Route("admin/seasonal-rates")]
        public ActionResult SaveSeasonal()
        {
            try
            {
                long? id = FormLong("seasonal_rate_id");
                SeasonalRate entity = id.HasValue ? App.SeasonalRates.FindById(id.Value) : new SeasonalRate();
                if (entity == null)
                {
                    entity = new SeasonalRate();
                }
                RoomType type = App.RoomTypes.FindById(FormLong("room_type_id").Value);
                if (type == null)
                {
                    throw new ValidationException("RoomType not found");
                }
                entity.RoomType = type;
                entity.RoomTypeId = type.RoomTypeId;
                entity.StartDate = FormDate("start_date");
                entity.EndDate = FormDate("end_date");
                entity.RateMultiplier = decimal.Parse(Form("rate_multiplier"));
                App.MasterData.SaveSeasonalRate(entity);
                return RedirectWithSuccess("/admin/seasonal-rates", "SeasonalRate saved");
            }
            catch (System.Exception ex)
            {
                return CatchDesk(ex, "/admin/seasonal-rates");
            }
        }

        [HttpGet]
        [Route("admin/guests")]
        public ActionResult Guests()
        {
            ViewBag.items = App.MasterData.ListGuests();
            return View("Guests");
        }

        [HttpPost]
        [Route("admin/guests")]
        public ActionResult SaveGuest()
        {
            try
            {
                long? id = FormLong("guest_id");
                Guest entity = new Guest();
                if (id.HasValue)
                {
                    Guest existing = App.Guests.FindById(id.Value);
                    if (existing != null)
                    {
                        entity = existing;
                    }
                }
                entity.FirstName = Form("first_name");
                entity.LastName = Form("last_name");
                entity.Email = Form("email");
                entity.Phone = Form("phone");
                entity.Address = Form("address");
                App.MasterData.SaveGuest(entity);
                return RedirectWithSuccess("/admin/guests", "Guest saved");
            }
            catch (System.Exception ex)
            {
                return CatchDesk(ex, "/admin/guests");
            }
        }
    }
}
