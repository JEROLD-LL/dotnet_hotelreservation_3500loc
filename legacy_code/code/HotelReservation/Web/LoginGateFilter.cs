using System.Configuration;
using System.Web;
using System.Web.Mvc;
using HotelReservation.Domain;
using HotelReservation.Services;

namespace HotelReservation.Web
{
    public class LoginGateFilter : ActionFilterAttribute
    {
        public override void OnActionExecuting(ActionExecutingContext filterContext)
        {
            bool authEnabled = true;
            string setting = ConfigurationManager.AppSettings["hotel.auth.enabled"];
            if (setting != null && setting.Equals("false", System.StringComparison.OrdinalIgnoreCase))
            {
                authEnabled = false;
            }
            if (!authEnabled)
            {
                return;
            }
            HttpRequestBase request = filterContext.HttpContext.Request;
            string path = request.Path;
            string context = request.ApplicationPath;
            if (context != null && context != "/" && path.StartsWith(context))
            {
                path = path.Substring(context.Length);
            }
            int semi = path.IndexOf(';');
            if (semi >= 0)
            {
                path = path.Substring(0, semi);
            }
            if (string.IsNullOrEmpty(path))
            {
                path = "/";
            }
            if (IsPublic(path))
            {
                return;
            }
            HttpSessionStateBase session = filterContext.HttpContext.Session;
            User user = session == null ? null : session[AuthService.SESSION_USER] as User;
            if (user == null || string.IsNullOrEmpty(user.UserRoleCode))
            {
                filterContext.Result = new RedirectResult(AppendContext(context, "/login"));
                return;
            }
            if (!RoleAllows(path, user.UserRole))
            {
                filterContext.Result = new RedirectResult(AppendContext(context, "/forbidden"));
            }
        }

        public static bool IsPublic(string path)
        {
            return path == "/login"
                || path == "/logout"
                || path == "/error"
                || path.StartsWith("/css/")
                || path.StartsWith("/js/")
                || path.StartsWith("/h2-console");
        }

        public static bool RoleAllows(string path, UserRole role)
        {
            if (path == "/" || path == "/logout" || path == "/forbidden" || path == "/help")
            {
                return true;
            }
            if (role == UserRole.ADMIN)
            {
                return path.StartsWith("/admin/rooms") || path.StartsWith("/admin/users");
            }
            if (role == UserRole.MANAGER)
            {
                return path.StartsWith("/admin/room-types")
                    || path.StartsWith("/admin/rate-plans")
                    || path.StartsWith("/admin/seasonal-rates");
            }
            if (role == UserRole.USER)
            {
                return path.StartsWith("/availability")
                    || path.StartsWith("/reservations")
                    || path.StartsWith("/admin/guests")
                    || path.StartsWith("/invoices")
                    || path.StartsWith("/api/");
            }
            return false;
        }

        private static string AppendContext(string context, string path)
        {
            if (string.IsNullOrEmpty(context) || context == "/")
            {
                return path;
            }
            return context.TrimEnd('/') + path;
        }
    }

    public class CurrentUserFilter : ActionFilterAttribute
    {
        public override void OnActionExecuting(ActionExecutingContext filterContext)
        {
            HttpSessionStateBase session = filterContext.HttpContext.Session;
            User user = session == null ? null : session[AuthService.SESSION_USER] as User;
            filterContext.Controller.ViewBag.currentUser = user;
            filterContext.Controller.ViewBag.success = filterContext.Controller.TempData["success"];
            filterContext.Controller.ViewBag.error = filterContext.Controller.TempData["error"];
        }
    }
}
