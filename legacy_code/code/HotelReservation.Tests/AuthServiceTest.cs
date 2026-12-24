using HotelReservation.Exceptions;
using HotelReservation.Services;
using NUnit.Framework;

namespace HotelReservation.Tests
{
    [TestFixture]
    public class AuthServiceTest
    {
        [Test]
        public void HashPasswordIsSha256HexOfKnownDemoPasswords()
        {
            Assert.AreEqual("240be518fabd2724ddb6f04eeb1da5967448d7e831c08c8fa822809f74c720a9", AuthService.HashPassword("admin123"));
            Assert.AreEqual("866485796cfa8d7c0cf7111640205b83076433547577511d81f8030ae99ecea5", AuthService.HashPassword("manager123"));
            Assert.AreEqual("e606e38b0d8c19b24cf0ee3808183162ea7cd63ff7912dbb22b5e803286b4446", AuthService.HashPassword("user123"));
        }

        [Test]
        public void LoginRejectsEmptyCredentialsWithoutTouchingStore()
        {
            AuthService auth = new AuthService(null);
            Assert.Throws<ValidationException>(delegate { auth.Login("", "x"); });
            Assert.Throws<ValidationException>(delegate { auth.Login("user", ""); });
        }
    }
}
