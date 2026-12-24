using System;
using System.Web;
using System.Web.Mvc;
using System.Web.Routing;
using HotelReservation.Data;

namespace HotelReservation
{
    public class MvcApplication : HttpApplication
    {
        protected void Application_Start()
        {
            AreaRegistration.RegisterAllAreas();
            FilterConfig.RegisterGlobalFilters(GlobalFilters.Filters);
            RouteConfig.RegisterRoutes(RouteTable.Routes);
            ViewEngines.Engines.Clear();
            RazorViewEngine engine = new RazorViewEngine();
            engine.ViewLocationFormats = new string[]
            {
                "~/Views/{1}/{0}.cshtml",
                "~/Views/Shared/{0}.cshtml"
            };
            engine.PartialViewLocationFormats = engine.ViewLocationFormats;
            ViewEngines.Engines.Add(engine);
            SchemaBootstrap.EnsureCreatedAndSeeded();
        }

        protected void Application_Error()
        {
            Exception ex = Server.GetLastError();
            if (ex != null)
            {
                System.Diagnostics.Trace.TraceError("Unhandled: " + ex);
            }
        }
    }
}
