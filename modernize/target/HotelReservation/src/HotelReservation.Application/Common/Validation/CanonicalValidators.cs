// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.Exceptions;

namespace HotelReservation.Application.Common.Validation;

/// <summary>
/// Central validation rules shared by the use cases (migrated from the legacy <c>CanonicalValidators</c> class).
/// Currently migrated rules: stay-date presence/order (<see cref="RequireStayDates"/>), email presence (<see cref="RequireEmail"/>), discount percent range (<see cref="RequireDiscountPercent"/>) and positive capacity (<see cref="RequirePositiveCapacity"/>).
/// </summary>
public static class CanonicalValidators
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Requires both stay dates to be present and the check-out date to fall after the check-in date
    /// (compared on the Date component). Migrated from legacy <c>CanonicalValidators.RequireStayDates</c>,
    /// which is also the body of legacy <c>AvailabilityService.ValidateDates</c>.
    /// </summary>
    /// <param name="checkInDate">Requested check-in date.</param>
    /// <param name="checkOutDate">Requested check-out date.</param>
    /// <exception cref="ValidationException">Thrown when a date is missing or check-out is not after check-in.</exception>
    public static void RequireStayDates(DateTime? checkInDate, DateTime? checkOutDate)
    {
        if (!checkInDate.HasValue || !checkOutDate.HasValue)
        {
            throw new ValidationException("check_in_date and check_out_date are required");
        }

        if (!(checkOutDate.Value.Date > checkInDate.Value.Date))
        {
            throw new ValidationException("check_out_date must be after check_in_date");
        }
    }

    /// <summary>
    /// Requires an email address to be supplied. The value fails when it is null or empty, when it is
    /// whitespace only, or when the first '@' is missing or sits at index 0.
    /// Migrated from legacy <c>CanonicalValidators.RequireEmail</c>.
    /// </summary>
    /// <param name="email">Email address to validate.</param>
    /// <exception cref="ValidationException">Thrown with "email is required" when the email fails the rule.</exception>
    public static void RequireEmail(string email)
    {
        if (string.IsNullOrEmpty(email) || email.Trim().Length == 0 || email.IndexOf('@') < 1)
        {
            throw new ValidationException("email is required");
        }
    }

    /// <summary>
    /// Requires a discount percentage to be supplied and to lie within the inclusive range 0-100.
    /// The value fails when it is null, negative or greater than 100.
    /// Migrated from legacy <c>CanonicalValidators.RequireDiscountPercent</c>.
    /// </summary>
    /// <param name="discount">Discount percentage to validate (nullable, as supplied by the caller).</param>
    /// <exception cref="ValidationException">Thrown with "discount_percentage must be 0-100" when the rule fails.</exception>
    public static void RequireDiscountPercent(decimal? discount)
    {
        if (!discount.HasValue || discount.Value < 0m || discount.Value > 100m)
        {
            throw new ValidationException("discount_percentage must be 0-100");
        }
    }

    /// <summary>
    /// Requires a capacity value to be supplied and to be at least 1.
    /// The value fails when it is null or less than 1.
    /// Migrated from legacy <c>CanonicalValidators.RequirePositiveCapacity</c>.
    /// </summary>
    /// <param name="capacity">Room type capacity to validate (nullable, as supplied by the caller).</param>
    /// <exception cref="ValidationException">Thrown with "capacity must be at least 1" when the rule fails.</exception>
    public static void RequirePositiveCapacity(int? capacity)
    {
        if (!capacity.HasValue || capacity.Value < 1)
        {
            throw new ValidationException("capacity must be at least 1");
        }
    }

    /// <summary>
    /// Requires a money amount to be supplied and to be non-negative (value must be greater than or equal to zero).
    /// The value fails when it is null or negative.
    /// Migrated from legacy <c>CanonicalValidators.RequireNonNegativeMoney</c>.
    /// </summary>
    /// <param name="value">Money amount to validate (nullable, as supplied by the caller).</param>
    /// <param name="field">Field name used in the validation message.</param>
    /// <exception cref="ValidationException">Thrown with "{field} must be &gt;= 0" when the rule fails.</exception>
    public static void RequireNonNegativeMoney(decimal? value, string field)
    {
        if (!value.HasValue || value.Value < 0m)
        {
            throw new ValidationException(field + " must be >= 0");
        }
    }

    /// <summary>
    /// Normalizes a payment method value. When the supplied value is null, empty or consists only of whitespace,
    /// the default method <c>CASH</c> is returned; otherwise the value is returned with surrounding whitespace trimmed.
    /// Migrated from legacy <c>CanonicalValidators.RequirePaymentMethod</c>.
    /// </summary>
    /// <param name="paymentMethod">Payment method supplied by the caller (may be null).</param>
    /// <returns>The trimmed payment method, or <c>CASH</c> when no method is supplied.</returns>
    public static string RequirePaymentMethod(string? paymentMethod)
    {
        if (string.IsNullOrEmpty(paymentMethod) || paymentMethod.Trim().Length == 0)
        {
            return "CASH";
        }

        return paymentMethod.Trim();
    }

    /// <summary>
    /// Requires a payment amount to be supplied and to be strictly greater than zero.
    /// The value fails when it is null, zero or negative.
    /// Migrated from legacy <c>CanonicalValidators.RequirePositiveAmount</c>.
    /// </summary>
    /// <param name="amount">Payment amount to validate (nullable, as supplied by the caller).</param>
    /// <exception cref="ValidationException">Thrown with "amount must be greater than 0" when the rule fails.</exception>
    public static void RequirePositiveAmount(decimal? amount)
    {
        if (!amount.HasValue || amount.Value <= 0m)
        {
            throw new ValidationException("amount must be greater than 0");
        }
    }

    // NEW METHODS GO HERE
}
