// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.Exceptions;

/// <summary>
/// Input validation failure. Thrown when a request or command fails validation rules.
/// Mapped to HTTP 400 by the API exception handling middleware.
/// Migrated from legacy HotelReservation.Exception.ValidationException.
/// </summary>
public class ValidationException : Exception
{
    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes a new instance of the <see cref="ValidationException"/> class with a message only
    /// (legacy <c>new ValidationException(message)</c> call form).
    /// </summary>
    /// <param name="message">The message that describes the validation failure.</param>
    public ValidationException(string message)
        : base(message)
    {
    }

    // NEW METHODS GO HERE
}
