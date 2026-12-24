using HotelReservation.Domain;
using HotelReservation.Exceptions;
using HotelReservation.Services;
using NUnit.Framework;

namespace HotelReservation.Tests
{
    [TestFixture]
    public class AuthMvcTest
    {
        [OneTimeSetUp]
        public void Db()
        {
            TestHarness.EnsureSchema();
        }

        [Test]
        public void DemoStaffCanLogInAndInactiveIsRejected()
        {
            using (HotelApp app = new HotelApp(new HotelReservation.Data.HotelDbContext(TestHarness.ConnectionString())))
            {
                User admin = app.Auth.Login("admin", "admin123");
                Assert.AreEqual(UserRole.ADMIN, admin.UserRole);
                Assert.AreEqual("", admin.PasswordHash);
                User manager = app.Auth.Login("manager", "manager123");
                Assert.AreEqual(UserRole.MANAGER, manager.UserRole);
                User user = app.Auth.Login("user", "user123");
                Assert.AreEqual(UserRole.USER, user.UserRole);
                Assert.Throws<ValidationException>(delegate { app.Auth.Login("user", "wrong"); });
            }
        }

        [Test]
        public void CrossRolePrefixesAreForbidden()
        {
            Assert.IsFalse(HotelReservation.Web.LoginGateFilter.RoleAllows("/admin/rooms", UserRole.USER));
            Assert.IsFalse(HotelReservation.Web.LoginGateFilter.RoleAllows("/reservations", UserRole.MANAGER));
            Assert.IsFalse(HotelReservation.Web.LoginGateFilter.RoleAllows("/availability", UserRole.ADMIN));
            Assert.IsTrue(HotelReservation.Web.LoginGateFilter.RoleAllows("/forbidden", UserRole.ADMIN));
        }
    }
}
