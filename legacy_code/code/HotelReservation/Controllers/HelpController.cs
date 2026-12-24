using System.Web.Mvc;

namespace HotelReservation.Controllers
{
    public class HelpController : HotelController
    {
        [HttpGet]
        [Route("help")]
        public ActionResult Index()
        {
            return View("Ops");
        }
    }
}
