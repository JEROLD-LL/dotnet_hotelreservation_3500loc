using System;

// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Domain.Enums;

/// <summary>
/// Domain status codec. Converts persisted/text status codes into domain enum values.
/// Migrated from the legacy <c>HotelReservation.Domain.StatusCodec</c> static class.
/// </summary>
public static class StatusCodec
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Parses a user role code (for example <c>ADMIN</c>, <c>MANAGER</c>, <c>USER</c>) into a <see cref="UserRole"/>.
    /// </summary>
    /// <param name="value">The role code text. Must not be null or empty.</param>
    /// <returns>The parsed <see cref="UserRole"/> value.</returns>
    /// <exception cref="ArgumentException">
    /// Thrown when <paramref name="value"/> is null or empty ("user_role is required"),
    /// or when it does not match a <see cref="UserRole"/> member.
    /// </exception>
    public static UserRole ParseRole(string value)
    {
        if (string.IsNullOrEmpty(value))
        {
            throw new ArgumentException("user_role is required");
        }

        return Enum.Parse<UserRole>(value);
    }

    /// <summary>
    /// Parses a booking status code (for example <c>PENDING</c>, <c>CONFIRMED</c>) into a <see cref="BookingStatus"/>.
    /// Matching is case-sensitive, exactly as the legacy <c>Enum.Parse</c> call.
    /// </summary>
    /// <param name="value">The booking status code. Must not be null or empty.</param>
    /// <returns>The parsed <see cref="BookingStatus"/> value.</returns>
    /// <exception cref="ArgumentException">
    /// Thrown when <paramref name="value"/> is null or empty ("booking_status is required"),
    /// or when it does not match a <see cref="BookingStatus"/> member.
    /// </exception>
    public static BookingStatus ParseBooking(string value)
    {
        if (string.IsNullOrEmpty(value))
        {
            throw new ArgumentException("booking_status is required");
        }

        return Enum.Parse<BookingStatus>(value);
    }

    /// <summary>
    /// Parses a room status code (for example <c>AVAILABLE</c>, <c>OCCUPIED</c>, <c>MAINTENANCE</c>) into a <see cref="RoomStatus"/>.
    /// </summary>
    /// <param name="value">The room status text. Must not be null or empty.</param>
    /// <returns>The parsed <see cref="RoomStatus"/> value.</returns>
    /// <exception cref="ArgumentException">
    /// Thrown when <paramref name="value"/> is null or empty ("room_status is required"),
    /// or when it does not match a <see cref="RoomStatus"/> member.
    /// </exception>
    public static RoomStatus ParseRoom(string value)
    {
        if (string.IsNullOrEmpty(value))
        {
            throw new ArgumentException("room_status is required");
        }

        return Enum.Parse<RoomStatus>(value);
    }

    /// <summary>
    /// Returns the persisted code for a booking status. Equivalent to the legacy <c>status.ToString()</c> call.
    /// </summary>
    /// <param name="status">The booking status to convert.</param>
    /// <returns>The enum member name, for example <c>PENDING</c> or <c>CHECKED_IN</c>.</returns>
    public static string Code(BookingStatus status)
    {
        return status.ToString();
    }

    /// <summary>
    /// Parses a payment status code (for example <c>PENDING</c>, <c>SUCCESSFUL</c>, <c>FAILED</c>, <c>REFUNDED</c>)
    /// into a <see cref="PaymentStatus"/>.
    /// </summary>
    /// <param name="value">The payment status text. Must not be null or empty.</param>
    /// <returns>The parsed <see cref="PaymentStatus"/> value.</returns>
    /// <exception cref="ArgumentException">
    /// Thrown when <paramref name="value"/> is null or empty ("payment_status is required"),
    /// or when it does not match a <see cref="PaymentStatus"/> member.
    /// </exception>
    public static PaymentStatus ParsePayment(string value)
    {
        if (string.IsNullOrEmpty(value))
        {
            throw new ArgumentException("payment_status is required");
        }

        return Enum.Parse<PaymentStatus>(value);
    }

    /// <summary>
    /// Parses an invoice status code (for example <c>UNPAID</c>, <c>PARTIALLY_PAID</c>, <c>PAID</c>) into an <see cref="InvoiceStatus"/>.
    /// Matching is case-sensitive, exactly as the legacy <c>Enum.Parse</c> call.
    /// </summary>
    /// <param name="value">The invoice status code. Must not be null or empty.</param>
    /// <returns>The parsed <see cref="InvoiceStatus"/> value.</returns>
    /// <exception cref="ArgumentException">
    /// Thrown when <paramref name="value"/> is null or empty ("invoice_status is required"),
    /// or when it does not match an <see cref="InvoiceStatus"/> member.
    /// </exception>
    public static InvoiceStatus ParseInvoice(string value)
    {
        if (string.IsNullOrEmpty(value))
        {
            throw new ArgumentException("invoice_status is required");
        }

        return Enum.Parse<InvoiceStatus>(value);
    }

    /// <summary>
    /// Returns the persisted code for a room status. Equivalent to the legacy <c>status.ToString()</c> call.
    /// </summary>
    /// <param name="status">The room status to convert.</param>
    /// <returns>The enum member name, for example <c>AVAILABLE</c>, <c>OCCUPIED</c>, <c>MAINTENANCE</c> or <c>OUT_OF_SERVICE</c>.</returns>
    public static string Code(RoomStatus status)
    {
        return status.ToString();
    }

    /// <summary>
    /// Returns the text status code for an invoice status (for example <c>UNPAID</c>, <c>PARTIALLY_PAID</c>, <c>PAID</c>).
    /// Equivalent to the legacy <c>StatusCodec.Code(InvoiceStatus)</c> call, which returns <c>status.ToString()</c>.
    /// </summary>
    /// <param name="status">The invoice status to convert.</param>
    /// <returns>The enum member name of <paramref name="status"/>.</returns>
    public static string Code(InvoiceStatus status)
    {
        return status.ToString();
    }

    /// <summary>
    /// Returns the persisted code for a payment status. Equivalent to the legacy <c>status.ToString()</c> call.
    /// </summary>
    /// <param name="status">The payment status to convert.</param>
    /// <returns>The enum member name, for example <c>PENDING</c>, <c>SUCCESSFUL</c>, <c>FAILED</c> or <c>REFUNDED</c>.</returns>
    public static string Code(PaymentStatus status)
    {
        return status.ToString();
    }

    /// <summary>
    /// Returns the persisted code for a user role. Equivalent to the legacy <c>role.ToString()</c> call.
    /// </summary>
    /// <param name="role">The user role to convert.</param>
    /// <returns>The enum member name, for example <c>ADMIN</c>, <c>MANAGER</c> or <c>USER</c>.</returns>
    public static string Code(UserRole role)
    {
        return role.ToString();
    }

    // NEW METHODS GO HERE
}
