// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.DTOs;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;

namespace HotelReservation.Application.Mappings;

/// <summary>
/// Mapping configuration between domain entities and application DTOs.
/// </summary>
public static class ApplicationMappingProfile
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Maps a <see cref="SeasonalRate"/> entity to a <see cref="SeasonalRateDto"/>.
    /// </summary>
    /// <param name="seasonalRate">Source seasonal rate entity.</param>
    /// <returns>DTO carrying the seasonal rate identifiers, room type, date range and multiplier.</returns>
    public static SeasonalRateDto ToDto(SeasonalRate seasonalRate)
    {
        ArgumentNullException.ThrowIfNull(seasonalRate);

        return new SeasonalRateDto(
            seasonalRate.SeasonalRateId,
            seasonalRate.RoomTypeId,
            seasonalRate.RoomType is null ? null : RoomTypeMapper.ToDto(seasonalRate.RoomType),
            seasonalRate.StartDate,
            seasonalRate.EndDate,
            seasonalRate.RateMultiplier);
    }

    /// <summary>
    /// Maps a <see cref="Reservation"/> entity to a <see cref="ReservationDto"/>.
    /// </summary>
    /// <param name="reservation">Source reservation entity.</param>
    /// <returns>DTO carrying the reservation booking status.</returns>
    public static ReservationDto ToDto(Reservation reservation)
    {
        ArgumentNullException.ThrowIfNull(reservation);

        return new ReservationDto(reservation.BookingStatus);
    }

    /// <summary>
    /// Maps a <see cref="Reservation"/> entity and its invoice to a <see cref="ReservationDetailDto"/>.
    /// The guest, room and invoice are mapped with <see cref="GuestMapper"/>, <see cref="RoomMapper"/> and <see cref="InvoiceMapper"/>.
    /// Migrated from legacy <c>FrontDeskController.ShowReservation</c> (<c>ViewBag.reservation</c> and <c>ViewBag.invoice</c>).
    /// </summary>
    /// <param name="reservation">Source reservation entity with its guest, room and rate plan loaded.</param>
    /// <param name="invoice">Invoice of the reservation, or <c>null</c> when none exists.</param>
    /// <returns>DTO carrying the reservation detail, its guest, its room and its invoice (when present).</returns>
    public static ReservationDetailDto ToDetailDto(Reservation reservation, Invoice? invoice)
    {
        ArgumentNullException.ThrowIfNull(reservation);

        return new ReservationDetailDto(
            reservation.ReservationId,
            reservation.RatePlan.RatePlanId,
            DateOnly.FromDateTime(reservation.CheckInDate),
            DateOnly.FromDateTime(reservation.CheckOutDate),
            reservation.BookingStatusCode,
            reservation.NightlyRate,
            reservation.TotalAmount,
            reservation.Version,
            GuestMapper.ToDto(reservation.Guest),
            RoomMapper.ToDto(reservation.Room),
            invoice is null ? null : InvoiceMapper.ToDto(invoice));
    }

    /// <summary>
    /// Maps a <see cref="Reservation"/> entity to a <see cref="ReservationSummaryDto"/> (reservation state without the
    /// guest and room navigations). Used by the confirm reservation endpoint (legacy <c>FrontDeskController.Confirm</c>).
    /// </summary>
    /// <param name="reservation">Source reservation entity returned by the lifecycle use case, with its guest, room and rate plan loaded.</param>
    /// <returns>DTO carrying the reservation identifiers, stay dates, booking status code, rates and version.</returns>
    public static ReservationSummaryDto ToSummaryDto(Reservation reservation)
    {
        ArgumentNullException.ThrowIfNull(reservation);

        return new ReservationSummaryDto(
            reservation.ReservationId,
            reservation.Guest.GuestId,
            reservation.Room.RoomId,
            reservation.RatePlan.RatePlanId,
            DateOnly.FromDateTime(reservation.CheckInDate),
            DateOnly.FromDateTime(reservation.CheckOutDate),
            reservation.BookingStatusCode,
            reservation.BookingStatus.ToString(),
            reservation.NightlyRate,
            reservation.TotalAmount,
            reservation.Version);
    }

    /// <summary>
    /// Maps a <see cref="Reservation"/> entity, with its guest, room (and room type) and rate plan loaded, to a
    /// <see cref="ReservationListItemDto"/>. Migrated from legacy <c>FrontDeskController.ListReservations</c>
    /// (<c>ViewBag.reservations = App.Reservations.FindAll()</c>); each reservation of the list is mapped with this method.
    /// The room type is mapped with <see cref="RoomTypeMapper"/> and the room status is parsed through <see cref="StatusCodec"/>.
    /// </summary>
    /// <param name="reservation">Source reservation entity returned by <c>ReservationRepository.FindAll</c>.</param>
    /// <returns>DTO carrying the reservation state, its guest, its room (with room type) and its rate plan.</returns>
    public static ReservationListItemDto ToListItemDto(Reservation reservation)
    {
        ArgumentNullException.ThrowIfNull(reservation);

        return new ReservationListItemDto(
            reservation.ReservationId,
            reservation.Guest.GuestId,
            new ReservationListGuestDto(
                reservation.Guest.GuestId,
                reservation.Guest.FirstName,
                reservation.Guest.LastName,
                $"{reservation.Guest.FirstName} {reservation.Guest.LastName}",
                reservation.Guest.Email,
                reservation.Guest.Phone,
                reservation.Guest.Address),
            reservation.Room.RoomId,
            new ReservationListRoomDto(
                reservation.Room.RoomId,
                reservation.Room.RoomType.RoomTypeId,
                RoomTypeMapper.ToDto(reservation.Room.RoomType),
                reservation.Room.RoomNumber,
                reservation.Room.Floor,
                StatusCodec.ParseRoom(reservation.Room.RoomStatusCode)),
            reservation.RatePlan.RatePlanId,
            new ReservationListRatePlanDto(
                reservation.RatePlan.RatePlanId,
                reservation.RatePlan.RoomTypeId,
                reservation.RatePlan.Name,
                reservation.RatePlan.Description,
                reservation.RatePlan.DiscountPercentage),
            DateOnly.FromDateTime(reservation.CheckInDate),
            DateOnly.FromDateTime(reservation.CheckOutDate),
            reservation.BookingStatusCode,
            reservation.NightlyRate,
            reservation.TotalAmount,
            reservation.Version);
    }

    // NEW METHODS GO HERE
}
