// NEW IMPORTS WILL BE ADDED HERE
using System;
using HotelReservation.Application.Common.Interfaces;

namespace HotelReservation.Infrastructure.Services.Time;

/// <summary>
/// Resolves the hotel business date by converting the current UTC instant into the configured business time zone.
/// Migrated from legacy HotelReservation.Services.BusinessDateService.
/// </summary>
public sealed class BusinessDateService : IBusinessDateService
{
    // NEW CONSTANTS GO HERE
    private const string DefaultTimeZoneId = "India Standard Time";

    private readonly TimeZoneInfo zone;

    // Optional fixed UTC instant. Null means the live clock (DateTime.UtcNow) is used.
    private DateTime? fixedUtc = null;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the service with the Windows time zone identifier of the hotel business.
    /// Falls back to "India Standard Time" when the identifier is null or empty (legacy behaviour).
    /// </summary>
    /// <param name="windowsTimeZoneId">Windows time zone identifier, e.g. from the "hotel.business-timezone" setting.</param>
    public BusinessDateService(string? windowsTimeZoneId)
    {
        string? id = windowsTimeZoneId;
        if (string.IsNullOrEmpty(id))
        {
            id = DefaultTimeZoneId;
        }

        this.zone = TimeZoneInfo.FindSystemTimeZoneById(id);
    }

    /// <inheritdoc />
    public DateTime Today()
    {
        DateTime utc = this.fixedUtc.HasValue ? this.fixedUtc.Value : DateTime.UtcNow;
        return TimeZoneInfo.ConvertTimeFromUtc(DateTime.SpecifyKind(utc, DateTimeKind.Utc), this.zone).Date;
    }

    // NEW METHODS GO HERE
}
