using HotelReservation.Domain;
using HotelReservation.Exceptions;
using HotelReservation.Services;
using NUnit.Framework;

namespace HotelReservation.Tests
{
    [TestFixture]
    public class ReservationStateMachineTest
    {
        [Test]
        public void ConfirmRequiresPending()
        {
            Assert.AreEqual(BookingStatus.CONFIRMED, ReservationStateMachine.Confirm(BookingStatus.PENDING));
            Assert.Throws<InvalidStateException>(delegate
            {
                ReservationStateMachine.Confirm(BookingStatus.CONFIRMED);
            });
        }

        [Test]
        public void CancelAllowsPendingAndConfirmedOnly()
        {
            Assert.AreEqual(BookingStatus.CANCELLED, ReservationStateMachine.Cancel(BookingStatus.PENDING));
            Assert.AreEqual(BookingStatus.CANCELLED, ReservationStateMachine.Cancel(BookingStatus.CONFIRMED));
            Assert.Throws<InvalidStateException>(delegate
            {
                ReservationStateMachine.Cancel(BookingStatus.CHECKED_IN);
            });
            Assert.Throws<InvalidStateException>(delegate
            {
                ReservationStateMachine.Cancel(BookingStatus.CANCELLED);
            });
        }

        [Test]
        public void CheckInRequiresConfirmed()
        {
            Assert.AreEqual(BookingStatus.CHECKED_IN, ReservationStateMachine.CheckIn(BookingStatus.CONFIRMED));
            Assert.Throws<InvalidStateException>(delegate
            {
                ReservationStateMachine.CheckIn(BookingStatus.PENDING);
            });
        }

        [Test]
        public void CheckOutRequiresCheckedIn()
        {
            Assert.AreEqual(BookingStatus.CHECKED_OUT, ReservationStateMachine.CheckOut(BookingStatus.CHECKED_IN));
            Assert.Throws<InvalidStateException>(delegate
            {
                ReservationStateMachine.CheckOut(BookingStatus.CONFIRMED);
            });
        }

        [Test]
        public void ActiveOverlapStatusesMatchFr008()
        {
            Assert.IsTrue(ReservationStateMachine.IsActiveOverlapStatus(BookingStatus.PENDING));
            Assert.IsTrue(ReservationStateMachine.IsActiveOverlapStatus(BookingStatus.CONFIRMED));
            Assert.IsTrue(ReservationStateMachine.IsActiveOverlapStatus(BookingStatus.CHECKED_IN));
            Assert.IsFalse(ReservationStateMachine.IsActiveOverlapStatus(BookingStatus.CHECKED_OUT));
            Assert.IsFalse(ReservationStateMachine.IsActiveOverlapStatus(BookingStatus.CANCELLED));
        }
    }
}
