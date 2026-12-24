using System;
using HotelReservation.Exceptions;
using HotelReservation.Services;
using NUnit.Framework;

namespace HotelReservation.Tests
{
    [TestFixture]
    public class CanonicalValidatorsTest
    {
        [Test]
        public void StayDatesMustHaveCheckoutAfterCheckin()
        {
            CanonicalValidators.RequireStayDates(new DateTime(2026, 8, 22), new DateTime(2026, 8, 24));
            Assert.Throws<ValidationException>(delegate
            {
                CanonicalValidators.RequireStayDates(new DateTime(2026, 8, 24), new DateTime(2026, 8, 22));
            });
            Assert.Throws<ValidationException>(delegate
            {
                CanonicalValidators.RequireStayDates(new DateTime(2026, 8, 22), new DateTime(2026, 8, 22));
            });
        }

        [Test]
        public void ReservationOverlapMatchesLockedFormula()
        {
            DateTime existingIn = new DateTime(2026, 8, 22);
            DateTime existingOut = new DateTime(2026, 8, 24);
            Assert.IsTrue(CanonicalValidators.ReservationOverlap(existingIn, existingOut, new DateTime(2026, 8, 23), new DateTime(2026, 8, 25)));
            Assert.IsFalse(CanonicalValidators.ReservationOverlap(existingIn, existingOut, new DateTime(2026, 8, 24), new DateTime(2026, 8, 26)));
        }

        [Test]
        public void DiscountAndCapacityAndEmail()
        {
            CanonicalValidators.RequireDiscountPercent(10m);
            Assert.Throws<ValidationException>(delegate { CanonicalValidators.RequireDiscountPercent(101m); });
            CanonicalValidators.RequirePositiveCapacity(1);
            Assert.Throws<ValidationException>(delegate { CanonicalValidators.RequirePositiveCapacity(0); });
            CanonicalValidators.RequireEmail("ada@example.com");
            Assert.Throws<ValidationException>(delegate { CanonicalValidators.RequireEmail("no-at"); });
        }

        [Test]
        public void PaymentAmountAndMethod()
        {
            CanonicalValidators.RequirePositiveAmount(1m);
            Assert.Throws<ValidationException>(delegate { CanonicalValidators.RequirePositiveAmount(0m); });
            Assert.AreEqual("CASH", CanonicalValidators.RequirePaymentMethod(null));
            Assert.AreEqual("CARD", CanonicalValidators.RequirePaymentMethod(" CARD "));
        }

        [Test]
        public void NightsIsWholeDayDifference()
        {
            Assert.AreEqual(2, CanonicalValidators.Nights(new DateTime(2026, 8, 22), new DateTime(2026, 8, 24)));
        }
    }
}
