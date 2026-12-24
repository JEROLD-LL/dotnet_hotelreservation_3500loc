using HotelReservation.Domain;
using HotelReservation.Web;
using NUnit.Framework;

namespace HotelReservation.Tests
{
    [TestFixture]
    public class LoginInterceptorTest
    {
        [Test]
        public void AdminSeesRoomsAndUsersOnly()
        {
            Assert.IsTrue(LoginGateFilter.RoleAllows("/", UserRole.ADMIN));
            Assert.IsTrue(LoginGateFilter.RoleAllows("/", UserRole.MANAGER));
            Assert.IsTrue(LoginGateFilter.RoleAllows("/", UserRole.USER));
            Assert.IsTrue(LoginGateFilter.RoleAllows("/help", UserRole.ADMIN));
            Assert.IsTrue(LoginGateFilter.RoleAllows("/admin/rooms", UserRole.ADMIN));
            Assert.IsTrue(LoginGateFilter.RoleAllows("/admin/users", UserRole.ADMIN));
            Assert.IsFalse(LoginGateFilter.RoleAllows("/reservations", UserRole.ADMIN));
            Assert.IsFalse(LoginGateFilter.RoleAllows("/admin/room-types", UserRole.ADMIN));
        }

        [Test]
        public void ManagerSeesPricingMasterDataOnly()
        {
            Assert.IsTrue(LoginGateFilter.RoleAllows("/admin/room-types", UserRole.MANAGER));
            Assert.IsTrue(LoginGateFilter.RoleAllows("/admin/seasonal-rates", UserRole.MANAGER));
            Assert.IsTrue(LoginGateFilter.RoleAllows("/admin/rate-plans", UserRole.MANAGER));
            Assert.IsFalse(LoginGateFilter.RoleAllows("/admin/rooms", UserRole.MANAGER));
            Assert.IsFalse(LoginGateFilter.RoleAllows("/reservations", UserRole.MANAGER));
            Assert.IsFalse(LoginGateFilter.RoleAllows("/api/availability", UserRole.MANAGER));
        }

        [Test]
        public void UserSeesFrontDeskOnly()
        {
            Assert.IsTrue(LoginGateFilter.RoleAllows("/reservations/1", UserRole.USER));
            Assert.IsTrue(LoginGateFilter.RoleAllows("/invoices/2/pdf", UserRole.USER));
            Assert.IsTrue(LoginGateFilter.RoleAllows("/availability", UserRole.USER));
            Assert.IsTrue(LoginGateFilter.RoleAllows("/admin/guests", UserRole.USER));
            Assert.IsTrue(LoginGateFilter.RoleAllows("/api/availability", UserRole.USER));
            Assert.IsFalse(LoginGateFilter.RoleAllows("/admin/users", UserRole.USER));
            Assert.IsFalse(LoginGateFilter.RoleAllows("/admin/room-types", UserRole.USER));
        }

        [Test]
        public void PublicPathsDoNotRequireARole()
        {
            Assert.IsTrue(LoginGateFilter.IsPublic("/login"));
            Assert.IsTrue(LoginGateFilter.IsPublic("/logout"));
            Assert.IsTrue(LoginGateFilter.IsPublic("/css/app.css"));
            Assert.IsTrue(LoginGateFilter.IsPublic("/js/app.js"));
            Assert.IsFalse(LoginGateFilter.IsPublic("/"));
            Assert.IsFalse(LoginGateFilter.IsPublic("/reservations"));
        }
    }
}
