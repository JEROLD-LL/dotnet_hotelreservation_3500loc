using System.Web.Mvc;
using HotelReservation.Exceptions;

namespace HotelReservation.Web
{
    public class DeskExceptionFilter : IExceptionFilter
    {
        public void OnException(ExceptionContext filterContext)
        {
            System.Exception ex = filterContext.Exception;
            if (!(ex is InvalidStateException) && !(ex is ValidationException))
            {
                return;
            }
            filterContext.ExceptionHandled = true;
            string referer = filterContext.HttpContext.Request.Headers["Referer"];
            if (referer != null && filterContext.HttpContext.Request.HttpMethod == "POST")
            {
                filterContext.Controller.TempData["error"] = ex.Message;
                string path = System.Text.RegularExpressions.Regex.Replace(referer, "^https?://[^/]+", "");
                if (path.Contains("://"))
                {
                    path = "/";
                }
                filterContext.Result = new RedirectResult(path);
                return;
            }
            filterContext.Controller.ViewBag.error = ex.Message;
            filterContext.Result = new ViewResult
            {
                ViewName = "~/Views/Home/Error.cshtml",
                ViewData = filterContext.Controller.ViewData,
                TempData = filterContext.Controller.TempData
            };
        }
    }
}
