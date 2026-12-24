using System;
using System.Collections.Generic;
using HotelReservation.Data;
using HotelReservation.Domain;
using HotelReservation.Exceptions;
using HotelReservation.Services;
using NUnit.Framework;

namespace HotelReservation.Tests
{
    [TestFixture]
    public class CanonicalWorkflowTest
    {
        private HotelApp app;
        private RoomType standard;
        private Room availableRoom;
        private Room occupiedRoom;
        private Room maintenanceRoom;
        private RatePlan rack;
        private Guest guest;
        private Guest guestTwo;
        private static int seq;

        [OneTimeSetUp]
        public void CreateDatabase()
        {
            TestHarness.EnsureSchema();
        }

        [SetUp]
        public void Seed()
        {
            TestHarness.ClearOperationalData();
            this.app = new HotelApp(new HotelDbContext(TestHarness.ConnectionString()));
            seq++;
            string tag = seq.ToString();
            this.standard = new RoomType();
            this.standard.Name = "Standard-" + tag;
            this.standard.Description = "Queen";
            this.standard.Capacity = 2;
            this.standard.BaseRate = 100.00m;
            this.standard = this.app.MasterData.SaveRoomType(this.standard);

            this.availableRoom = Room("A" + tag, RoomStatus.AVAILABLE);
            this.occupiedRoom = Room("O" + tag, RoomStatus.OCCUPIED);
            this.maintenanceRoom = Room("M" + tag, RoomStatus.MAINTENANCE);

            this.rack = new RatePlan();
            this.rack.RoomType = this.standard;
            this.rack.RoomTypeId = this.standard.RoomTypeId;
            this.rack.Name = "Rack-" + tag;
            this.rack.Description = "No discount";
            this.rack.DiscountPercentage = 0m;
            this.rack = this.app.MasterData.SaveRatePlan(this.rack);

            this.guest = Guest("Ada" + tag, "Lovelace");
            this.guestTwo = Guest("Grace" + tag, "Hopper");
            this.app.BusinessDate.SetClock(new DateTime(2026, 8, 22, 10, 0, 0, DateTimeKind.Utc));
        }

        [TearDown]
        public void DisposeApp()
        {
            if (this.app != null)
            {
                this.app.Dispose();
            }
        }

        [Test]
        public void OverlapRejectsActiveStay()
        {
            this.app.ReservationsSvc.CreateReservation(this.guest.GuestId, this.availableRoom.RoomId, this.rack.RatePlanId,
                new DateTime(2026, 8, 22), new DateTime(2026, 8, 24));
            Assert.Throws<ValidationException>(delegate
            {
                this.app.ReservationsSvc.CreateReservation(this.guestTwo.GuestId, this.availableRoom.RoomId,
                    this.rack.RatePlanId, new DateTime(2026, 8, 23), new DateTime(2026, 8, 25));
            });
        }

        [Test]
        public void OccupiedRoomCanBeBookedForNonOverlappingFutureStay()
        {
            this.app.ReservationsSvc.CreateReservation(this.guest.GuestId, this.occupiedRoom.RoomId, this.rack.RatePlanId,
                new DateTime(2026, 8, 10), new DateTime(2026, 8, 21));
            List<Room> rooms = this.app.Availability.CheckAvailability(this.standard.RoomTypeId,
                new DateTime(2026, 8, 22), new DateTime(2026, 8, 24));
            bool found = false;
            int i;
            for (i = 0; i < rooms.Count; i++)
            {
                if (rooms[i].RoomId == this.occupiedRoom.RoomId)
                {
                    found = true;
                }
            }
            Assert.IsTrue(found);
            Reservation created = this.app.ReservationsSvc.CreateReservation(this.guestTwo.GuestId, this.occupiedRoom.RoomId,
                this.rack.RatePlanId, new DateTime(2026, 8, 22), new DateTime(2026, 8, 24));
            Assert.AreEqual(BookingStatus.PENDING, created.BookingStatus);
        }

        [Test]
        public void MaintenanceRoomNeverOfferedOrBooked()
        {
            List<Room> rooms = this.app.Availability.CheckAvailability(this.standard.RoomTypeId,
                new DateTime(2026, 8, 22), new DateTime(2026, 8, 24));
            int i;
            for (i = 0; i < rooms.Count; i++)
            {
                Assert.AreNotEqual(this.maintenanceRoom.RoomId, rooms[i].RoomId);
            }
            Assert.Throws<ValidationException>(delegate
            {
                this.app.ReservationsSvc.CreateReservation(this.guest.GuestId, this.maintenanceRoom.RoomId,
                    this.rack.RatePlanId, new DateTime(2026, 8, 22), new DateTime(2026, 8, 24));
            });
        }

        [Test]
        public void ConfirmCancelAndIllegalTransitionsThrowInvalidStateException()
        {
            Reservation pending = this.app.ReservationsSvc.CreateReservation(this.guest.GuestId, this.availableRoom.RoomId,
                this.rack.RatePlanId, new DateTime(2026, 8, 22), new DateTime(2026, 8, 24));
            Assert.Throws<InvalidStateException>(delegate
            {
                this.app.CheckIn.ProcessCheckIn(pending.ReservationId);
            });
            Reservation confirmed = this.app.ReservationsSvc.ConfirmReservation(pending.ReservationId);
            Assert.AreEqual(BookingStatus.CONFIRMED, confirmed.BookingStatus);
            Assert.Throws<InvalidStateException>(delegate
            {
                this.app.ReservationsSvc.ConfirmReservation(confirmed.ReservationId);
            });
            Reservation cancelled = this.app.ReservationsSvc.CancelReservation(confirmed.ReservationId);
            Assert.AreEqual(BookingStatus.CANCELLED, cancelled.BookingStatus);
            Assert.Throws<InvalidStateException>(delegate
            {
                this.app.ReservationsSvc.CancelReservation(cancelled.ReservationId);
            });
        }

        [Test]
        public void CheckInRequiresAvailableRoomAndBusinessDateWindow()
        {
            Reservation reservation = this.app.ReservationsSvc.CreateReservation(this.guest.GuestId, this.availableRoom.RoomId,
                this.rack.RatePlanId, new DateTime(2026, 8, 22), new DateTime(2026, 8, 24));
            this.app.ReservationsSvc.ConfirmReservation(reservation.ReservationId);
            this.app.BusinessDate.SetClock(new DateTime(2026, 8, 21, 10, 0, 0, DateTimeKind.Utc));
            Assert.Throws<InvalidStateException>(delegate
            {
                this.app.CheckIn.ProcessCheckIn(reservation.ReservationId);
            });
            this.app.BusinessDate.SetClock(new DateTime(2026, 8, 22, 10, 0, 0, DateTimeKind.Utc));
            Reservation inHouse = this.app.CheckIn.ProcessCheckIn(reservation.ReservationId);
            Assert.AreEqual(BookingStatus.CHECKED_IN, inHouse.BookingStatus);
            Assert.AreEqual(RoomStatus.OCCUPIED, this.app.Rooms.FindById(this.availableRoom.RoomId).RoomStatus);
        }

        [Test]
        public void CheckOutCreatesSingleInvoiceAndSecondCallFails()
        {
            Reservation reservation = StayCheckedIn();
            Invoice invoice = this.app.CheckIn.ProcessCheckOut(reservation.ReservationId);
            Assert.AreEqual(InvoiceStatus.UNPAID, invoice.InvoiceStatus);
            Assert.AreEqual(reservation.ReservationId, invoice.ReservationId);
            Assert.IsTrue(invoice.LineItems.Count >= 2);
            List<InvoiceLineItem> lines = new List<InvoiceLineItem>(invoice.LineItems);
            string lastDesc = lines[lines.Count - 1].Description;
            Assert.AreEqual("Tax", lastDesc);
            Assert.Throws<InvalidStateException>(delegate
            {
                this.app.Billing.GenerateInvoice(reservation.ReservationId);
            });
            Assert.AreEqual(RoomStatus.AVAILABLE, this.app.Rooms.FindById(this.availableRoom.RoomId).RoomStatus);
        }

        [Test]
        public void PaymentPartialThenPaid()
        {
            Invoice invoice = this.app.CheckIn.ProcessCheckOut(StayCheckedIn().ReservationId);
            decimal remaining = this.app.Billing.RemainingBalance(invoice);
            decimal half = PricingBreakdown.Round2(remaining / 2m);
            Payment first = this.app.Billing.RecordPayment(invoice.InvoiceId, half, "CASH");
            Assert.AreEqual(PaymentStatus.SUCCESSFUL, first.PaymentStatus);
            Assert.AreEqual(InvoiceStatus.PARTIALLY_PAID, this.app.Invoices.FindById(invoice.InvoiceId).InvoiceStatus);
            decimal rest = this.app.Billing.RemainingBalance(this.app.Invoices.FindById(invoice.InvoiceId));
            Payment second = this.app.Billing.RecordPayment(invoice.InvoiceId, rest, "CARD");
            Assert.AreEqual(PaymentStatus.SUCCESSFUL, second.PaymentStatus);
            Assert.AreEqual(0, this.app.Billing.RemainingBalance(this.app.Invoices.FindById(invoice.InvoiceId)).CompareTo(0m));
            Assert.AreEqual(InvoiceStatus.PAID, this.app.Invoices.FindById(invoice.InvoiceId).InvoiceStatus);
        }

        [Test]
        public void OverpayInsertsNoPaymentRow()
        {
            Invoice invoice = this.app.CheckIn.ProcessCheckOut(StayCheckedIn().ReservationId);
            int before = this.app.Payments.FindByInvoiceId(invoice.InvoiceId).Count;
            decimal tooMuch = invoice.TotalAmount + 10.00m;
            Assert.Throws<ValidationException>(delegate
            {
                this.app.Billing.RecordPayment(invoice.InvoiceId, tooMuch, "CARD");
            });
            int after = this.app.Payments.FindByInvoiceId(invoice.InvoiceId).Count;
            Assert.AreEqual(before, after);
            Assert.AreEqual(InvoiceStatus.UNPAID, this.app.Invoices.FindById(invoice.InvoiceId).InvoiceStatus);
        }

        [Test]
        public void PricingUsesTaxTenPercentAndAverageNightlyRate()
        {
            PricingBreakdown breakdown = this.app.Pricing.CalculateReservationPrice(
                this.standard.RoomTypeId, this.rack.RatePlanId,
                new DateTime(2026, 8, 22), new DateTime(2026, 8, 24));
            Assert.AreEqual(2, breakdown.Nights);
            Assert.AreEqual(200.00m, breakdown.Subtotal);
            Assert.AreEqual(20.00m, breakdown.TaxAmount);
            Assert.AreEqual(220.00m, breakdown.TotalAmount);
            Assert.AreEqual(100.00m, breakdown.NightlyRate);
        }

        [Test]
        public void SeasonalWindowsMustNotOverlapOnPersist()
        {
            SeasonalRate a = new SeasonalRate();
            a.RoomType = this.standard;
            a.RoomTypeId = this.standard.RoomTypeId;
            a.StartDate = new DateTime(2026, 12, 20);
            a.EndDate = new DateTime(2026, 12, 31);
            a.RateMultiplier = 1.25m;
            this.app.MasterData.SaveSeasonalRate(a);
            SeasonalRate b = new SeasonalRate();
            b.RoomType = this.standard;
            b.RoomTypeId = this.standard.RoomTypeId;
            b.StartDate = new DateTime(2026, 12, 25);
            b.EndDate = new DateTime(2027, 1, 2);
            b.RateMultiplier = 1.40m;
            Assert.Throws<ValidationException>(delegate
            {
                this.app.MasterData.SaveSeasonalRate(b);
            });
        }

        [Test]
        public void PdfDoesNotInsertASecondInvoice()
        {
            Invoice invoice = this.app.CheckIn.ProcessCheckOut(StayCheckedIn().ReservationId);
            int before = this.app.Invoices.FindAll().Count;
            byte[] pdf = this.app.Pdf.Generate(
                this.app.Invoices.FindById(invoice.InvoiceId),
                this.app.InvoiceLines.FindByInvoiceId(invoice.InvoiceId),
                this.app.Payments.FindByInvoiceId(invoice.InvoiceId));
            Assert.IsTrue(pdf.Length > 100);
            Assert.AreEqual(before, this.app.Invoices.FindAll().Count);
        }

        private Reservation StayCheckedIn()
        {
            Reservation reservation = this.app.ReservationsSvc.CreateReservation(this.guest.GuestId, this.availableRoom.RoomId,
                this.rack.RatePlanId, new DateTime(2026, 8, 22), new DateTime(2026, 8, 24));
            this.app.ReservationsSvc.ConfirmReservation(reservation.ReservationId);
            this.app.BusinessDate.SetClock(new DateTime(2026, 8, 22, 10, 0, 0, DateTimeKind.Utc));
            return this.app.CheckIn.ProcessCheckIn(reservation.ReservationId);
        }

        private Room Room(string number, RoomStatus status)
        {
            Room room = new Room();
            room.RoomType = this.standard;
            room.RoomTypeId = this.standard.RoomTypeId;
            room.RoomNumber = number;
            room.Floor = 1;
            room.RoomStatus = status;
            return this.app.MasterData.SaveRoom(room);
        }

        private Guest Guest(string first, string last)
        {
            Guest g = new Guest();
            g.FirstName = first;
            g.LastName = last;
            g.Email = first.ToLowerInvariant() + "@example.com";
            g.Phone = "555";
            g.Address = "1 Main";
            return this.app.MasterData.SaveGuest(g);
        }
    }
}
