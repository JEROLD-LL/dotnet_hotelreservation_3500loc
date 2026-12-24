using System;
using System.Collections.Generic;
using System.Data.Entity;
using System.Linq;
using HotelReservation.Data;
using HotelReservation.Domain;

namespace HotelReservation.Repositories
{
    public class ReservationRepository
    {
        private readonly HotelDbContext db;

        public ReservationRepository(HotelDbContext db)
        {
            this.db = db;
        }

        public Reservation FindById(long reservationId)
        {
            return this.db.Reservations
                .Include("Guest")
                .Include("Room")
                .Include("Room.RoomType")
                .Include("RatePlan")
                .FirstOrDefault(r => r.ReservationId == reservationId);
        }

        public List<Reservation> FindAll()
        {
            return this.db.Reservations
                .Include("Guest")
                .Include("Room")
                .Include("Room.RoomType")
                .Include("RatePlan")
                .OrderByDescending(r => r.ReservationId)
                .ToList();
        }

        public List<Reservation> FindByRoomIdAndBookingStatusIn(long roomId, IList<BookingStatus> statuses)
        {
            List<string> codes = Codes(statuses);
            return this.db.Reservations
                .Where(r => r.RoomId == roomId && codes.Contains(r.BookingStatusCode))
                .ToList();
        }

        public List<Reservation> LockOverlapping(long roomId, DateTime checkInDate, DateTime checkOutDate, IList<BookingStatus> statuses)
        {
            string inList = QuotedCodes(statuses);
            string sql =
                "SELECT reservation_id AS ReservationId, guest_id AS GuestId, room_id AS RoomId, rate_plan_id AS RatePlanId, " +
                "check_in_date AS CheckInDate, check_out_date AS CheckOutDate, booking_status AS BookingStatusCode, " +
                "nightly_rate AS NightlyRate, total_amount AS TotalAmount, version AS Version " +
                "FROM dbo.Reservation WITH (UPDLOCK, ROWLOCK) " +
                "WHERE room_id = @p0 " +
                "AND booking_status IN (" + inList + ") " +
                "AND check_in_date < @p2 " +
                "AND check_out_date > @p1";
            return this.db.Reservations.SqlQuery(sql, roomId, checkInDate.Date, checkOutDate.Date).ToList();
        }

        public Reservation Save(Reservation entity)
        {
            if (entity.ReservationId == 0)
            {
                this.db.Reservations.Add(entity);
            }
            else
            {
                entity.Version = entity.Version + 1;
            }
            this.db.SaveChanges();
            return entity;
        }

        private static List<string> Codes(IList<BookingStatus> statuses)
        {
            List<string> codes = new List<string>();
            int i;
            for (i = 0; i < statuses.Count; i++)
            {
                codes.Add(StatusCodec.Code(statuses[i]));
            }
            return codes;
        }

        private static string QuotedCodes(IList<BookingStatus> statuses)
        {
            List<string> parts = new List<string>();
            int i;
            for (i = 0; i < statuses.Count; i++)
            {
                parts.Add("'" + StatusCodec.Code(statuses[i]).Replace("'", "''") + "'");
            }
            return string.Join(",", parts.ToArray());
        }
    }

    public class InvoiceRepository
    {
        private readonly HotelDbContext db;

        public InvoiceRepository(HotelDbContext db)
        {
            this.db = db;
        }

        public Invoice FindById(long invoiceId)
        {
            return this.db.Invoices
                .Include("Reservation")
                .Include("Reservation.Guest")
                .Include("Reservation.Room")
                .Include("Reservation.Room.RoomType")
                .Include("Reservation.RatePlan")
                .Include("LineItems")
                .FirstOrDefault(i => i.InvoiceId == invoiceId);
        }

        public Invoice FindByReservationId(long reservationId)
        {
            return this.db.Invoices
                .Include("Reservation")
                .Include("LineItems")
                .FirstOrDefault(i => i.ReservationId == reservationId);
        }

        public bool ExistsByReservationId(long reservationId)
        {
            return this.db.Invoices.Any(i => i.ReservationId == reservationId);
        }

        public List<Invoice> FindAll()
        {
            return this.db.Invoices
                .Include("Reservation")
                .OrderByDescending(i => i.InvoiceId)
                .ToList();
        }

        public Invoice Save(Invoice entity)
        {
            if (entity.InvoiceId == 0)
            {
                this.db.Invoices.Add(entity);
            }
            this.db.SaveChanges();
            return entity;
        }
    }

    public class InvoiceLineItemRepository
    {
        private readonly HotelDbContext db;

        public InvoiceLineItemRepository(HotelDbContext db)
        {
            this.db = db;
        }

        public List<InvoiceLineItem> FindByInvoiceId(long invoiceId)
        {
            return this.db.InvoiceLineItems
                .Where(l => l.InvoiceId == invoiceId)
                .OrderBy(l => l.InvoiceLineItemId)
                .ToList();
        }
    }

    public class PaymentRepository
    {
        private readonly HotelDbContext db;

        public PaymentRepository(HotelDbContext db)
        {
            this.db = db;
        }

        public List<Payment> FindByInvoiceId(long invoiceId)
        {
            return this.db.Payments
                .Where(p => p.InvoiceId == invoiceId)
                .OrderBy(p => p.PaymentId)
                .ToList();
        }

        public List<Payment> FindByInvoiceIdAndPaymentStatus(long invoiceId, PaymentStatus status)
        {
            string code = StatusCodec.Code(status);
            return this.db.Payments
                .Where(p => p.InvoiceId == invoiceId && p.PaymentStatusCode == code)
                .ToList();
        }

        public Payment Save(Payment entity)
        {
            if (entity.PaymentId == 0)
            {
                this.db.Payments.Add(entity);
            }
            this.db.SaveChanges();
            return entity;
        }
    }
}
