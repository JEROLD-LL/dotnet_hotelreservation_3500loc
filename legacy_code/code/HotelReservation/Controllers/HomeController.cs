using System.Web.Mvc;
using HotelReservation.Domain;

namespace HotelReservation.Controllers
{
    public class HomeController : HotelController
    {
        [HttpGet]
        [Route("")]
        public ActionResult Index()
        {
            User user = CurrentStaff;
            if (user != null && user.UserRole == UserRole.ADMIN)
            {
                return View("HomeAdmin");
            }
            if (user != null && user.UserRole == UserRole.MANAGER)
            {
                return View("HomeManager");
            }
            ViewBag.roomTypes = App.MasterData.ListRoomTypes();
            ViewBag.guests = App.MasterData.ListGuests();
            ViewBag.reservations = App.Reservations.FindAll();
            return View("Index");
        }

        [HttpGet]
        [Route("forbidden")]
        public ActionResult Forbidden()
        {
            return View("Forbidden");
        }

        [HttpGet]
        [Route("error")]
        public ActionResult ErrorPage()
        {
            return View("Error");
        }
    }
}
