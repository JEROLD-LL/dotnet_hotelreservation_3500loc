using System.Web.Mvc;
using HotelReservation.Domain;
using HotelReservation.Exceptions;
using HotelReservation.Services;

namespace HotelReservation.Controllers
{
    public class UserAdminController : HotelController
    {
        [HttpGet]
        [Route("admin/users")]
        public ActionResult List()
        {
            ViewBag.items = App.Users.FindAll();
            ViewBag.roles = System.Enum.GetNames(typeof(UserRole));
            return View("~/Views/Admin/Users.cshtml");
        }

        [HttpPost]
        [Route("admin/users")]
        public ActionResult Save()
        {
            try
            {
                long? id = FormLong("user_id");
                User entity = id.HasValue ? App.Users.FindById(id.Value) : new User();
                if (entity == null)
                {
                    entity = new User();
                }
                entity.Username = Form("username").Trim();
                entity.DisplayName = Form("display_name").Trim();
                entity.UserRole = StatusCodec.ParseRole(Form("user_role"));
                entity.Active = Form("active") != null;
                string password = Form("password");
                if (!string.IsNullOrEmpty(password) && password.Trim().Length > 0)
                {
                    entity.PasswordHash = AuthService.HashPassword(password);
                }
                else if (entity.UserId == 0)
                {
                    throw new ValidationException("password is required for a new User");
                }
                App.Users.Save(entity);
                return RedirectWithSuccess("/admin/users", "User saved");
            }
            catch (System.Exception ex)
            {
                return CatchDesk(ex, "/admin/users");
            }
        }
    }
}
