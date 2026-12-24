using System;
using System.Collections.Generic;
using HotelReservation.Domain;
using HotelReservation.Exceptions;
using HotelReservation.Repositories;

namespace HotelReservation.Services
{
    public class FrontDeskWorkflowFacade
    {
        private readonly AvailabilityService availabilityService;
        private readonly PricingEngine pricingEngine;
        private readonly ReservationService reservationService;
        private readonly CheckInService checkInService;
        private readonly BillingService billingService;
        private readonly InvoiceRepository invoiceRepository;

        public FrontDeskWorkflowFacade(
            AvailabilityService availabilityService,
            PricingEngine pricingEngine,
            ReservationService reservationService,
            CheckInService checkInService,
            BillingService billingService,
            InvoiceRepository invoiceRepository)
        {
            this.availabilityService = availabilityService;
            this.pricingEngine = pricingEngine;
            this.reservationService = reservationService;
            this.checkInService = checkInService;
            this.billingService = billingService;
            this.invoiceRepository = invoiceRepository;
        }

        public Invoice BookConfirmStayAndInvoice(long guestId, long roomTypeId, long ratePlanId, DateTime checkInDate, DateTime checkOutDate)
        {
            List<Room> rooms = this.availabilityService.CheckAvailability(roomTypeId, checkInDate, checkOutDate);
            if (rooms.Count == 0)
            {
                throw new ValidationException("No rooms available");
            }
            this.pricingEngine.CalculateReservationPrice(roomTypeId, ratePlanId, checkInDate, checkOutDate);
            Reservation pending = this.reservationService.CreateReservation(
                guestId, rooms[0].RoomId, ratePlanId, checkInDate, checkOutDate);
            this.reservationService.ConfirmReservation(pending.ReservationId);
            this.checkInService.ProcessCheckIn(pending.ReservationId);
            return this.checkInService.ProcessCheckOut(pending.ReservationId);
        }

        public Payment PayExactRemaining(long invoiceId, string method)
        {
            Invoice invoice = this.invoiceRepository.FindById(invoiceId);
            if (invoice == null)
            {
                throw new ValidationException("Invoice not found: " + invoiceId);
            }
            decimal remaining = this.billingService.RemainingBalance(invoice);
            return this.billingService.RecordPayment(invoiceId, remaining, method);
        }
    }
}
