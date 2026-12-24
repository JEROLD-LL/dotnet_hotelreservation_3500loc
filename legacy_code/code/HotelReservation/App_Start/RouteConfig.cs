using System.Web.Mvc;
using System.Web.Routing;

namespace HotelReservation
{
    public class RouteConfig
    {
        public static void RegisterRoutes(RouteCollection routes)
        {
            routes.IgnoreRoute("{resource}.axd/{*pathInfo}");
            routes.IgnoreRoute("css/{*pathInfo}");
            routes.IgnoreRoute("js/{*pathInfo}");
            routes.MapMvcAttributeRoutes();
        }
    }

    public class FilterConfig
    {
        public static void RegisterGlobalFilters(GlobalFilterCollection filters)
        {
            filters.Add(new HandleErrorAttribute());
            filters.Add(new HotelReservation.Web.LoginGateFilter());
            filters.Add(new HotelReservation.Web.CurrentUserFilter());
            filters.Add(new HotelReservation.Web.DeskExceptionFilter());
        }
    }
}
