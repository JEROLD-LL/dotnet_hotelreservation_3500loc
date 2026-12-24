using System.Web.Mvc;
using HotelReservation.Domain;
using HotelReservation.Exceptions;
using HotelReservation.Services;

namespace HotelReservation.Controllers
{
    public class LoginController : HotelController
    {
        [HttpGet]
        [Route("login")]
        public ActionResult LoginForm()
        {
            return View("Login");
        }

        [HttpPost]
        [Route("login")]
        public ActionResult Login()
        {
            try
            {
                User user = App.Auth.Login(Form("username"), Form("password"));
                Session[AuthService.SESSION_USER] = user;
                return Redirect("/");
            }
            catch (ValidationException ex)
            {
                return RedirectWithError("/login", ex.Message);
            }
        }

        [HttpPost]
        [Route("logout")]
        public ActionResult Logout()
        {
            App.Auth.Logout();
            Session.Clear();
            Session.Abandon();
            return Redirect("/login");
        }
    }
}
