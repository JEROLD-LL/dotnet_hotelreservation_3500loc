using System;
using System.Diagnostics;

namespace HotelReservation.Services
{
    public class OperationAuditLog
    {
        public void Availability(long roomTypeId, string checkIn, string checkOut, int rooms)
        {
            Trace.TraceInformation(
                "AUDIT AvailabilityService.checkAvailability room_type_id={0} check_in_date={1} check_out_date={2} rooms={3}",
                roomTypeId, checkIn, checkOut, rooms);
        }

        public void Price(long roomTypeId, long ratePlanId, string total)
        {
            Trace.TraceInformation(
                "AUDIT PricingEngine.calculateReservationPrice room_type_id={0} rate_plan_id={1} total_amount={2}",
                roomTypeId, ratePlanId, total);
        }

        public void CreateReservation(long reservationId, long roomId)
        {
            Trace.TraceInformation(
                "AUDIT ReservationService.createReservation reservation_id={0} room_id={1} booking_status=PENDING",
                reservationId, roomId);
        }

        public void Confirm(long reservationId)
        {
            Trace.TraceInformation("AUDIT ReservationService.confirmReservation reservation_id={0}", reservationId);
        }

        public void Cancel(long reservationId)
        {
            Trace.TraceInformation("AUDIT ReservationService.cancelReservation reservation_id={0}", reservationId);
        }

        public void CheckIn(long reservationId)
        {
            Trace.TraceInformation("AUDIT CheckInService.processCheckIn reservation_id={0}", reservationId);
        }

        public void CheckOut(long reservationId, long invoiceId)
        {
            Trace.TraceInformation(
                "AUDIT CheckInService.processCheckOut reservation_id={0} invoice_id={1}",
                reservationId, invoiceId);
        }

        public void Invoice(long reservationId, long invoiceId)
        {
            Trace.TraceInformation(
                "AUDIT BillingService.generateInvoice reservation_id={0} invoice_id={1}",
                reservationId, invoiceId);
        }

        public void Payment(long invoiceId, long paymentId, string amount)
        {
            Trace.TraceInformation(
                "AUDIT BillingService.recordPayment invoice_id={0} payment_id={1} amount={2} payment_status=SUCCESSFUL",
                invoiceId, paymentId, amount);
        }
    }
}
